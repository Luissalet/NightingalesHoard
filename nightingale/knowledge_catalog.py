"""The user's datasets as a catalog source for the family's central memory: schema only, never a row or a value.

Nightingale's own tables (the dataset registry, versions, quality rules and results, charts, dashboards, models,
stories and the analysis log) are fixed, so the manifest declares them statically in its ``x-knowledge`` block. The
user's datasets are not: they come and go and their columns change with every step. The central memory's catalog
only reads SQLite or DuckDB files with an explicit allowlist of tables, and it samples values of every visible
column. So this module writes, on demand, a separate SQLite file under ``<data-dir>/knowledge/`` with one *empty*
table per dataset (its current version's columns with their inferred types) and returns the declaration that the
catalog accepts for it. Whoever administers the central memory registers that declaration under its own source id;
Nightingale never calls the central memory for this.

Nothing here reads a dataset's rows: the columns come from the metadata of each dataset's current version.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

SOURCE_ID = "nightingale-datasets"
EXPORT_DIR = "knowledge"
EXPORT_FILE = "datasets-catalog.sqlite"
DECLARATION_FILE = "datasets-catalog.json"
DECLARED_PATH = "{DATA_DIR}/" + EXPORT_DIR + "/" + EXPORT_FILE

# a type SQLite reads as a type name: words, optionally with one or two numeric arguments
_PLAIN_TYPE = re.compile(r"[A-Za-z][A-Za-z0-9_ ]*(\(\s*\d+\s*(,\s*\d+\s*)?\))?")
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def fold(name: str) -> str:
    """Names compared the way SQLite and the catalog compare them (ASCII case-insensitive)."""
    return str(name).translate(_ASCII_LOWER)


def declared_type(engine_type: Any) -> str:
    """The workbench (DuckDB) type as a SQLite column type: kept as written when SQLite can read it as a type name
    (``BIGINT``, ``DOUBLE``, ``DECIMAL(18,3)``, ``TIMESTAMP WITH TIME ZONE``), otherwise its family (``LIST``,
    ``STRUCT``, ``MAP``, ``UNION``) or ``TEXT``."""
    text = str(engine_type or "").strip()
    if not text:
        return "TEXT"
    if _PLAIN_TYPE.fullmatch(text):
        return text.upper()
    upper = text.upper()
    if upper.endswith("]"):
        return "LIST"
    for family in ("STRUCT", "MAP", "UNION", "LIST"):
        if upper.startswith(family):
            return family
    return "TEXT"


def _quote(identifier: str) -> str:
    return '"' + str(identifier).replace('"', '""') + '"'


def describe(catalog: dict[str, list[dict]], data_dir: Path | str) -> dict:
    """The tables the export would hold (one per dataset, with columns and types) and the declaration for the
    central memory's catalog. Writes nothing. Datasets whose names SQLite or the catalog cannot hold apart are
    listed under ``skipped`` with the reason."""
    tables, skipped, seen = [], [], set()
    for name in sorted(catalog, key=fold):
        if not str(name).strip() or "\x00" in str(name):
            skipped.append({"dataset": name, "reason": "the name is blank or holds a NUL"})
            continue
        if fold(name).startswith("sqlite_"):
            skipped.append({"dataset": name, "reason": "names starting with sqlite_ are reserved by SQLite"})
            continue
        if fold(name) in seen:
            skipped.append({"dataset": name, "reason": "another dataset has the same name apart from letter case"})
            continue
        seen.add(fold(name))
        columns, column_names, dropped = [], set(), []
        for col in catalog[name] or []:
            column = str(col.get("name") or "")
            if not column.strip() or "\x00" in column or fold(column) in column_names:
                dropped.append(column)
                continue
            column_names.add(fold(column))
            columns.append({"name": column, "type": declared_type(col.get("type")),
                            "workbench_type": str(col.get("type") or "")})
        if not columns:
            skipped.append({"dataset": name, "reason": "no columns"})
            continue
        entry = {"table": name, "columns": columns}
        if dropped:
            entry["dropped_columns"] = dropped
        tables.append(entry)
    data_dir = Path(data_dir).resolve()
    declaration = None
    if tables:
        declaration = {"engine": "sqlite", "path": DECLARED_PATH, "tables": [t["table"] for t in tables],
                       "hidden_columns": []}
    return {
        "source_id": SOURCE_ID,
        "path": str(data_dir / EXPORT_DIR / EXPORT_FILE),
        "datasets": len(tables),
        "tables": tables,
        "skipped": skipped,
        "catalog": declaration,
        "source_data_dir": str(data_dir),
        "register": ({"tool": "mopple_declare",
                      "arguments": {"catalog": declaration, "source_id": SOURCE_ID, "data_dir": str(data_dir)}}
                     if declaration else None),
        "note": ("schema only: one empty table per dataset with its current columns and types; no rows and no "
                 "values. Nothing is sent to the central memory: whoever administers it registers this declaration."),
    }


def export(catalog: dict[str, list[dict]], data_dir: Path | str) -> dict:
    """Write (or replace) the schema-only SQLite file and its declaration next to it, and return :func:`describe`
    with ``exported`` true. With no dataset to declare, an earlier export is removed and nothing is written."""
    info = describe(catalog, data_dir)
    folder = Path(data_dir) / EXPORT_DIR
    target, sidecar = folder / EXPORT_FILE, folder / DECLARATION_FILE
    if info["catalog"] is None:
        for stale in (target, sidecar):
            try:
                stale.unlink()
            except FileNotFoundError:
                pass
        return {**info, "exported": False, "status": "empty"}
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / (EXPORT_FILE + ".tmp")
    try:
        tmp.unlink()
    except FileNotFoundError:
        pass
    with closing(sqlite3.connect(tmp)) as conn:
        conn.execute("PRAGMA journal_mode = DELETE")
        for table in info["tables"]:
            cols = ", ".join(f"{_quote(c['name'])} {c['type']}" for c in table["columns"])
            conn.execute(f"CREATE TABLE {_quote(table['table'])} ({cols})")
        conn.commit()
    try:
        os.replace(tmp, target)
    except OSError as exc:      # Windows: a reader still holds the previous file open
        try:
            tmp.unlink()
        except OSError:
            pass
        raise OSError(f"could not replace {target.name} (is it open elsewhere?): {exc}") from exc
    keep = {k: info[k] for k in ("source_id", "catalog", "source_data_dir", "register", "note")}
    tmp_json = sidecar.with_suffix(".json.tmp")
    tmp_json.write_text(json.dumps(keep, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_json, sidecar)
    return {**info, "exported": True, "status": "ok", "declaration_file": str(sidecar)}
