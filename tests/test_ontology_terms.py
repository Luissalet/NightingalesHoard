"""Business terms from the central memory's ontology: recognition, joins, metrics, outages, cache and the setting.

The central memory is simulated: a caller answers ``mopple_ontology`` (terms/joins/sql) and ``mopple_term`` the way
the real tools do. Nothing here talks to the hub."""

from __future__ import annotations

import asyncio
import json
import time
import threading

import pytest

from nightingale import ontology as onto
from nightingale.agent_tools import TOOLS_BY_NAME, call_tool, tool_catalog

TERMS = [
    {"id": "entity:order", "name": "order", "name_es": "pedido", "description": "A customer order.",
     "synonyms": ["pedidos", "orders"], "kind": "entity", "family": "", "state": "ratified", "origin": "model",
     "tables": [{"source": "shop", "table": "orders", "sql_name": 'shop."orders"',
                 "columns": [{"name": "id", "role": "key"}, {"name": "customer_id", "role": "reference"},
                             {"name": "status", "role": "value"}, {"name": "total", "role": "value"},
                             {"name": "created_at", "role": "date"}]}]},
    {"id": "entity:customer", "name": "customer", "name_es": "cliente", "description": "A person who buys.",
     "synonyms": ["clientes"], "kind": "entity", "family": "", "state": "ratified", "origin": "model",
     "tables": [{"source": "shop", "table": "customers", "sql_name": 'shop."customers"',
                 "columns": [{"name": "id", "role": "key"}, {"name": "name", "role": "label"},
                             {"name": "city", "role": "value"}]}]},
    {"id": "attribute:status", "name": "status", "name_es": "estado", "description": "Where a record stands.",
     "synonyms": ["state"], "kind": "attribute", "family": "", "state": "ratified", "origin": "model",
     "tables": [{"source": "shop", "table": "orders", "sql_name": 'shop."orders"', "columns": [{"name": "status", "role": "value"}]},
                {"source": "desk", "table": "tickets", "sql_name": 'desk."tickets"', "columns": [{"name": "status", "role": "value"}]}]},
    {"id": "attribute:amount", "name": "amount", "name_es": "importe", "description": "Money charged, in euros.",
     "synonyms": ["total amount"], "kind": "attribute", "family": "", "state": "ratified", "origin": "person", "unit": "EUR",
     "tables": [{"source": "shop", "table": "orders", "sql_name": 'shop."orders"', "columns": [{"name": "total", "role": "value"}]}]},
    {"id": "attribute:currency", "name": "currency", "name_es": "moneda", "description": "Currency code.",
     "synonyms": [], "kind": "attribute", "family": "", "state": "proposed", "origin": "rule",
     "tables": [{"source": "shop", "table": "orders", "sql_name": 'shop."orders"', "columns": [{"name": "currency", "role": "value"}]}]},
    {"id": "attribute:kind", "name": "kind", "name_es": "tipo", "description": "", "synonyms": [], "kind": "attribute",
     "family": "", "state": "rejected", "origin": "rule", "tables": []},
]
JOINS = [
    {"id": "j-orders-customers", "kind": "declared", "state": "ratified", "matched_rows": 12,
     "left": {"source": "shop", "table": "orders", "column": "customer_id"},
     "right": {"source": "shop", "table": "customers", "column": "id"}, "on": "..."},
    {"id": "j-proposed", "kind": "name", "state": "proposed", "matched_rows": 3,
     "left": {"source": "shop", "table": "orders", "column": "status"},
     "right": {"source": "desk", "table": "tickets", "column": "status"}, "on": "..."},
]
SQL = [
    {"id": "sql-by-status", "question": "orders per status", "terms": ["attribute:status"], "state": "ratified",
     "sql": 'SELECT status, COUNT(*) AS total FROM shop."orders" GROUP BY status', "uses": 3},
    {"id": "sql-rejected", "question": "nothing", "terms": ["attribute:status"], "state": "rejected",
     "sql": 'SELECT 1', "uses": 1},
]


class FakeMemory:
    """Answers like the central memory's tools; ``down``/``slow`` simulate an outage."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.down = False
        self.slow = 0.0

    def __call__(self, tool, args, timeout_s):
        self.calls.append((tool, dict(args)))
        if self.slow:
            time.sleep(self.slow)
        if self.down:
            return {"ok": False, "error": "mopple: hub not reachable"}
        if tool == "mopple_ontology":
            data = {"terms": {"terms": TERMS}, "joins": {"joins": JOINS}, "sql": {"sql": SQL}}[args["action"]]
            return {"ok": True, "data": {"ok": True, **data}}
        if tool == "mopple_term":
            if args["term"] == "purchase value":
                return {"ok": True, "data": {"ok": True, "terms": [{**TERMS[3], "score": 0.74}], "joins": [], "sql": []}}
            return {"ok": False, "error": "No term matches. Declare the app's tables"}
        raise AssertionError(f"write or unknown tool called: {tool}")

    def count(self, tool=None):
        return sum(1 for name, _ in self.calls if tool is None or name == tool)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def memory(services, monkeypatch):
    monkeypatch.setenv(onto.SETTING_ENV, "suggest")
    fake, clock = FakeMemory(), Clock()
    services.ontology = onto.OntologyHints(services.config.data_dir, caller=fake, clock=clock)
    fake.clock = clock
    return fake


def ingest(services, name, text):
    return asyncio.run(call_tool(services, "data_ingest", {"kind": "paste", "text": text, "name": name}))


ORDERS = ("status,importe,customer_id,currency,purchase_value,notes,created_at\n"
          "open,10.5,1,EUR,3,a,2026-01-01\nclosed,20,2,EUR,4,b,2026-01-02\nopen,5,1,EUR,5,c,2026-01-03\n")
CUSTOMERS = "id,name,city\n1,Ana,Sevilla\n2,Luz,Bilbao\n"


def by_column(block):
    return {item["column"]: item for item in block["columns"]}


def test_columns_recognised_by_name_alias_reference_and_meaning(services, memory):
    ingest(services, "pedidos", ORDERS)
    profile = asyncio.run(call_tool(services, "data_profile", {"dataset": "pedidos"}))
    block = profile["ontology"]
    assert block["status"] == "ok" and profile["profile"]          # the profile is still there
    cols = by_column(block)
    assert cols["status"]["match"] == "name" and cols["status"]["term"] == "status"
    assert cols["status"]["definition"] == "Where a record stands."
    assert cols["importe"]["match"] == "alias" and cols["importe"]["term"] == "amount" and cols["importe"]["unit"] == "EUR"
    assert cols["customer_id"]["match"] == "reference" and cols["customer_id"]["term"] == "customer"
    assert cols["purchase_value"]["match"] == "meaning" and cols["purchase_value"]["term"] == "amount"
    assert "currency" not in cols                                  # proposed, not ratified
    assert "notes" not in cols and block["unmatched_columns"] >= 2
    assert [t["term"] for t in block["dataset"]] == ["order"] and block["dataset"][0]["match"] == "alias"


def test_join_suggested_from_ratified_join_with_local_counterpart(services, memory):
    ingest(services, "pedidos", ORDERS)
    ingest(services, "clientes", CUSTOMERS)
    block = services.ontology_for("pedidos")
    assert len(block["joins"]) == 1                                # the proposed join is not offered
    join = block["joins"][0]
    assert join["ontology_join"] == "j-orders-customers" and join["column"] == "customer_id"
    assert join["joins_to"] == {"source": "shop", "table": "customers", "column": "id"}
    assert join["local_datasets"] == ["clientes"]
    preview = services.join_preview(join["try"]["dataset"], join["try"]["other_dataset"], join["try"]["on"])
    assert preview["matched"] == 3


def test_applicable_metric_with_local_sql_that_runs(services, memory):
    ingest(services, "pedidos", ORDERS)
    block = services.ontology_for("pedidos")
    assert [m["ontology_sql"] for m in block["metrics"]] == ["sql-by-status"]
    metric = block["metrics"][0]
    assert metric["because"] == ["status"] and metric["local_sql"] == (
        'SELECT status, COUNT(*) AS total FROM "pedidos" GROUP BY status')
    result = asyncio.run(call_tool(services, "data_query", {"sql": metric["local_sql"]}))
    assert sorted(tuple(r) if isinstance(r, list) else tuple(r.values()) for r in result["rows"]) == [("closed", 1), ("open", 2)]


def test_memory_down_answers_as_before_and_backs_off(services, memory):
    ingest(services, "pedidos", ORDERS)
    memory.down = True
    profile = asyncio.run(call_tool(services, "data_profile", {"dataset": "pedidos"}))
    assert profile["ontology"]["status"] == "unavailable" and "not reachable" in profile["ontology"]["reason"]
    assert profile["profile"] and profile["row_count"] == 3
    calls = memory.count()
    again = services.ontology_for("pedidos")
    assert again["status"] == "unavailable" and "next try" in again["reason"] and memory.count() == calls
    memory.down = False
    memory.clock.now += onto.RETRY_AFTER_S + 1
    assert services.ontology_for("pedidos")["status"] == "ok"


def test_slow_memory_is_cut_at_the_deadline(services, memory):
    ingest(services, "pedidos", ORDERS)
    started = threading.Event()
    release = threading.Event()

    def waiting(*args):
        started.set()
        release.wait(10)
        return memory(*args)

    services.ontology.caller = waiting
    try:
        block = services.ontology_for("pedidos")
        assert started.is_set()
        assert block["status"] == "unavailable" and "did not answer" in block["reason"]
    finally:
        release.set()


def test_term_lists_are_cached_for_five_minutes(services, memory):
    ingest(services, "pedidos", ORDERS)
    first = services.ontology_for("pedidos")
    assert first["status"] == "ok" and first["cached"] is False
    assert memory.count("mopple_ontology") == 3
    lookups = memory.count("mopple_term")
    second = services.ontology_for("pedidos")
    assert second["cached"] is True and memory.count("mopple_ontology") == 3
    assert memory.count("mopple_term") == lookups                  # meaning answers (and misses) are cached too
    memory.clock.now += onto.CACHE_TTL_S + 1
    assert services.ontology_for("pedidos")["cached"] is False and memory.count("mopple_ontology") == 6


def test_setting_off_never_calls_the_memory(services, memory, monkeypatch):
    ingest(services, "pedidos", ORDERS)
    monkeypatch.delenv(onto.SETTING_ENV)
    services.ontology.set_setting("off")
    assert json.loads((services.config.data_dir / onto.SETTING_FILE).read_text())["ontology"] == "off"
    profile = asyncio.run(call_tool(services, "data_profile", {"dataset": "pedidos"}))
    assert profile["ontology"] == {"status": "off", "setting": "off"}
    terms = asyncio.run(call_tool(services, "data_terms", {}))
    assert terms["status"] == "off" and memory.count() == 0
    services.ontology.set_setting("suggest")
    assert services.ontology.setting()["origin"] == "file" and services.ontology_for("pedidos")["status"] == "ok"


def test_default_setting_is_suggest(tmp_path, monkeypatch):
    monkeypatch.delenv(onto.SETTING_ENV, raising=False)
    assert onto.read_setting(tmp_path) == ("suggest", "default")
    with pytest.raises(ValueError):
        onto.write_setting(tmp_path, "always")


def test_data_terms_by_dataset_by_term_and_listing(services, memory):
    ingest(services, "pedidos", ORDERS)
    ingest(services, "clientes", CUSTOMERS)
    of_dataset = asyncio.run(call_tool(services, "data_terms", {"dataset": "pedidos"}))
    assert {t["term"] for t in of_dataset["terms"]} == {"status", "amount", "customer", "order"}
    found = asyncio.run(call_tool(services, "data_terms", {"term": "Cliente"}))
    assert [t["term"] for t in found["terms"]] == ["customer"]
    where = {row["dataset"]: row for row in found["terms"][0]["local_datasets"]}
    assert set(where) == {"pedidos", "clientes"} and where["clientes"]["looks_like"] == ["shop.customers"]
    by_meaning = asyncio.run(call_tool(services, "data_terms", {"term": "purchase value"}))
    assert by_meaning["terms"][0]["term"] == "amount" and by_meaning["terms"][0]["match"] == "meaning"
    listing = asyncio.run(call_tool(services, "data_terms", {}))
    assert listing["total"] == 4 and {t["term"] for t in listing["terms"]} == {"order", "customer", "status", "amount"}
    with pytest.raises(Exception):
        asyncio.run(call_tool(services, "data_terms", {"dataset": "pedidos", "term": "status"}))


def test_semantic_suggest_carries_the_ontology(services, memory):
    ingest(services, "pedidos", ORDERS)
    result = asyncio.run(call_tool(services, "data_dashboard", {"action": "semantic_suggest", "dataset": "pedidos"}))
    assert result["doc"]["models"]["pedidos"] and result["ontology"]["status"] == "ok"
    assert result["ontology"]["metrics"][0]["ontology_sql"] == "sql-by-status"


def test_data_terms_is_published_read_only():
    tool = TOOLS_BY_NAME["data_terms"]
    entry = next(row for row in tool_catalog() if row["name"] == "data_terms")
    assert "Sinónimos" in entry["description"] and entry["annotations"]["readOnlyHint"] is True
    assert tool.name == "data_terms"


def test_only_read_tools_are_called(services, memory):
    ingest(services, "pedidos", ORDERS)
    services.ontology_for("pedidos")
    asyncio.run(call_tool(services, "data_terms", {"term": "status"}))
    assert {name for name, _ in memory.calls} <= {"mopple_ontology", "mopple_term"}
    assert {args.get("action") for name, args in memory.calls if name == "mopple_ontology"} <= {"terms", "joins", "sql"}


def test_http_routes(client, monkeypatch):
    monkeypatch.setenv(onto.SETTING_ENV, "suggest")
    fake = FakeMemory()
    client.services.ontology = onto.OntologyHints(client.services.config.data_dir, caller=fake, clock=Clock())
    ingest(client.services, "pedidos", ORDERS)
    body = client.get("/api/datasets/pedidos/ontology").json()
    assert body["status"] == "ok" and by_column(body)["status"]["term"] == "status"
    assert client.get("/api/knowledge/settings").json()["ontology"]["value"] == "suggest"
    assert client.get("/api/knowledge/terms", params={"term": "pedido"}).json()["terms"][0]["term"] == "order"
    monkeypatch.delenv(onto.SETTING_ENV)
    assert client.put("/api/knowledge/settings", json={"ontology": "off"}).json()["ontology"]["value"] == "off"
    assert client.get("/api/datasets/pedidos/ontology").json()["status"] == "off"
    assert client.put("/api/knowledge/settings", json={"ontology": "on"}).status_code in (400, 422)
