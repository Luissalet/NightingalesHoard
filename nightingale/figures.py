"""Published figures and their materialized input selections."""
from __future__ import annotations

import json
from dataclasses import replace
from uuid import uuid4

from .db import now_iso
from .open_uri import dataset_uri
from .services import NotFoundError
from .workbench.charts import ChartSpec, build_chart_query, run_chart, to_vega_lite
from .workbench.engine import q


def _saved_version(services, dataset, chart):
    """The dataset version that was current when an older chart was saved: the last one created up to that moment."""
    created = chart["created_at"] or ""
    earlier = [row for row in services.meta.list_versions(dataset["id"]) if (row["created_at"] or "") <= created]
    return earlier[-1] if earlier else services._version_row(dataset)


def publish(services, chart_id, as_saved=False):
    chart = services.meta.get_chart(chart_id)
    if chart is None:
        raise NotFoundError(f"unknown chart: {chart_id}")
    figure_id = uuid4().hex
    table = "figure_" + figure_id
    dataset_id = chart["dataset_id"]
    spec = ChartSpec.from_dict(json.loads(chart["spec_json"]))
    where = f" WHERE {spec.filter}" if spec.filter else ""
    with services._dataset_lock(dataset_id):
        dataset = services.meta.get_dataset_by_id(dataset_id)
        if dataset is None:
            raise NotFoundError(f"unknown dataset: {dataset_id}")
        version = _saved_version(services, dataset, chart) if as_saved else services._version_row(dataset)
        count, _ = services.engine.materialize(table, f"SELECT * FROM {q(version['table_name'])}{where}")
    try:
        frozen_spec = replace(spec, filter=None)
        data = run_chart(services.engine, table, frozen_spec)
        figure = {
            "id": figure_id, "chart_id": chart_id, "title": chart["name"], "created_at": now_iso(),
            "ref": {"uri": f"hoard://nightingale/figure/{figure_id}", "revision": figure_id},
            "source": {"uri": dataset_uri(dataset_id), "revision": str(version["id"]), "version": version["version"],
                       "name": dataset["name"]},
            "selection_count": count, "spec": spec.to_dict(),
            "query": build_chart_query(spec, dataset["name"]),
            "selection_query": f"SELECT * FROM {q(dataset['name'])}{where}",
            "data": data,
        }
        services.meta.db.execute(
            "INSERT INTO published_figures (id, chart_id, payload_json) VALUES (?, ?, ?)",
            (figure_id, chart_id, json.dumps(figure, ensure_ascii=False)),
        )
    except Exception:
        services.engine.drop_table(table)
        raise
    return present(figure)


def list_figures(services):
    entries = services.meta.db.query("SELECT payload_json FROM published_figures ORDER BY rowid DESC")
    return {"figures": [{key: value for key, value in json.loads(entry["payload_json"]).items()
                         if key in ("id", "chart_id", "title", "source", "ref", "created_at", "selection_count")}
                        for entry in entries]}


def stored(services, figure_id):
    row = services.meta.db.one("SELECT payload_json FROM published_figures WHERE id=?", (figure_id,))
    if row is None:
        raise NotFoundError(f"unknown figure: {figure_id}")
    return json.loads(row["payload_json"])


def present(figure):
    return {**figure, "vega_lite": to_vega_lite(ChartSpec.from_dict(figure["spec"]), figure["data"])}


def _restore_selection(services, figure):
    """Rebuild a figure's frozen rows from the exact source version it was published from, if they went missing."""
    table = "figure_" + figure["id"]
    try:
        services.engine.query(f"SELECT 1 FROM {q(table)}", limit=1)
        return
    except Exception:
        pass
    version = services.meta.db.one("SELECT * FROM versions WHERE id=?", (int(figure["source"]["revision"]),))
    if version is None:
        raise NotFoundError("the source revision of this figure no longer exists")
    spec = ChartSpec.from_dict(figure["spec"])
    where = f" WHERE {spec.filter}" if spec.filter else ""
    services.engine.materialize(table, f"SELECT * FROM {q(version['table_name'])}{where}")


def rows(services, figure_id, offset=0):
    figure = stored(services, figure_id)
    _restore_selection(services, figure)
    offset = max(0, offset)
    page = services.engine.query(f"SELECT * FROM {q('figure_' + figure['id'])} ORDER BY ALL OFFSET {offset}", limit=50)
    return {**page, "offset": offset, "total": figure["selection_count"], "ref": {**figure["ref"], "locator": "rows"}}


def publish_memory(services, figure_id):
    from . import family_delivery
    from .hoard_link import fam_know

    figure = stored(services, figure_id)
    origin = figure["source"]
    source_ref = {"uri": origin["uri"], "revision": origin["revision"],
                  "locator": "revision:" + origin["revision"]}
    ref = figure["ref"]
    scope = {"sphere": "personal"}
    item = {
        "uri": ref["uri"], "kind": "figure", "title": figure["title"], "by_app": "nightingale",
        "scope": scope, "valid_from": figure["created_at"],
        "source": {"uri": ref["uri"], "record_type": "published_figures"},
        "meta": {"revision": ref["revision"], "dataset": source_ref, "selection_count": figure["selection_count"],
                 "query": {**ref, "locator": "query"}, "rows": {**ref, "locator": "rows"}},
    }
    key = "nightingale:figure:" + figure_id
    from .knowledge_status import record_publication

    publication = record_publication(ref["uri"], fam_know.remember(item, idempotency_key=key, timeout_s=8))
    if not publication.get("ok"):
        return {**publication, "uri": ref["uri"], "linked": False}
    try:
        relation = family_delivery.reply("mopple", "mopple_link_revision", {
            "request_id": key + ":source", "scope": scope, "source": source_ref, "result": ref, "relation": "derived_from",
        })
    except family_delivery.DeliveryProblem as error:
        return {"ok": True, "uri": ref["uri"], "linked": False, "link_error": error.code}
    return {"ok": True, "uri": ref["uri"], "linked": bool(relation.get("ok") and relation.get("edge_id")),
            "edge_id": relation.get("edge_id")}
