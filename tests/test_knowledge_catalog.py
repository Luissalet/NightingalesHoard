"""Nightingale as a source of the family's central memory: the static ``x-knowledge`` block of the manifest (its own
tables) and the schema-only export of the user's datasets.

Nothing here talks to the hub or to a running central memory. When the central memory's code sits next to this
repository (or ``NIGHTINGALE_TEST_MOPPLE_DIR`` points at it), the last tests import its catalog and ontology modules
and run them over temporary folders, the way its administrator would."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

from nightingale import db as meta_db
from nightingale import knowledge_catalog as kc
from nightingale.agent_tools import call_tool

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = json.loads((ROOT / "faustus-plugin.json").read_text(encoding="utf-8"))

# visible text columns of the app's own tables: codes and timestamps the app writes itself, never user text
VISIBLE_TEXT_ALLOWED = {"kind", "op", "op_id", "source", "created_at", "updated_at", "last_refreshed_at", "handed_at"}

ORDERS = "order_id,status,amount,customer_id,placed_on\nA-1,open,10.5,7,2026-01-01\nA-2,closed,20,8,2026-01-02\n"
CUSTOMERS = "customer_id,city,signup\n7,Valdemorillo,2025-03-01\n8,Torrelodones,2025-04-02\n"


def ingest(services, name, text):
    return asyncio.run(call_tool(services, "data_ingest", {"kind": "paste", "text": text, "name": name}))


def terms_tool(services, **args):
    return asyncio.run(call_tool(services, "data_terms", args))


# ---- the static block ---------------------------------------------------------------------------------------------

def _schema(tmp_path):
    database = meta_db.connect(tmp_path)
    try:
        tables = {}
        for (name,) in database.query("SELECT name FROM sqlite_master WHERE type='table'"):
            tables[name] = {row["name"]: row["type"].upper() for row in database.query(f'PRAGMA table_info("{name}")')}
        return tables
    finally:
        database.close()


def test_manifest_declares_the_own_tables_with_private_columns_hidden(tmp_path):
    block = MANIFEST["x-knowledge"]
    assert set(block) == {"writes", "catalog", "events"}
    assert block["writes"] == ["dataset", "figure"] and block["events"] == []
    catalog = block["catalog"]
    assert catalog["engine"] == "sqlite" and catalog["path"] == "{DATA_DIR}/nightingale-meta.sqlite"
    schema = _schema(tmp_path)
    assert set(catalog["tables"]) <= set(schema)
    assert {"datasets", "versions", "charts", "models", "quality_results", "log"} <= set(catalog["tables"])
    hidden = set(catalog["hidden_columns"])
    for entry in hidden:
        table, column = entry.split(".")
        assert table in catalog["tables"] and column in schema[table], entry
    for table in catalog["tables"]:
        for column, kind in schema[table].items():
            if kind == "TEXT" and f"{table}.{column}" not in hidden:
                assert column in VISIBLE_TEXT_ALLOWED, f"{table}.{column} would expose free text"
    for table in catalog["tables"]:              # every table keeps its key visible, so joins stay possible
        assert f"{table}.id" not in hidden and f"{table}.seq" not in hidden


# ---- the export of the datasets -----------------------------------------------------------------------------------

def test_declared_types_are_sqlite_type_names():
    assert kc.declared_type("BIGINT") == "BIGINT"
    assert kc.declared_type("DECIMAL(18,3)") == "DECIMAL(18,3)"
    assert kc.declared_type("timestamp with time zone") == "TIMESTAMP WITH TIME ZONE"
    assert kc.declared_type("VARCHAR[]") == "LIST"
    assert kc.declared_type("STRUCT(a INTEGER, b VARCHAR)") == "STRUCT"
    assert kc.declared_type("MAP(VARCHAR, INTEGER)") == "MAP"
    assert kc.declared_type("") == "TEXT" and kc.declared_type('X"); DROP TABLE t; --') == "TEXT"


def test_describe_skips_what_sqlite_cannot_hold_apart(tmp_path):
    info = kc.describe({"Sales": [{"name": "a", "type": "INTEGER"}, {"name": "A", "type": "VARCHAR"}],
                        "sales": [{"name": "x", "type": "INTEGER"}], "sqlite_stat": [{"name": "x", "type": "INTEGER"}],
                        "empty": []}, tmp_path)
    assert [t["table"] for t in info["tables"]] == ["Sales"]
    assert info["tables"][0]["dropped_columns"] == ["A"]
    assert {s["dataset"] for s in info["skipped"]} == {"sales", "sqlite_stat", "empty"}
    assert info["catalog"] == {"engine": "sqlite", "path": "{DATA_DIR}/knowledge/datasets-catalog.sqlite",
                               "tables": ["Sales"], "hidden_columns": []}


def test_catalog_action_describes_without_writing(services):
    ingest(services, "orders", ORDERS)
    ingest(services, "customers", CUSTOMERS)
    out = terms_tool(services, action="catalog")
    assert out["status"] == "ok" and out["exported"] is False and out["export_exists"] is False
    assert out["source_id"] == "nightingale-datasets"
    assert out["catalog"]["tables"] == ["customers", "orders"]
    orders = next(t for t in out["tables"] if t["table"] == "orders")
    assert [c["name"] for c in orders["columns"]] == ["order_id", "status", "amount", "customer_id", "placed_on"]
    assert dict((c["name"], c["type"]) for c in orders["columns"])["placed_on"] == "DATE"
    assert out["register"]["tool"] == "mopple_declare"
    assert out["register"]["arguments"]["source_id"] == "nightingale-datasets"
    assert not (Path(services.config.data_dir) / "knowledge").exists()


def test_export_writes_schema_only(services):
    ingest(services, "orders", ORDERS)
    ingest(services, "customers", CUSTOMERS)
    out = terms_tool(services, action="catalog", export=True)
    assert out["exported"] is True and out["status"] == "ok"
    path = Path(out["path"])
    assert path == Path(services.config.data_dir).resolve() / "knowledge" / "datasets-catalog.sqlite"
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as conn:
        names = sorted(r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"))
        assert names == ["customers", "orders"]
        for name in names:
            assert conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0] == 0
        cols = [(r[1], r[2]) for r in conn.execute('PRAGMA table_info("customers")')]
        assert [c for c, _ in cols] == ["customer_id", "city", "signup"]
    raw = path.read_bytes()
    for value in (b"Valdemorillo", b"Torrelodones", b"A-1"):
        assert value not in raw
    sidecar = json.loads(Path(out["declaration_file"]).read_text(encoding="utf-8"))
    assert sidecar["catalog"] == out["catalog"] and sidecar["source_id"] == "nightingale-datasets"
    assert terms_tool(services, action="catalog")["export_exists"] is True


def test_export_follows_the_datasets_and_clears_when_none_is_left(services):
    ingest(services, "orders", ORDERS)
    first = terms_tool(services, action="catalog", export=True)
    ingest(services, "customers", CUSTOMERS)
    second = terms_tool(services, action="catalog", export=True)
    assert first["catalog"]["tables"] == ["orders"] and second["catalog"]["tables"] == ["customers", "orders"]
    for name in ("orders", "customers"):
        asyncio.run(call_tool(services, "data_ingest", {"action": "delete", "name": name, "force": True}))
    out = terms_tool(services, action="catalog", export=True)
    assert out["status"] == "empty" and out["exported"] is False and out["catalog"] is None
    assert not Path(second["path"]).exists() and not Path(second["declaration_file"]).exists()


def test_catalog_arguments_are_checked(services):
    ingest(services, "orders", ORDERS)
    with pytest.raises(Exception):
        terms_tool(services, action="catalog", dataset="orders")
    with pytest.raises(Exception):
        terms_tool(services, export=True)


def test_catalog_does_not_depend_on_the_ontology_setting(services):
    ingest(services, "orders", ORDERS)          # conftest sets knowledge.ontology=off
    assert terms_tool(services, action="catalog")["status"] == "ok"


def test_catalog_routes(client):
    client.post("/api/sources/ingest", json={"kind": "paste", "text": ORDERS, "name": "orders"})
    preview = client.get("/api/knowledge/catalog").json()
    assert preview["catalog"]["tables"] == ["orders"] and preview["exported"] is False
    exported = client.post("/api/knowledge/catalog/export").json()
    assert exported["exported"] is True and Path(exported["path"]).is_file()


# ---- against the central memory's own validator and compiler (temporary folders only) -----------------------------

def _mopple_dir() -> Path | None:
    configured = os.environ.get("NIGHTINGALE_TEST_MOPPLE_DIR")
    candidates = [Path(configured)] if configured else [ROOT.parent / "Mopple's Hoard"]
    for candidate in candidates:
        if (candidate / "mopple_hoard" / "catalog" / "manifest.py").is_file():
            return candidate
    return None


@pytest.fixture
def mopple(monkeypatch):
    found = _mopple_dir()
    if found is None:
        pytest.skip("the central memory's code is not next to this repository")
    monkeypatch.syspath_prepend(str(found))
    try:
        from mopple_hoard.catalog import open_catalog, validate_x_knowledge
        from mopple_hoard.ontology import open_ontology
    except ImportError as exc:  # pragma: no cover - depends on the neighbour's dependencies
        pytest.skip(f"the central memory's modules do not import here: {exc}")
    yield open_catalog, validate_x_knowledge, open_ontology
    for name in [m for m in sys.modules if m == "mopple_hoard" or m.startswith("mopple_hoard.")]:
        sys.modules.pop(name, None)


def test_central_memory_validates_catalogs_and_compiles_both_sources(services, tmp_path, mopple):
    open_catalog, validate_x_knowledge, open_ontology = mopple
    ingest(services, "orders", ORDERS)
    ingest(services, "customers", CUSTOMERS)
    asyncio.run(call_tool(services, "data_quality", {"action": "define", "dataset": "orders", "name": "ids",
                                                     "kind": "not_null", "params": {"column": "order_id"}}))
    export = terms_tool(services, action="catalog", export=True)

    block = validate_x_knowledge(MANIFEST)
    assert block["catalog"]["tables"] == MANIFEST["x-knowledge"]["catalog"]["tables"]
    assert validate_x_knowledge({"x-knowledge": {"catalog": export["catalog"]}})["catalog"] == export["catalog"]

    memory_dir = tmp_path / "central-memory"
    memory_dir.mkdir()
    catalog = open_catalog(memory_dir)
    data_dir = str(Path(services.config.data_dir).resolve())
    own = catalog.register_source("nightingale", block["catalog"], source_data_dir=data_dir)
    datasets = catalog.register_source(export["source_id"], export["catalog"], source_data_dir=export["source_data_dir"])

    hidden = {tuple(h.split(".")) for h in block["catalog"]["hidden_columns"]}
    for table in own["tables"]:
        for column in table["columns"]:
            assert (table["name"], column["name"]) not in hidden
    versions = next(t for t in own["tables"] if t["name"] == "versions")
    assert any(fk["target_table"] == "datasets" for fk in versions["foreign_keys"])
    assert sorted(t["name"] for t in datasets["tables"]) == ["customers", "orders"]
    for table in datasets["tables"]:
        assert table["sample_rows"] == 0
        for column in table["columns"]:
            assert column["non_null_count"] == 0 and not column.get("distinct_values")

    ontology = open_ontology(memory_dir, catalog=catalog)
    report = ontology.compile()
    assert report["sources"] == 2 and report["terms"] > 0
    names = {t["name"] for t in ontology.terms()}
    assert {"dataset", "version", "order", "customer"} <= names
    pairs = {(j["left"]["table"], j["right"]["table"]) for j in ontology.joins()}
    assert ("versions", "datasets") in pairs and ("quality_rules", "datasets") in pairs
