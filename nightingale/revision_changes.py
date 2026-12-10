"""Compare received table revisions by the row key supplied by the source."""
from __future__ import annotations

import json

from .services import NotFoundError
from .workbench.engine import q


def _schema(row):
    return {col["name"]: col["type"] for col in json.loads(row["columns_json"])}


def changes(services, dataset, revision_id, offset=0):
    ds = services._dataset_row(dataset)
    offset = max(0, offset)
    with services._dataset_lock(ds["id"]):
        db = services.meta.db
        after = db.one("SELECT * FROM versions WHERE dataset_id=? AND id=?", (ds["id"], revision_id))
        if after is None:
            raise NotFoundError("This dataset revision is no longer available")
        key = json.loads(after["params_json"]).get("row_key") if after["op"] == "ingest" else None
        before = db.one(
            "SELECT * FROM versions WHERE dataset_id=? AND id<? AND op='ingest' "
            "AND json_extract(params_json, '$.row_key') IS NOT NULL ORDER BY id DESC LIMIT 1",
            (ds["id"], revision_id),
        ) if key else None
        if before is None:
            return {"status": "no_previous_revision"}
        old, new = _schema(before), _schema(after)
        previous_key = json.loads(before["params_json"]).get("row_key")
        if previous_key != key or key not in old or old[key] != new.get(key):
            return {"status": "row_key_changed"}
        columns = [name for name in new if name != key and old.get(name) == new[name]]
        schema_changes = [{"column": name, "before": old.get(name), "after": new.get(name)}
                          for name in dict.fromkeys([*old, *new]) if old.get(name) != new.get(name)]
        ref = q(key)
        criteria = [f"a.{ref} IS NULL", f"b.{ref} IS NULL"]
        fields = []
        for index, name in enumerate(columns):
            field = q(name)
            criteria.append(f"a.{field} IS DISTINCT FROM b.{field}")
            fields.extend((f"CAST(a.{field} AS VARCHAR) AS old_{index}", f"CAST(b.{field} AS VARCHAR) AS new_{index}",
                           f"(a.{field} IS DISTINCT FROM b.{field}) AS diff_{index}"))
        projections = ", " + ", ".join(fields) if fields else ""
        delta = (
            f"SELECT CAST(COALESCE(a.{ref}, b.{ref}) AS VARCHAR) AS row_key, "
            f"CASE WHEN a.{ref} IS NULL THEN 'added' WHEN b.{ref} IS NULL THEN 'removed' ELSE 'changed' END AS status"
            f"{projections} FROM {q(before['table_name'])} AS a FULL OUTER JOIN "
            f"{q(after['table_name'])} AS b ON a.{ref} = b.{ref} WHERE {' OR '.join(criteria)}"
        )
        totals = services.engine.query(
            "SELECT COUNT(*) FILTER (WHERE status='added') AS added, COUNT(*) FILTER (WHERE status='removed') AS removed, "
            f"COUNT(*) FILTER (WHERE status='changed') AS changed FROM ({delta})", limit=1)["rows"][0]
        page = services.engine.query(f"SELECT * FROM ({delta}) ORDER BY row_key OFFSET {offset}", limit=50, cell_cap=None)
        items = [{
            "key": row["row_key"], "status": row["status"],
            "cells": [{"column": name, "before": row[f"old_{i}"], "after": row[f"new_{i}"]}
                      for i, name in enumerate(columns) if row["status"] != "changed" or row[f"diff_{i}"]],
        } for row in page["rows"]]
        return {"status": "compared", "row_key": key, "before": {"id": before["id"], "version": before["version"]},
                "after": {"id": after["id"], "version": after["version"]}, "schema_changes": schema_changes,
                "counts": totals, "rows": items, "offset": offset, "next_offset": offset + len(items) if page["truncated"] else None}
