from nightingale import figures


def test_published_figure_survives_replacing_two_rows(client, tmp_path):
    svc = client.services
    path = tmp_path / "synthetic.csv"
    path.write_text("region,amount\nnorth,5\nnorth,7\nsouth,80\n", encoding="utf-8")
    svc.ingest_file(str(path), "example")
    chart_id = svc.chart_create("example", "bar", x="region", y="amount", filter="region = 'north'")["chart_id"]
    first = client.post(f"/api/charts/{chart_id}/publish").json()
    path.write_text("region,amount\nnorth,10\nnorth,30\nsouth,80\n", encoding="utf-8")
    svc.refresh("example")
    next_figure = figures.publish(svc, chart_id)
    assert first["data"]["rows"] == [{"x": "north", "y": 12}]
    assert next_figure["data"]["rows"] == [{"x": "north", "y": 40}]
    assert first["source"]["revision"] != next_figure["source"]["revision"]
    assert client.get(f"/api/figures/{first['id']}/rows").json()["rows"] == [
        {"region": "north", "amount": 5}, {"region": "north", "amount": 7}]
    address = first["ref"]["uri"]
    assert client.get("/api/open", params={"uri": address}).json()["path"] == f"#/figures/{first['id']}"
    assert client.get("/api/open", params={"uri": address, "locator": "rows"}).json()["path"] == f"#/figures/{first['id']}?view=rows"


def test_older_chart_and_lost_rows_are_reproduced_from_the_original_selection(client, tmp_path):
    svc = client.services
    path = tmp_path / "synthetic.csv"
    path.write_text("region,amount\nnorth,5\nnorth,7\nsouth,80\n", encoding="utf-8")
    svc.ingest_file(str(path), "example")
    chart_id = svc.chart_create("example", "bar", x="region", y="amount", filter="region = 'north'")["chart_id"]
    svc.meta.db.execute("UPDATE versions SET created_at='2000-01-01T00:00:00Z'")
    svc.meta.db.execute("UPDATE charts SET created_at='2000-01-02T00:00:00Z' WHERE id=?", (chart_id,))
    svc.transform_apply("example", "filter", {"expr": "amount > 6"})
    assert figures.publish(svc, chart_id)["data"]["rows"] == [{"x": "north", "y": 7}]
    figure = figures.publish(svc, chart_id, as_saved=True)
    assert figure["data"]["rows"] == [{"x": "north", "y": 12}]
    svc.engine.drop_table("figure_" + figure["id"])
    assert figures.rows(svc, figure["id"])["rows"] == [{"region": "north", "amount": 5}, {"region": "north", "amount": 7}]


def test_an_installation_from_before_the_figures_gets_their_tables(tmp_path):
    from nightingale import db
    from nightingale.hoard_link import sqlkit

    old = sqlkit.Database(tmp_path / "nightingale-meta.sqlite",
                          migrations=[db._SCHEMA, db._ACTIONS_SCHEMA, db._STORY_SCHEMA], foreign_keys=True)
    old.close()
    store = db.connect(tmp_path)
    assert store.query("SELECT * FROM published_figures") == []
    assert store.query("SELECT * FROM family_deliveries") == []
    store.close()
