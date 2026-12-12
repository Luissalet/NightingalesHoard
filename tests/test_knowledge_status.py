"""The ``knowledge`` block of /api/health that the hub's memory panel reads: ontology (read) and publish lanes."""

from __future__ import annotations

import json

import pytest

from nightingale import knowledge_status
from nightingale import ontology as onto
from nightingale.hoard_link import fam_know

from test_ontology_terms import TERMS, Clock, FakeMemory, ORDERS, ingest


@pytest.fixture(autouse=True)
def _fresh():
    knowledge_status._reset_for_tests()
    yield
    knowledge_status._reset_for_tests()


def test_health_reports_ontology_and_publish_lanes(client, monkeypatch):
    monkeypatch.setenv(onto.SETTING_ENV, "suggest")
    fake = FakeMemory()
    client.services.ontology = onto.OntologyHints(client.services.config.data_dir, caller=fake, clock=Clock())
    lanes = client.get("/api/health").json()["knowledge"]["lanes"]
    assert lanes["ontology"]["backend"] == "mopple" and lanes["ontology"]["mopple_reachable"] is None
    assert lanes["publish"]["published"] == 0 and lanes["publish"]["refused"] == 0

    ingest(client.services, "prueba_orders", ORDERS)
    assert client.services.data_terms("prueba_orders")["status"] == "ok"
    ontology = client.get("/api/health").json()["knowledge"]["lanes"]["ontology"]
    assert ontology["mopple_reachable"] is True and ontology["served_by_mopple"] >= 1 and ontology["errors"] == 0
    assert ontology["note"] == f"{sum(t['state'] == 'ratified' for t in TERMS)} ratified terms"
    text = json.dumps(ontology).lower()
    assert all(t["name"] not in text for t in TERMS)  # counts and times only, never a term

    fake.down = True
    client.services.ontology.forget()
    client.services.data_terms("prueba_orders")
    ontology = client.get("/api/health").json()["knowledge"]["lanes"]["ontology"]
    assert ontology["mopple_reachable"] is False and ontology["errors"] == 1 and "not reachable" in ontology["last_error"]

    monkeypatch.setenv(onto.SETTING_ENV, "off")
    assert client.get("/api/health").json()["knowledge"]["lanes"]["ontology"]["backend"] == "local"


def test_publications_are_counted_and_a_refusal_clears(client, monkeypatch):
    answers = [{"ok": False, "kind": "tool_error", "error": "refused by test"}, {"ok": True, "result": {"ok": True}}]
    monkeypatch.setattr(fam_know, "remember", lambda item, idempotency_key=None, timeout_s=30: answers.pop(0))
    ingest(client.services, "prueba_sales", ORDERS)
    assert client.services.publish_dataset("prueba_sales")["ok"] is False
    lane = client.get("/api/health").json()["knowledge"]["lanes"]["publish"]
    assert (lane["published"], lane["refused"], lane["last_error"]) == (0, 1, "refused by test")
    assert client.services.publish_dataset("prueba_sales")["ok"] is True
    lane = client.get("/api/health").json()["knowledge"]["lanes"]["publish"]
    assert (lane["published"], lane["refused"], lane["last_error"]) == (1, 0, "")
