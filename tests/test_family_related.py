"""«Related across the family» in the dataset view: the routes, the question the server builds (the dataset's name and
the names of its columns recognised as business terms, never values or rows), the scope it imposes, the setting
``knowledge.ontology`` and the element in the page.

The family memory is never reached: the ontology lookups answer from the fake of ``test_ontology_terms`` and
``fam_know.recall`` and the hub's app list are replaced by invented answers. All data is invented."""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest

from nightingale import ontology as onto
from nightingale.agent_tools import call_tool
from nightingale.api import ROUTERS
from nightingale.api import family_related as fr
from nightingale.hoard_link import fam_related
from test_ontology_terms import Clock, FakeMemory

ROOT = Path(__file__).resolve().parents[1]
PERSONAL = {"sphere": "personal", "project": None, "world": None}
WORK = {"sphere": "work", "project": "Atalaya", "world": None}
ORDERS = ("status,importe,customer_id,notes\n"
          "open,10.5,1,Valdemorillo\nclosed,20,2,Torrelodones\nopen,7.25,1,Navacerrada\n")
VALUES = ("open", "closed", "10.5", "valdemorillo", "torrelodones", "navacerrada", "7.25")


def hit(uri, title, scope, snippet="", score=0.5):
    return {"uri": uri, "kind": uri.split("/")[3], "title": title, "scope": scope, "by_app": uri.split("/")[2],
            "snippet": snippet, "score": score, "locator": None, "source": {}}


def ingest(services, name, text):
    return asyncio.run(call_tool(services, "data_ingest", {"kind": "paste", "text": text, "name": name}))


@pytest.fixture
def ontology(client, monkeypatch):
    """The ontology turned on, answering from the fake central memory of test_ontology_terms."""
    monkeypatch.setenv(onto.SETTING_ENV, "suggest")
    fake = FakeMemory()
    client.services.ontology = onto.OntologyHints(client.services.config.data_dir, caller=fake, clock=Clock())
    return fake


@pytest.fixture
def memory(monkeypatch):
    asked: list[dict] = []
    hits = [hit("hoard://ledger/tx/12", "Cobro de pedidos de la tienda", PERSONAL, "Cobros por cliente", 0.9),
            hit("hoard://kafka/document/41", "Contrato con el transportista", PERSONAL, "Estado de los envíos", 0.8),
            hit("hoard://nightingale/chart/3", "Gráfico propio", PERSONAL, "No debe aparecer", 0.7),
            hit("hoard://talos/digest/9", "Reunión de trabajo", WORK, "Otro ámbito", 0.95)]

    def recall(query, *, scope=None, **kwargs):
        asked.append({"query": query, "scope": scope, **kwargs})
        return {"ok": True, "result": {"hits": hits}}

    monkeypatch.setattr(fam_related._know, "recall", recall)
    monkeypatch.setattr(fam_related, "_apps", lambda timeout: {"ledger": {"name": "Ledger's Hoard", "url": "http://127.0.0.1:9"}})
    fam_related.forget()
    yield asked
    fam_related.forget()


def test_the_routes_come_first_and_answer_json(client):
    assert ROUTERS[0] is fr.router
    script = client.get("/api/family/related.js")
    assert script.status_code == 200 and "javascript" in script.headers["content-type"]
    assert "customElements.define" in script.text and "hoard-related" in script.text
    missing = client.get("/api/datasets/nope/related")
    assert missing.status_code == 404 and missing.headers["content-type"].startswith("application/json")
    assert client.get("/api/datasets/nope/related/open", params={"uri": "hoard://ledger/tx/12"}).status_code == 404


def test_the_question_is_the_name_and_the_recognised_columns_in_the_imposed_scope(client, ontology, memory):
    ingest(client.services, "pedidos_tienda", ORDERS)
    answer = client.get("/api/datasets/pedidos_tienda/related", params={
        "uri": "hoard://kafka/document/41", "title": "Otro título", "text": "Valdemorillo 10.5 open", "scope": "work"})
    assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store"
    body = answer.json()
    assert body["ok"] is True
    asked = memory[-1]
    assert asked["timeout_s"] == fr.RELATED_TIMEOUT_S
    assert asked["scope"] == {"sphere": "personal"}
    query = asked["query"].lower()
    assert query.startswith("pedidos_tienda")
    assert "status" in query and "importe" in query
    # no values, no rows, no column the ontology did not recognise, nothing the page sent
    for word in (*VALUES, "notes", "otro", "título"):
        assert word not in query, word
    # other apps only, one scope, grouped by app
    assert [item["uri"] for item in body["items"]] == ["hoard://ledger/tx/12", "hoard://kafka/document/41"]
    assert [row["app"] for row in body["apps"]] == ["ledger", "kafka"] and body["apps"][0]["name"] == "Ledger's Hoard"
    fam_related.forget()
    client.get("/api/datasets/pedidos_tienda/related", params={"scope": json.dumps(WORK)})
    assert all(entry["scope"] == {"sphere": "personal"} for entry in memory)


def test_the_question_never_carries_values_even_without_the_ontology(client, ontology, memory):
    ingest(client.services, "pedidos_tienda", ORDERS)
    ontology.down = True
    client.services.ontology.forget()
    body = client.get("/api/datasets/pedidos_tienda/related").json()
    assert body["ok"] is True
    assert memory[-1]["query"] == "pedidos_tienda"
    question = fr.dataset_question(client.services, "pedidos_tienda")
    assert question == {"uri": "hoard://nightingale/dataset/pedidos_tienda", "title": "pedidos_tienda", "text": "",
                        "scope": {"sphere": "personal"}}


def test_with_the_ontology_off_the_memory_is_not_asked(client, memory, monkeypatch):
    ingest(client.services, "pedidos_tienda", ORDERS)
    monkeypatch.setenv(onto.SETTING_ENV, "off")
    seen = []
    monkeypatch.setattr(fam_related, "open_target", lambda *a, **k: seen.append(a) or {"ok": True})
    body = client.get("/api/datasets/pedidos_tienda/related").json()
    assert body == {"ok": False, "items": [], "apps": [], "terms": [], "took_ms": 0, "reason": "off"}
    assert client.get("/api/datasets/pedidos_tienda/related/open", params={"uri": "hoard://ledger/tx/12"}).json()["reason"] == "off"
    assert memory == [] and seen == []


def test_a_memory_that_is_down_answers_quietly(client, ontology, monkeypatch):
    ingest(client.services, "pedidos_tienda", ORDERS)
    monkeypatch.setattr(fam_related._know, "recall", lambda *a, **k: {"ok": False, "kind": "hub_down"})
    fam_related.forget()
    body = client.get("/api/datasets/pedidos_tienda/related").json()
    assert body["ok"] is False and body["reason"] == "memory_unavailable" and body["items"] == []
    fam_related.forget()


def test_open_relays_the_hub(client, ontology, monkeypatch):
    ingest(client.services, "pedidos_tienda", ORDERS)
    seen = {}
    monkeypatch.setattr(fam_related, "open_target", lambda uri, locator=None, **k: seen.update(uri=uri, locator=locator)
                        or {"ok": True, "url": "http://127.0.0.1:9/#/tx/12", "app": "ledger", "state": "", "exact": True})
    body = client.get("/api/datasets/pedidos_tienda/related/open", params={"uri": "hoard://ledger/tx/12", "locator": "l1"}).json()
    assert body["ok"] and body["exact"] and seen == {"uri": "hoard://ledger/tx/12", "locator": "l1"}
    assert ontology.count() == 0                 # opening asks the ontology nothing


def test_the_dataset_view_mounts_the_element_next_to_the_business_terms():
    page = (ROOT / "client/src/pages/DatasetsPage.jsx").read_text(encoding="utf-8")
    component = (ROOT / "client/src/components/FamilyRelated.jsx").read_text(encoding="utf-8")
    assert 'import FamilyRelated, { showsRelated } from "../components/FamilyRelated.jsx"' in page
    mount = "{showsRelated(ontology) && <FamilyRelated dataset={active} version={dataset.current_version} lang={lang} />}"
    assert mount in page and page.index("<OntologyPanel") < page.index(mount)
    assert 'export const showsRelated = (ontology) => ontology.state !== "off" && ontology.state !== "loading";' in component
    assert "const SCRIPT = `${BASE}api/family/related.js`;" in component
    assert "`${BASE}api/datasets/${encodeURIComponent(dataset)}/related`" in component
    assert "uri={`hoard://nightingale/dataset/${dataset}`}" in component
    assert "key={`${dataset}:${version}`}" in component
    tag = re.search(r"<hoard-related[^>]*/>", component, re.S).group(0)
    for attribute in ("title=", "text-from=", "scope=", "item-title="):
        assert attribute not in tag, attribute
