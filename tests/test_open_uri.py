"""Open by URI: the central memory's names for this app (``dataset/<id>``, ``chart/<id>``, ``dashboard/<slug>``,
``term/<sha256 of [model, role, name]>``) resolve to the page that shows the item, and the manifest's
``x-family.open`` is valid under the Hub's own rules. All data is invented; the memory and the Hub are never contacted."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
from pathlib import Path
from urllib.parse import quote

import pytest

from nightingale.agent_tools import call_tool
from nightingale.open_uri import KINDS, term_digest, terms

ROOT = Path(__file__).resolve().parents[1]
HUB = ROOT.parent / "Hoard Hub"
NAME = "Ventas año 2026 (región sur)"
#: ingest turns every dataset name into an identifier (lower-case ASCII letters, digits, "_"): this is the name the page uses
STORED = "ventas_ano_2026_region_sur"

SEMANTIC_YAML = """
version: 1
models:
  ventas:
    dataset: ventas
    time_dimension: fecha
    dimensions:
      región: {column: region}
    metrics:
      importe total: {expr: "SUM(importe)"}
"""
DASHBOARD_YAML = """
version: 1
name: Panel de prueba ñ
model: ventas
tabs:
  - name: Resumen
    rows:
      - widgets:
          - {type: metric, metric: importe total}
"""


def importer_term(model, role, name):
    """The importer's digest, written out: default separators, sorted keys, no ASCII escaping."""
    data = json.dumps([model, role, name], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


@pytest.fixture
def seeded(client):
    csv = "fecha,region,importe\n" + "\n".join(f"2026-0{1 + i % 6}-1{i % 9},{'NS'[i % 2]},{10 + i}" for i in range(30))
    r = client.post("/api/sources/ingest", json={"kind": "paste", "text": csv, "name": NAME, "fmt": "csv"})
    assert r.status_code == 200, r.text
    row = client.services.meta.get_dataset(STORED)
    assert row is not None, [r["name"] for r in client.services.meta.list_datasets()]
    chart = client.services.chart_create(STORED, "bar", x="region", y="importe")
    assert client.put("/api/dac/semantic", json={"text": SEMANTIC_YAML}).status_code == 200
    slug = client.post("/api/dac/dashboards", json={"text": DASHBOARD_YAML}).json()["slug"]
    return client, row["id"], chart["chart_id"], slug


def test_the_term_digest_is_the_importers(seeded):
    assert term_digest("ventas", "metric", "importe total") == importer_term("ventas", "metric", "importe total")
    client = seeded[0]
    from nightingale.dac import semantic
    assert list(terms(semantic.load(client.services.config))) == [
        ("ventas", "model", "ventas"), ("ventas", "dimension", "región"), ("ventas", "metric", "importe total"),
        ("ventas", "time_dimension", "fecha")]


def test_each_kind_opens_its_page(seeded):
    client, dataset_id, chart_id, slug = seeded
    open_ = lambda uri: client.get("/api/open", params={"uri": uri}).json()
    body = open_(f"hoard://nightingale/dataset/{dataset_id}")
    assert body["ok"] and body["title"] == STORED and body["path"] == "#/datasets/" + STORED
    assert open_("hoard://nightingale/dataset/" + STORED)["path"] == body["path"]      # a name works too
    assert open_(f"hoard://nightingale/chart/{chart_id}")["path"] == f"#/charts/{chart_id}"
    assert open_(f"hoard://nightingale/dashboard/{quote(slug, safe='')}")["path"] == f"#/dashboards-code/{quote(slug, safe='')}"
    term = open_("hoard://nightingale/term/" + importer_term("ventas", "metric", "importe total"))
    assert term["term"] == {"model": "ventas", "role": "metric", "name": "importe total"}
    assert term["path"] == "#/dashboards-code?view=semantic&model=ventas&role=metric&name=importe%20total"
    assert "role=time_dimension&name=fecha" in open_("hoard://nightingale/term/" + importer_term("ventas", "time_dimension", "fecha"))["path"]


def test_unknown_items_and_other_apps_are_refused(seeded):
    client = seeded[0]
    for uri, status in (("hoard://nightingale/dataset/99999", 404), ("hoard://nightingale/dataset/" + "9" * 40, 404),
                        ("hoard://nightingale/chart/99999", 404), ("hoard://nightingale/chart/abc", 404),
                        ("hoard://nightingale/dashboard/no-existe", 404), ("hoard://nightingale/term/" + "0" * 64, 404),
                        ("hoard://nightingale/model/99999", 404), ("hoard://nightingale/dataset/%2F", 400),
                        ("hoard://nightingale/term/%2e%2e", 400), ("hoard://kafka/document/1", 400), ("nada", 400)):
        r = client.get("/api/open", params={"uri": uri})
        assert r.status_code == status, (uri, r.text)


def test_saved_sources_stories_and_dashboards_have_exact_routes(seeded):
    client, dataset_id, _, _ = seeded
    svc = client.services
    row = svc.meta.get_dataset_by_id(dataset_id)
    story = svc.meta.add_story(dataset_id, row["name"], "Synthetic story", {})
    dashboard = svc.dashboard_create("Synthetic dashboard")["dashboard_id"]
    for kind, ident, page in (("story", story, "story"), ("source", row["source_id"], "sources"),
                               ("saved-dashboard", dashboard, "dashboards")):
        result = client.get("/api/open", params={"uri": f"hoard://nightingale/{kind}/{ident}"})
        assert result.status_code == 200 and result.json()["path"] == f"#/{page}/{ident}"


def test_agent_can_resolve_the_same_address_without_opening_a_window(seeded):
    client, dataset_id, _, _ = seeded
    uri = f"hoard://nightingale/dataset/{dataset_id}"
    from_http = client.get("/api/open", params={"uri": uri}).json()
    from_tool = asyncio.run(call_tool(client.services, "data_open", {"uri": uri}))
    assert from_tool == {**from_http, "address": "/data/#/open?uri=" + quote(uri, safe="")}
    missing = asyncio.run(call_tool(client.services, "data_open", {"uri": "hoard://nightingale/story/99999"}))
    assert missing["code"] == "not_found"


def test_every_supported_type_is_declared_and_uses_the_arrival_route():
    assert {row["uri"].split("/")[3] for row in manifest_open()} == set(KINDS)
    for row in manifest_open():
        assert row["path"] == "/data/#/open?uri={uri}" + ("&locator={locator}" if "locator" in row else "")


def manifest_open():
    return json.loads((ROOT / "faustus-plugin.json").read_text(encoding="utf-8"))["x-family"]["open"]


HUB_CHECK = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
from hoard_link.hub.open_uri import check_manifest, resolve
family, cases = json.loads(sys.stdin.read())
apps = [{"id": "nightingale", "name": "Nightingale's Hoard", "url": "http://127.0.0.1:5189", "state": "running", "launchable": True, "family": family}]
print(json.dumps({"check": check_manifest(family), "resolved": [resolve(u, None, apps) for u in cases]}))
'''


def test_the_manifest_is_valid_and_resolves_under_the_hubs_own_rules():
    python = HUB / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    if not (HUB / "hoard_link/hub/open_uri.py").is_file() or not python.is_file():
        pytest.skip("the Hub's repository is not next to this one")
    cases = []
    for row in manifest_open():
        uri = row["uri"].replace("{id}", "12").replace("{slug}", quote("año 2026", safe=""))
        locator = row.get("locator", "").replace("{revision}", "42")
        cases.append(uri + ("#" + locator if locator else ""))
    out = subprocess.run([str(python), "-I", "-c", HUB_CHECK, str(HUB)], input=json.dumps([{"open": manifest_open()}, cases]),
                         capture_output=True, text=True, encoding="utf-8", timeout=60, check=True)
    result = json.loads(out.stdout)
    assert result["check"]["errors"] == [] and len(result["check"]["patterns"]) == len(manifest_open())
    for address, resolved in zip(cases, result["resolved"], strict=True):
        uri, _, locator = address.partition("#")
        assert resolved["exact"] is True and resolved["locator_used"] == bool(locator)
        suffix = "/data/#/open?uri=" + quote(uri, safe="")
        if locator:
            suffix += "&locator=" + quote(locator, safe="")
        assert resolved["url"].endswith(suffix)
