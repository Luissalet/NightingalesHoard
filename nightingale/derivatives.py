"""What was made from a table (figures, stories, models) and which of it the current data no longer supports.

A newer dataset version does not outdate everything drawn from the earlier one: a figure of the north stays right when
two rows of the south change. So a figure is judged by redrawing its saved calculation on the current version and
comparing the numbers, and the changed rows are counted on the columns and the selection that figure uses.
"""
from __future__ import annotations

import json

from . import family_delivery, figure_delivery, figures
from .hoard_link import fam_open
from .open_uri import dataset_uri
from .services import NotFoundError
from .workbench.charts import ChartSpec, run_chart
from .workbench.engine import q


def _numbers(rows):
    return sorted(json.dumps(row, sort_keys=True, default=str) for row in json.loads(json.dumps(rows, default=str)))


def _current_version(services, dataset_id):
    dataset = services.meta.get_dataset_by_id(dataset_id) if dataset_id is not None else None
    return services.meta.get_version(dataset["id"], dataset["current_version"]) if dataset else None


def _table_revision(services, version):
    """The registered file revision a version was built from, following the steps applied after its import."""
    while version is not None:
        source = (json.loads(version["params_json"] or "{}").get("table") or {}).get("file")
        if version["op"] == "ingest":
            return source
        version = (services.meta.get_version(version["dataset_id"], version["parent_version"])
                   if version["parent_version"] is not None else None)
    return None


def figure_state(services, figure):
    """``current`` (same version), ``unaffected`` (newer version, same numbers), ``outdated`` (other numbers) or
    ``missing`` (the table or one of its columns is gone)."""
    version = _current_version(services, int(figure["source"]["uri"].rsplit("/", 1)[-1]))
    if version is None:
        return {"state": "missing"}
    now = {"version": version["version"], "revision": str(version["id"])}
    if now["revision"] == figure["source"]["revision"]:
        return {"state": "current", "now": now}
    spec = ChartSpec.from_dict(figure["spec"])
    names = {column["name"] for column in json.loads(version["columns_json"])}
    used = [name for name in dict.fromkeys((spec.x, spec.y, spec.color)) if name]
    if not set(used) <= names:
        return {"state": "missing", "now": now, "columns": sorted(set(used) - names)}
    frozen, table = "figure_" + figure["id"], version["table_name"]
    where = f" WHERE {spec.filter}" if spec.filter else ""
    columns = ", ".join(q(name) for name in used) or "1"
    figures._restore_selection(services, figure)
    before, after = f"SELECT {columns} FROM {q(frozen)}", f"SELECT {columns} FROM {q(table)}{where}"
    try:
        counts = services.engine.query(
            f"SELECT (SELECT COUNT(*) FROM ({after} EXCEPT ALL {before})) AS added, "
            f"(SELECT COUNT(*) FROM ({before} EXCEPT ALL {after})) AS removed", limit=1)["rows"][0]
        same = not counts["added"] and not counts["removed"]
        if not same:
            same = _numbers(run_chart(services.engine, table, spec)["rows"]) == _numbers(figure["data"]["rows"])
    except ValueError:  # the saved filter reads a column that changed, or selects nothing any more
        return {"state": "outdated", "now": now}
    return {"state": "unaffected" if same else "outdated", "now": now, **counts}


def _sent(services, figure):
    sent = {}
    for receipt in family_delivery.related_receipts(services, "figure_send", figure["ref"]["uri"]):
        if receipt.get("status") == "done" and receipt.get("result"):
            entry = {"app": receipt.get("destination"), "ref": receipt["result"]}
            if receipt.get("project"):
                entry["project"] = receipt["project"]
            sent.setdefault(receipt["result"]["uri"], entry)
    return list(sent.values())


def figure_status(services, figure):
    replaced = services.meta.db.one(
        "SELECT id FROM published_figures WHERE json_extract(payload_json, '$.replaces.uri')=? ORDER BY rowid DESC LIMIT 1",
        (figure["ref"]["uri"],))
    version = services.meta.get_revision(int(figure["source"]["revision"]))
    return {**figure_state(services, figure), "table": _table_revision(services, version), "sent": _sent(services, figure),
            "chapters": figure_delivery.chapters(services, figure),
            "replaced_by": f"hoard://nightingale/figure/{replaced['id']}" if replaced else None}


def _datasets(services, sources):
    found = {}
    for address in sources:
        parsed = fam_open.parse(address)
        if not parsed:
            continue
        if (parsed["app"], parsed["kind"]) == ("nightingale", "dataset"):
            rows = services.meta.db.query("SELECT * FROM datasets WHERE id=?", (parsed["id"],))
        else:
            rows = services.meta.db.query(
                "SELECT d.* FROM datasets d JOIN sources s ON d.source_id=s.id WHERE s.kind='family-revision' AND s.path=?",
                (parsed["uri"],))
        for row in rows:
            found.setdefault(row["id"], (row, parsed["uri"]))
    return list(found.values())


def derivatives(services, sources=(), dataset=None):
    """Everything saved from these tables. ``sources`` are family addresses of datasets or of registered files."""
    chosen = [(services._dataset_row(dataset), None)] if dataset else _datasets(services, sources)
    entries = []
    for row, address in chosen:
        version = _current_version(services, row["id"])
        if version is None:
            continue
        items = []
        saved = services.meta.db.query(
            "SELECT payload_json FROM published_figures WHERE json_extract(payload_json, '$.source.uri')=? ORDER BY rowid DESC",
            (dataset_uri(row["id"]),))
        for entry in saved:
            figure = json.loads(entry["payload_json"])
            items.append({"kind": "figure", "title": figure["title"], "ref": figure["ref"], "created_at": figure["created_at"],
                          "version": figure["source"]["version"], **figure_status(services, figure)})
        versions = {entry["version"]: entry for entry in services.meta.list_versions(row["id"])}
        for story in services.meta.db.query("SELECT * FROM stories WHERE dataset_id=? ORDER BY id DESC", (row["id"],)):
            spec = json.loads(story["spec_json"])
            state = services._story_source_state(story, spec)
            items.append({"kind": "story", "title": story["title"],
                          "ref": {"uri": f"hoard://nightingale/story/{story['id']}", "revision": story["updated_at"]},
                          "created_at": story["created_at"], "version": spec.get("version"),
                          "state": "outdated" if state == "changed" else state,
                          "table": _table_revision(services, versions.get(spec.get("version"))), "sent": []})
        for model in services.meta.list_models(row["id"]):
            items.append({"kind": "model", "title": model["name"],
                          "ref": {"uri": f"hoard://nightingale/model/{model['id']}", "revision": model["created_at"]},
                          "created_at": model["created_at"], "version": model["dataset_version"],
                          "state": "current" if model["dataset_version"] == version["version"] else "outdated",
                          "table": _table_revision(services, versions.get(model["dataset_version"])), "sent": []})
        entries.append({
            "name": row["name"], "version": version["version"], "asked": address,
            "ref": {"uri": dataset_uri(row["id"]), "revision": str(version["id"]), "locator": f"revision:{version['id']}"},
            "table": _table_revision(services, version), "items": items,
            "outdated": sum(item["state"] in ("outdated", "missing") and not item.get("replaced_by") for item in items),
        })
    return {"datasets": entries, "outdated": sum(entry["outdated"] for entry in entries)}


def refresh(services, figure_id):
    """Publish the same figure on the current version. The earlier one keeps its address, numbers and rows."""
    earlier = figures.stored(services, figure_id)
    state = figure_state(services, earlier)
    if state["state"] == "current":
        return {**figures.present(earlier), "status": state, "unchanged": True}
    dataset = services.meta.get_dataset_by_id(int(earlier["source"]["uri"].rsplit("/", 1)[-1]))
    if dataset is None:
        raise NotFoundError("the table of this figure no longer exists")
    for row in services.meta.db.query(
            "SELECT payload_json FROM published_figures WHERE json_extract(payload_json, '$.replaces.uri')=? ORDER BY rowid DESC",
            (earlier["ref"]["uri"],)):
        done = json.loads(row["payload_json"])
        if done["source"]["revision"] == state["now"]["revision"]:
            return {**figures.present(done), "status": figure_status(services, done), "unchanged": True}
    spec = ChartSpec.from_dict(earlier["spec"])
    figure = figures.freeze(services, dataset["id"], spec, earlier["title"], earlier["chart_id"], replaces=earlier["ref"])
    return {**figure, "status": figure_status(services, figure)}
