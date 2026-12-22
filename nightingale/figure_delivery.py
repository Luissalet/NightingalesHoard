"""Send a published figure to its family destination and retain the result."""
from __future__ import annotations

import base64
from threading import RLock
from typing import Literal

from pydantic import BaseModel, Field

from . import family_delivery as delivery, figures
from .hoard_link import _hubclient, fam_open, family
from .services import NotFoundError
from .story_export import _chart_block
from .workbench.charts import ChartSpec, render_png

_DESTINATIONS = {"writer": "draft_from_evidence", "cicero": "deck_from_sections",
                 "coase": "attach_finding", "mercator": "attach_finding"}
#: What each destination receives a figure into, as the Hub lists it.
_TARGET_KINDS = {"writer": ("writing", "project"), "coase": ("case",), "mercator": ("post",)}
_CHUNK_BYTES = 256 * 1024
#: The Atlas project that keeps the files of the figures sent without choosing one.
_SHELF = {"es": "Figuras", "en": "Figures"}
_lock = RLock()


class Period(BaseModel):
    from_: str = Field(alias="from")
    until: str


class Target(BaseModel):
    uri: str
    revision: str = "current"
    locator: str | None = None


class FigureDeliveryRequest(BaseModel):
    figure_id: str
    destination: Literal["writer", "cicero", "coase", "mercator"]
    project: delivery.Ref | None = Field(None, description="Atlas project that keeps the file. Leave it out to use the one this figure already has, or Nightingale's own.")
    target: Target | None = Field(None, description="Where it goes: hoard://writer/writing/<id> (a chapter), hoard://writer/project/<id> (a new chapter of that book), hoard://mercator/post/<id> or a Coase case. Not needed for cicero.")
    period: Period | None = None
    scope: dict = Field(default_factory=lambda: {"sphere": "personal"})
    lang: Literal["es", "en"] = "en"


def _asset(figure, envelope, project_id, request):
    spec = figure["spec"]
    chart_rows = figure["data"]["rows"]
    chart = None
    if (request.destination == "cicero" and not spec["color"] and len(chart_rows) <= 2000
            and spec["kind"] in ("bar", "line", "area", "pie", "donut")):
        chart = _chart_block({"title": figure["title"][:80], "chart": {"spec": spec, "rows": chart_rows}})
    if chart is None:
        data = render_png(ChartSpec.from_dict(spec), figure["data"], lang=request.lang)
        extension, mime = "png", "image/png"
    else:
        import json

        data = json.dumps(chart, ensure_ascii=False).encode("utf-8")
        extension, mime = "json", "application/json"
    upload_id = envelope["request_id"] + "-" + extension
    name = "figure-" + figure["id"] + "." + extension
    for offset in range(0, len(data), _CHUNK_BYTES):
        delivery.reply("atlas", "atlas_file_upload", {
            "project_id": project_id, "upload_id": upload_id, "name": name, "size": len(data),
            "offset": offset, "data": base64.b64encode(data[offset:offset + _CHUNK_BYTES]).decode("ascii"),
        })
    asset = {"mime": mime, "size_bytes": len(data), "sha256": delivery.checksum(data)}
    registered = delivery.reply("atlas", "register_work_file", {
        **envelope, "request_id": upload_id, "payload": {"upload_id": upload_id, "label": name, **asset},
    })
    if registered.get("status") != "done" or not registered.get("result"):
        raise delivery.DeliveryProblem(registered.get("code", "figure_unavailable"), True)
    return {**asset, "file": registered["result"]}


def first_of(services, figure):
    """The figure this one renews, as far back as it goes. A chapter keeps «this chart», whatever numbers it has today:
    sent under the address of the first, a renewed figure takes the place of the one before it."""
    seen = {figure["id"]}
    while figure.get("replaces"):
        try:
            earlier = figures.stored(services, figure["replaces"]["uri"].rsplit("/", 1)[-1])
        except NotFoundError:
            break
        if earlier["id"] in seen:
            break
        seen.add(earlier["id"])
        figure = earlier
    return figure


def _shelf(services, request, figure):
    """``(project, scope)`` that keeps the file: the one asked for, the one an earlier version of this figure already
    uses, or the project Nightingale keeps for loose figures (made the first time)."""
    if request.project:
        return request.project, request.scope
    known = {row["ref"]["uri"]: row for row in projects()["projects"]}
    used = [receipt.get("project") for one in _lineage(services, figure) for receipt in
            delivery.related_receipts(services, "figure_send", one["ref"]["uri"]) if receipt.get("status") == "done"]
    row = next((known[uri] for uri in used if uri in known), None) or next(
        (known[uri] for uri in known if known[uri]["name"] in _SHELF.values()), None)
    if row is None:
        made = delivery.reply("atlas", "atlas_project_create", {
            "name": _SHELF[request.lang], "owner": "nightingale", "sphere": "personal",
            "members": ["cicero", "coase", "mercator", "nightingale", "writer"], "request_id": "nightingale-figures"})["project"]
        row = {"ref": {"uri": f"hoard://atlas/project/{made['id']}", "revision": str(made["created"])},
               "scope": {"sphere": made.get("sphere") or "personal", "project": made["id"]}}
    return delivery.Ref.model_validate(row["ref"]), row["scope"]


def _lineage(services, figure):
    """The figure and every one before it, newest first."""
    out = [figure]
    while out[-1].get("replaces") and len(out) < 200:
        try:
            out.append(figures.stored(services, out[-1]["replaces"]["uri"].rsplit("/", 1)[-1]))
        except NotFoundError:
            break
    return out


def _payload(request, figure, asset, key):
    if request.destination in ("coase", "mercator"):
        return {"target": request.target.model_dump(exclude_none=True),
                "chart": figure["ref"], "figure": asset,
                "rows": {**figure["ref"], "locator": "rows"},
                "period": request.period.model_dump(by_alias=True)}
    dataset = figure["source"]
    count = figure["selection_count"]
    summary = (f"Datos de {dataset['name']}, {count} {'fila' if count == 1 else 'filas'}." if request.lang == "es"
               else f"Data from {dataset['name']}, {count} {'row' if count == 1 else 'rows'}.")
    sections = [{
        "key": key, "heading": figure["title"], "body": summary,
        "citations": [{"source": {**figure["ref"], "locator": "query"}, "excerpt": figure["query"]}],
        "figures": [asset],
    }]
    if request.destination == "writer":
        return {"project": request.target.model_dump(exclude_none=True), "sections": sections}
    return {"deck_title": figure["title"], "sections": sections}


def send(services, request):
    figure = figures.stored(services, request.figure_id)
    signature = delivery.digest(request.model_dump(exclude_none=True, by_alias=True))
    key = "figure-" + signature[:32]
    origin = figure["ref"]["uri"]
    operation = _DESTINATIONS[request.destination]
    with _lock:
        try:
            previous = delivery.receipt(services, "figure_send", origin, key, signature)
            if previous and previous["status"] == "done":
                return previous
            keep, scope = _shelf(services, request, figure)
            project = fam_open.parse(keep.uri)
            if not project or (project["app"], project["kind"]) != ("atlas", "project"):
                raise delivery.DeliveryProblem("atlas_project_required")
            if request.destination != "cicero" and request.target is None:
                raise delivery.DeliveryProblem("target_required")
            if request.destination in ("coase", "mercator") and request.period is None:
                raise delivery.DeliveryProblem("period_required")
            if previous and previous["status"] == "pending":
                result = delivery.reply(request.destination, "family_delivery_get", {"request_id": key})
            else:
                result = {}
            if result.get("status") not in ("done", "pending"):
                root = first_of(services, figure) if request.destination == "writer" else figure
                envelope = {"v": 1, "request_id": key, "flow_id": key,
                            "origin": {"uri": root["ref"]["uri"], "revision": figure["ref"]["revision"]},
                            "scope": scope, "project": keep.model_dump(exclude_none=True)}
                asset = _asset(figure, envelope, project["id"], request)
                result = delivery.reply(request.destination, operation,
                                        {**envelope, "payload": _payload(request, figure, asset, root["id"])})
            if result.get("status") not in ("done", "pending", "failed"):
                raise delivery.DeliveryProblem("delivery_unconfirmed", True)
        except delivery.DeliveryProblem as error:
            result, keep = delivery.failure(key, error), request.project
        result = {**result, "destination": request.destination, "request_id": key, **({"project": keep.uri} if keep else {}),
                  "lang": request.lang}
        delivery.save_receipt(services, "figure_send", origin, key, signature, result)
        return result


def targets(destination, q=""):
    """What a figure can be put into, newest first, as the Hub lists the things of that app: ``{status, targets: [{uri,
    title, kind, detail, updated}]}``. ``status: unavailable`` when the Hub or the app does not say."""
    from urllib.parse import urlencode

    kinds = _TARGET_KINDS.get(destination)
    if not kinds:
        return {"status": "ready", "targets": []}
    query = urlencode({"app": destination, "limit": 200, **({"q": q} if q else {})})
    status, body = _hubclient.fetch(f"{family._hub()}/api/things?{query}", timeout=8, headers=family._headers())
    if status != 200 or not isinstance(body, dict) or not body.get("ok"):
        return {"status": "unavailable", "targets": []}
    return {"status": "ready", "targets": [
        {"uri": row["uri"], "title": row.get("title") or "", "kind": row.get("kind"), "updated": row.get("updated"),
         "detail": (row.get("project") or {}).get("title") or row.get("summary") or ""}
        for row in body.get("things") or [] if row.get("kind") in kinds]}


def chapters(services, figure):
    """The Writer chapters that hold this figure or an earlier version of it: ``[{uri, title, current}]``."""
    found = {}
    for one in _lineage(services, figure):
        for receipt in delivery.related_receipts(services, "figure_send", one["ref"]["uri"]):
            details = receipt.get("details") or {}
            if receipt.get("destination") == "writer" and receipt.get("status") == "done" and details.get("writing_id"):
                found.setdefault(details["writing_id"], {
                    "uri": f"hoard://writer/writing/{details['writing_id']}", "title": details.get("title") or "",
                    "current": one["id"] == figure["id"], "lang": receipt.get("lang") or "en"})
    return list(found.values())


def renew(services, figure_id):
    """Send this figure to every chapter that holds an earlier version of it. What the author changed there stays: the
    figure takes the new numbers in place, with its width and frame. ``{ok, chapters: [{uri, title, status, code?}]}``."""
    figure = figures.stored(services, figure_id)
    done = []
    for chapter in chapters(services, figure):
        if chapter["current"]:
            done.append({"uri": chapter["uri"], "title": chapter["title"], "status": "current"})
            continue
        result = send(services, FigureDeliveryRequest(figure_id=figure_id, destination="writer",
                                                      target=Target(uri=chapter["uri"]), lang=chapter["lang"]))
        done.append({"uri": chapter["uri"], "title": chapter["title"], "status": result["status"],
                     **({"code": result["code"], "detail": result.get("detail")} if result.get("code") else {})})
    return {"ok": all(row["status"] in ("done", "current") for row in done), "chapters": done}


def projects():
    try:
        answer = delivery.reply("atlas", "atlas_projects", {"state": "active"})
    except delivery.DeliveryProblem:
        return {"status": "unavailable", "projects": []}
    return {"status": "ready", "projects": [
        {"ref": {"uri": f"hoard://atlas/project/{row['id']}", "revision": str(row["created"])},
         "name": row["name"], "scope": {"sphere": row["sphere"], "project": row["id"]}}
        for row in answer.get("projects", []) if row.get("created") is not None
    ]}


def history(services, figure_id):
    figure = figures.stored(services, figure_id)
    return {"receipts": delivery.related_receipts(services, "figure_send", figure["ref"]["uri"])}
