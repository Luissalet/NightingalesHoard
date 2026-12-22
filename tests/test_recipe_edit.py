"""Cells written by hand, a recipe edited anywhere, and the comparison that shows what a change would do before it is made."""

from __future__ import annotations

import pytest

from nightingale import recipes
from nightingale.workbench.engine import DataError

CSV = "concepto,importe,uds,dia\nTubo,2.5,4,2026-01-10\nTuerca,0.12,100,2026-01-12\nPlaca,14,1,\nTuerca,0.12,100,2026-01-12\n"


@pytest.fixture()
def table(services):
    services.ingest_text(CSV, "piezas")
    return services


def column(services, name, dataset="piezas"):
    return [r[name] for r in services.preview(dataset, limit=100)["rows"]]


def test_typing_joins_one_step_and_reads_spanish_values(table):
    recipes.edit_cells(table, "piezas", [{"row": 1, "column": "importe", "value": "3,75"}])
    recipes.edit_cells(table, "piezas", [{"row": 3, "column": "dia", "value": "5/2/2026"}, {"row": 2, "column": "uds", "value": 7.5}])
    assert column(table, "importe") == [3.75, 0.12, 14.0, 0.12] and column(table, "dia")[2] == "2026-02-05" and column(table, "uds")[1] == 7.5
    steps = table.recipe("piezas")["steps"]
    assert [s["op"] for s in steps] == ["ingest", "edit"] and len(steps[1]["params"]["cells"]) == 3
    # writing the first value back leaves nothing of that cell
    recipes.edit_cells(table, "piezas", [{"row": 1, "column": "importe", "value": 2.5}])
    assert {c["column"] for c in table.recipe("piezas")["steps"][1]["params"]["cells"]} == {"dia", "uds"}
    with pytest.raises(DataError, match="«caro» does not fit importe"):
        recipes.edit_cells(table, "piezas", [{"row": 1, "column": "importe", "value": "caro"}])
    with pytest.raises(DataError, match="no row 9"):
        recipes.edit_cells(table, "piezas", [{"row": 9, "column": "importe", "value": 1}])


def test_two_windows_typing_at_once_keep_both_and_undoing_one_leaves_the_other(table):
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda row: recipes.edit_cells(table, "piezas", [{"row": row, "column": "uds", "value": row * 1000}]), (1, 2, 3, 4)))
    assert column(table, "uds") == [1000, 2000, 3000, 4000]
    mine = recipes.edit_cells(table, "piezas", [{"row": 1, "column": "concepto", "value": "Tubo largo"}])
    recipes.edit_cells(table, "piezas", [{"row": 2, "column": "concepto", "value": "Tuerca M4"}])
    with pytest.raises(recipes.ChangedError):
        recipes.set_steps(table, "piezas", mine["previous"], expected=mine["recipe"])
    assert column(table, "concepto")[:2] == ["Tubo largo", "Tuerca M4"]
    last = recipes.edit_cells(table, "piezas", [{"row": 3, "column": "concepto", "value": "Placa fina"}])
    assert last["recipe"] == table.recipe("piezas")["recipe"]
    recipes.set_steps(table, "piezas", last["previous"], expected=last["recipe"])
    assert column(table, "concepto")[:3] == ["Tubo largo", "Tuerca M4", "Placa"]


def test_rows_go_in_and_out_where_asked(table):
    recipes.edit_cells(table, "piezas", insert=[{"values": {"concepto": "Eje", "importe": "9,9"}, "after": 1}, {"values": {"concepto": "Fin"}}], delete=[3])
    assert column(table, "concepto") == ["Tubo", "Eje", "Tuerca", "Tuerca", "Fin"] and column(table, "importe")[1] == 9.9


def test_a_step_in_the_middle_changes_and_the_rest_is_built_again(table):
    table.transform_apply("piezas", "derive", {"name": "total", "expr": "importe * uds"})
    table.transform_apply("piezas", "filter", {"expr": "total > 11"})
    assert column(table, "concepto") == ["Tuerca", "Placa", "Tuerca"]
    first = table.recipe("piezas")["steps"][1]["step_id"]
    out = recipes.change_step(table, "piezas", first, "edit", params={"name": "total", "expr": "importe * uds * 2"})
    assert column(table, "concepto") == ["Tubo", "Tuerca", "Placa", "Tuerca"] and column(table, "total")[0] == 20
    assert [s["step_id"] for s in table.recipe("piezas")["steps"]][1] == first                      # the step keeps its name
    # one that no longer works changes nothing
    with pytest.raises(DataError, match=r"step 1 \(filter\)"):
        recipes.change_step(table, "piezas", first, "remove")
    assert len(table.recipe("piezas")["steps"]) == 3 and column(table, "total")[0] == 20
    recipes.set_steps(table, "piezas", out["previous"])
    assert column(table, "concepto") == ["Tuerca", "Placa", "Tuerca"]
    assert "ds_" in table.recipe("piezas", "export")["sql_script"] and "__new_" not in table.recipe("piezas", "export")["sql_script"]


def test_trace_pairs_the_rows_and_writes_nothing(table):
    got = recipes.trace(table, "piezas", [{"op": "replace", "params": {"column": "concepto", "pattern": "Tuerca", "replacement": "Rosca"}}, {"op": "filter", "params": {"expr": "uds > 1"}}])
    assert got["mapped"] and got["changed"] == {"concepto": 2} and got["removed_rows"] == 1 and got["total"] == 4
    position, before, after = got["rows"][1]
    assert (position, before[0], after[0]) == (2, "Tuerca", "Rosca") and got["rows"][2][2] is None
    assert recipes.trace(table, "piezas", [{"op": "drop_duplicates", "params": {}}])["removed_rows"] == 1
    grouped = recipes.trace(table, "piezas", [{"op": "group", "params": {"group_by": ["concepto"], "aggregations": [{"fn": "sum", "column": "uds"}]}}])
    assert not grouped["mapped"] and grouped["row_count"] == 3 and grouped["row_count_before"] == 4
    assert table.recipe("piezas")["current_version"] == 0
    with table.engine.lock() as conn:
        assert not [r for r in conn.execute("SELECT table_name FROM duckdb_tables()").fetchall() if r[0].startswith("__")]


def test_the_grid_reads_by_pages_sorted_and_searched(table):
    page = recipes.rows(table, "piezas", sort="importe", desc=True, limit=2)
    assert [r[0] for r in page["rows"]] == [3, 1] and page["total"] == 4                             # the position is the one in the table
    assert recipes.rows(table, "piezas", search="tuer")["total"] == 2
    assert recipes.rows(table, "piezas", where="uds = 1")["rows"][0][1] == "Placa"
    with pytest.raises(ValueError):
        recipes.rows(table, "piezas", where="1=1); DROP TABLE datasets; --")


def test_a_refreshed_source_keeps_only_the_edits_that_still_fit(services, tmp_path):
    path = tmp_path / "piezas.csv"
    path.write_text(CSV, encoding="utf-8")
    services.ingest_file(str(path), "piezas")
    recipes.edit_cells(services, "piezas", [{"row": 1, "column": "importe", "value": 3}, {"row": 2, "column": "importe", "value": 1}])
    path.write_text(CSV.replace("Tubo,2.5", "Tubo,2.9"), encoding="utf-8")
    services.refresh("piezas")
    assert column(services, "importe")[:2] == [2.9, 1.0]                                              # the first had changed at its source


def test_proposals_over_cells_and_steps(client):
    services = client.services
    services.ingest_text(CSV, "piezas")
    services.transform_apply("piezas", "derive", {"name": "total", "expr": "importe * uds"})
    uri = f"hoard://nightingale/dataset/{services.meta.get_dataset('piezas')['id']}"
    head = {"Authorization": f"Bearer {services.token}", "X-Hoard-Mode": "propose", "X-Agent-Session": "s"}

    def tool(name, **arguments):
        got = client.post("/api/agent/call", headers=head, json={"name": name, "arguments": arguments, "reason": "Repaso"})
        assert got.status_code == 200, got.text
        return got.json()

    tool("data_cells", dataset="piezas", cells=[{"row": 1, "column": "importe", "value": "3,5", "reason": "Precio nuevo"}, {"row": 3, "column": "uds", "value": 2}])
    tool("data_recipe", dataset="piezas", action="edit", step="1", params={"expr": "round(importe * uds * 1.21, 2)"})
    pid = tool("data_transform", dataset="piezas", op="filter", params={"expr": "total > 15"}, preview=False)["proposal"]["id"]
    assert services.recipe("piezas")["current_version"] == 1                                          # nothing applied yet
    got = client.get(f"/api/family/proposals/{pid}").json()
    assert [(c["op"], c["before"], c["after"]) for c in got["changes"][:3]] == [("set", 2.5, 3.5), ("set", 1, 2), ("set", "importe * uds", "round(importe * uds * 1.21, 2)")]
    assert got["changes"][0]["label"] == "Tubo, importe" and got["changes"][0]["reason"] == "Precio nuevo"
    shown = client.post("/api/datasets/piezas/trace", json={"proposal": pid, "changes": [3]}).json()
    assert shown["changed"] == {"total": 4}
    done = client.post(f"/api/family/proposals/{pid}/decide", json={"keep": [1, 3], "discard": [2]}).json()
    assert len(done["kept"]) == 2 and not done["failed"]
    assert column(services, "importe")[0] == 3.5 and column(services, "uds")[2] == 1 and column(services, "total")[0] == 12.1      # 2.5 × 4 × 1.21: the hand edit comes after
    client.post(f"/api/family/proposals/{pid}/undo", json={"changes": [1]})
    assert column(services, "importe")[0] == 2.5 and column(services, "total")[0] == 12.1
    client.post(f"/api/family/proposals/{pid}/ready", json={})
    last = client.post(f"/api/family/proposals/{pid}/decide", json={"keep": "all"}).json()
    assert last["proposal"]["status"] == "closed" and not last["failed"]
    assert column(services, "concepto") == ["Placa"] and column(services, "total") == [16.94]
