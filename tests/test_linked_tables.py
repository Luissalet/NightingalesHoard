"""A table of another app: opened with its rows, changed here and sent back as a proposal, cell by cell."""

from __future__ import annotations

import copy

import pytest

from nightingale import hoard_source, recipes, tables
from nightingale.hoard_link import fam_proposals as fp
from nightingale.hoard_link.agentkit import AppError
from nightingale.workbench.engine import DataError

URI = "hoard://ledger/month/2026-12"
DOC = {"title": "Diciembre", "rows": [
    {"id": 41, "concepto": "Luz", "importe": 86.42, "dia": "2026-12-02", "pagado": True, "etiquetas": ["casa"]},
    {"id": 42, "concepto": "Cena", "importe": 41, "dia": "2026-12-05", "pagado": False, "etiquetas": []},
    {"id": 43, "concepto": "007", "importe": None, "dia": None, "pagado": None, "etiquetas": []}], "notas": [{"id": "n1", "text": "x"}]}


@pytest.fixture()
def ledger(tmp_path, monkeypatch):
    """An app that keeps proposals, behind the same call the Hub would carry."""
    doc = copy.deepcopy(DOC)

    def apply(_ctx, ref, value):
        rows, parts = doc["rows"], ref.parts
        at = next((i for i, r in enumerate(rows) if str(r["id"]) == parts[1]), None)
        if len(parts) == 3:
            rows[at][parts[2]] = value
        elif value is fp.MISSING:
            rows.pop(at)
        else:
            rows.append({**value, "id": 99})
            return "rows/99"
        return None

    shelf = fp.Proposals(tmp_path / "ledger", app="ledger", emit=lambda *_: None)
    shelf.kind("month", load=lambda _c, i: doc if i == "2026-12" else None, apply=apply)

    def call(app, tool, args, timeout):
        assert app == "ledger"
        try:
            return {"ok": True, "result": shelf.call_tool(tool, args, agent="nightingale")}
        except AppError as error:
            return {"ok": False, "error": str(error)}

    monkeypatch.setattr(hoard_source, "_hub_call", call)
    yield shelf, doc
    shelf.close()


def test_there_and_back(services, ledger):
    shelf, doc = ledger
    out = tables.open_table(services, URI)
    assert out["name"] == "diciembre_rows" and out["row_count"] == 3 and {c["name"]: c["type"] for c in out["columns"]} == {
        "id": "BIGINT", "concepto": "VARCHAR", "importe": "DOUBLE", "dia": "DATE", "pagado": "BOOLEAN", "etiquetas": "VARCHAR"}
    name = out["name"]
    assert services.preview(name)["rows"][2]["concepto"] == "007"
    recipes.edit_cells(services, name, [{"row": 42, "column": "importe", "value": "45,20"}, {"row": 43, "column": "dia", "value": "6/12/2026"}], delete=[41])
    recipes.edit_cells(services, name, insert=[{"values": {"id": 900, "concepto": "Agua", "importe": 38}}])
    services.transform_apply(name, "text", {"column": "concepto", "op": "upper"})
    services.transform_apply(name, "derive", {"name": "iva", "expr": "importe * 0.21"})
    found = tables.changes(services, name)
    assert found["new_columns"] == ["iva"] and [d["row"] for d in found["delete"]] == [41]
    assert found["insert"] == [{"row": 900, "values": {"id": 900, "concepto": "AGUA", "importe": 38, }}]
    assert {(c["row"], c["column"], c["after"]) for c in found["set"]} == {(42, "importe", 45.2), (43, "dia", "2026-12-06"), (42, "concepto", "CENA")}
    sent = tables.send_back(services, name, "Repaso de diciembre")
    got = shelf.get(sent["proposal"])
    assert got["request"] == "Repaso de diciembre" and got["counts"]["pending"] == 5 and doc == DOC
    by_path = {c["path"]: c for c in got["changes"]}
    assert by_path["rows/42/concepto"]["reason"].startswith("Texto de concepto") and by_path["rows/42/importe"]["before"] == 41
    shelf.decide(sent["proposal"], keep=[by_path["rows/42/importe"]["n"], by_path["rows/41"]["n"]], discard=[by_path["rows/42/concepto"]["n"]])
    assert [r["id"] for r in doc["rows"]] == [42, 43] and doc["rows"][0]["importe"] == 45.2
    state = tables.state(services, name)
    assert state["sent"]["counts"]["kept"] == 2 and state["changes"] == 5
    # what was kept is no longer a difference once the table is read again, and a new round goes in the same proposal
    services.refresh(name)
    left = tables.changes(services, name)
    assert not left["delete"] and ("importe" not in {c["column"] for c in left["set"]})
    assert tables.send_back(services, name)["proposal"] == sent["proposal"]


def test_opening_twice_is_the_same_table(services, ledger):
    _shelf, doc = ledger
    first = tables.open_table(services, URI)
    doc["rows"][0]["importe"] = 90
    again = tables.open_table(services, URI)
    assert again["id"] == first["id"] and again["already"] and services.preview(first["name"])["rows"][0]["importe"] == 90
    other = tables.open_table(services, URI, path="notas")
    assert other["id"] != first["id"] and other["row_count"] == 1


def test_what_cannot_go_back_says_so(services, ledger, tmp_path):
    out = tables.open_table(services, URI)
    with pytest.raises(DataError, match="nothing to send back"):
        tables.send_back(services, out["name"])
    services.transform_apply(out["name"], "group", {"group_by": ["pagado"], "aggregations": [{"fn": "sum", "column": "importe"}]})
    assert tables.changes(services, out["name"])["cannot"] == "rows"
    with pytest.raises(DataError, match="one row per id"):
        tables.send_back(services, out["name"])
    # an app that cannot be read row by row: the file it exported opens as a copy
    csv = tmp_path / "otra.csv"
    csv.write_text("a,b\n1,2\n", encoding="utf-8")
    copied = tables.open_table(services, "hoard://ledger/other/1", file=str(csv), title="Otra")
    assert copied["name"] == "otra" and copied["link"] is None and copied["copy_of"] == "hoard://ledger/other/1"


def test_family_things_previews_and_exports(client):
    services = client.services
    services.ingest_text("a,b\nx,1\ny,2\n", "letras")
    chart = services.chart_create("letras", "bar", x="a", y="b", agg="sum", name="Letras")["chart_id"]
    things = {t["uri"]: t for t in client.get("/api/family/things").json()["things"]}
    uri = f"hoard://nightingale/dataset/{services.meta.get_dataset('letras')['id']}"
    assert things[uri]["type"] == "table" and things[uri]["summary"] == "2 filas, 2 columnas"
    revision = things[uri]["revision"]
    block = client.get("/api/family/things/preview", params={"uri": uri}).json()["blocks"][0]
    assert block["as"] == "table" and block["rows"] == [["x", 1], ["y", 2]]
    picture = client.get("/api/family/things/preview", params={"uri": f"hoard://nightingale/chart/{chart}"}).json()["blocks"]
    assert picture[0]["as"] == "image" and client.get(picture[0]["src"]).content[:4] == b"\x89PNG"
    for kind in ("csv", "xlsx", "json", "parquet"):
        got = client.get("/api/family/material", params={"uri": uri, "type": f"table/{kind}", "raw": 1})
        assert got.status_code == 200 and got.content, kind
    recipes.edit_cells(services, "letras", [{"row": 1, "column": "b", "value": 5}])
    now = client.get("/api/family/things", params={"uri": uri}).json()["things"][0]
    assert now["revision"] != revision and b"x,5" in client.get("/api/family/material", params={"uri": uri, "type": "table/csv", "raw": 1}).content
