"""Send a published figure to its family destination and retain the result."""
from __future__ import annotations

import base64
from threading import RLock
from typing import Literal

from pydantic import BaseModel, Field

from . import family_delivery as delivery, figures
from .hoard_link import fam_open
from .workbench.charts import ChartSpec, render_png

_DESTINATIONS = {"writer": "draft_from_evidence", "cicero": "deck_from_sections",
                 "coase": "attach_finding", "mercator": "attach_finding"}
_CHUNK_BYTES = 256 * 1024
_lock = RLock()


class Period(BaseModel):
    from_: str = Field(alias="from")
    until: str


class FigureDeliveryRequest(BaseModel):
    figure_id: str
    destination: Literal["writer", "cicero", "coase", "mercator"]
    project: delivery.Ref
    target: delivery.Ref | None = None
    period: Period | None = None
    scope: dict = Field(default_factory=lambda: {"sphere": "personal"})
    lang: Literal["es", "en"] = "en"


def _asset(figure, envelope, project_id, lang):
    data = render_png(ChartSpec.from_dict(figure["spec"]), figure["data"], lang=lang)
    upload_id = envelope["request_id"] + "-png"
    name = "figure-" + figure["id"] + ".png"
    for offset in range(0, len(data), _CHUNK_BYTES):
        delivery.reply("atlas", "atlas_file_upload", {
            "project_id": project_id, "upload_id": upload_id, "name": name, "size": len(data),
            "offset": offset, "data": base64.b64encode(data[offset:offset + _CHUNK_BYTES]).decode("ascii"),
        })
    asset = {"mime": "image/png", "size_bytes": len(data), "sha256": delivery.checksum(data)}
    registered = delivery.reply("atlas", "register_work_file", {
        **envelope, "request_id": upload_id, "payload": {"upload_id": upload_id, "label": name, **asset},
    })
    if registered.get("status") != "done" or not registered.get("result"):
        raise delivery.DeliveryProblem(registered.get("code", "figure_unavailable"), True)
    return {**asset, "file": registered["result"]}


def _payload(request, figure, asset):
    if request.destination in ("coase", "mercator"):
        return {"target": request.target.model_dump(exclude_none=True),
                "chart": figure["ref"], "figure": asset,
                "rows": {**figure["ref"], "locator": "rows"},
                "period": request.period.model_dump(by_alias=True)}
    sections = [{
        "key": figure["id"], "heading": figure["title"], "body": "",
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
            project = fam_open.parse(request.project.uri)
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
                envelope = {"v": 1, "request_id": key, "flow_id": key, "origin": figure["ref"],
                            "scope": request.scope, "project": request.project.model_dump(exclude_none=True)}
                asset = _asset(figure, envelope, project["id"], request.lang)
                result = delivery.reply(request.destination, operation, {**envelope, "payload": _payload(request, figure, asset)})
            if result.get("status") not in ("done", "pending", "failed"):
                raise delivery.DeliveryProblem("delivery_unconfirmed", True)
        except delivery.DeliveryProblem as error:
            result = delivery.failure(key, error)
        result = {**result, "destination": request.destination, "request_id": key}
        delivery.save_receipt(services, "figure_send", origin, key, signature, result)
        return result


def history(services, figure_id):
    figure = figures.stored(services, figure_id)
    return {"receipts": delivery.related_receipts(services, "figure_send", figure["ref"]["uri"])}
