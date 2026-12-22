import base64
import json

from nightingale import family_delivery, figure_delivery, figures


def test_send_figure_keeps_the_confirmed_reference_and_uses_frozen_rows(client, monkeypatch):
    svc = client.services
    svc.ingest_text("region,amount\nnorth,5\nnorth,7\n", "stock")
    chart_id = svc.chart_create("stock", "bar", x="region", y="amount")["chart_id"]
    figure = figures.publish(svc, chart_id)
    sent = []
    observed = []

    def render(spec, data, **kwargs):
        observed.extend(data["rows"])
        return b"synthetic-image"

    def reply(app, method, args):
        if method == "atlas_projects":
            return {"projects": [{"id": "example", "name": "Sample project", "created": 1, "sphere": "personal"}]}
        sent.append((app, method, args))
        if method == "atlas_file_upload":
            return {"ok": True}
        if method == "register_work_file":
            return {"status": "done", "result": {"uri": "hoard://atlas/file/figure", "revision": "png-1"}}
        if method == "deck_from_sections":
            return {"status": "done", "result": {"uri": "hoard://cicero/deck/example", "revision": "1"}}
        assert method == "attach_finding"
        return {"status": "done", "result": {"uri": "hoard://mercator/post/posted", "revision": "2", "locator": "finding:1"}}

    monkeypatch.setattr(figure_delivery, "render_png", render)
    monkeypatch.setattr(family_delivery, "reply", reply)
    assert client.get("/api/family/figure-projects").json()["projects"][0]["ref"] == {
        "uri": "hoard://atlas/project/example", "revision": "1"}
    args = {"figure_id": figure["id"], "destination": "mercator",
            "project": {"uri": "hoard://atlas/project/example", "revision": "1"},
            "target": {"uri": "hoard://mercator/post/posted", "revision": "1"},
            "period": {"from": "2027-01-01T00:00:00Z", "until": "2027-02-01T00:00:00Z"}}
    delivered = client.post("/api/figures/send", json=args).json()
    assert delivered["result"]["locator"] == "finding:1"
    assert client.post("/api/figures/send", json=args).json() == delivered
    assert client.get(f"/api/figures/{figure['id']}/deliveries").json()["receipts"] == [delivered]
    assert len(sent) == 3 and observed == [{"x": "north", "y": 12}]
    assert sent[-1][2]["payload"]["rows"] == {**figure["ref"], "locator": "rows"}
    assert sent[-1][2]["payload"]["figure"]["sha256"] == family_delivery.checksum(b"synthetic-image")

    args["destination"] = "cicero"
    args.pop("target")
    args.pop("period")
    presentation = client.post("/api/figures/send", json=args).json()
    assert presentation["result"]["uri"] == "hoard://cicero/deck/example"
    chart_block = json.loads(base64.b64decode(sent[-3][2]["data"]))
    assert chart_block["type"] == "chart" and chart_block["series"][0]["values"] == [12]
    assert sent[-1][2]["payload"]["sections"][0]["figures"][0]["mime"] == "application/json"


def test_a_renewed_figure_takes_the_place_of_the_earlier_one_in_its_chapter(client, monkeypatch, tmp_path):
    svc = client.services
    table = tmp_path / "ventas.csv"
    table.write_text("mes,libros\nenero,120\nfebrero,150\nabril,180\n")
    svc.ingest_file(str(table), "ventas")
    chart = svc.chart_create("ventas", "bar", x="mes", y="libros", title="Libros por mes")
    figure = figures.publish(svc, chart["chart_id"])
    assert [row["x"] for row in figure["data"]["rows"]] == ["enero", "febrero", "abril"]       # not in the alphabet's order
    sent = []

    def reply(app, method, args):
        if method == "atlas_projects":
            return {"projects": [{"id": p, "name": n, "created": 1, "sphere": "personal"} for p, n in made]}
        sent.append((app, method, args))
        if method == "atlas_project_create":
            made.append(("shelf", args["name"]))
            return {"project": {"id": "shelf", "created": 1, "sphere": "personal"}}
        if method == "register_work_file":
            return {"status": "done", "result": {"uri": "hoard://atlas/file/" + args["payload"]["sha256"][:8], "revision": args["payload"]["sha256"]}}
        if method == "draft_from_evidence":
            return {"status": "done", "result": {"uri": "hoard://writer/project/p1", "locator": "writing/w1", "revision": "1"},
                    "details": {"writing_id": "w1", "title": "Capítulo 4"}}
        return {"ok": True}

    made = []
    monkeypatch.setattr(figure_delivery, "render_png", lambda spec, data, **kwargs: json.dumps(data["rows"]).encode())
    monkeypatch.setattr(family_delivery, "reply", reply)
    first = client.post("/api/figures/send", json={"figure_id": figure["id"], "destination": "writer", "lang": "es",
                                                   "target": {"uri": "hoard://writer/project/p1"}}).json()
    assert first["status"] == "done" and first["project"] == "hoard://atlas/project/shelf" and made == [("shelf", "Figuras")]
    draft = sent[-1][2]
    assert draft["payload"]["sections"][0]["key"] == figure["id"] and draft["origin"]["uri"] == figure["ref"]["uri"]
    assert draft["payload"]["sections"][0]["body"] == "Datos de ventas, 3 filas."

    table.write_text("mes,libros\nenero,120\nfebrero,150\nabril,240\n")
    svc.refresh("ventas")
    fresh = client.post(f"/api/figures/{figure['id']}/refresh").json()
    assert fresh["id"] != figure["id"] and fresh["status"]["chapters"] == [
        {"uri": "hoard://writer/writing/w1", "title": "Capítulo 4", "current": False, "lang": "es"}]
    renewed = client.post(f"/api/figures/{fresh['id']}/chapters").json()
    assert renewed == {"ok": True, "chapters": [{"uri": "hoard://writer/writing/w1", "title": "Capítulo 4", "status": "done"}]}
    again = sent[-1][2]
    assert again["payload"]["project"]["uri"] == "hoard://writer/writing/w1" and len(made) == 1
    assert again["origin"] == {"uri": figure["ref"]["uri"], "revision": fresh["id"]}
    assert again["payload"]["sections"][0]["key"] == figure["id"] and again["request_id"] != draft["request_id"]
    assert again["payload"]["sections"][0]["citations"][0]["source"]["uri"] == fresh["ref"]["uri"]          # the source it opens is the new one
    assert client.post(f"/api/figures/{fresh['id']}/chapters").json()["chapters"][0]["status"] == "current"


def test_the_places_a_figure_can_go_to_come_from_the_hub(client, monkeypatch):
    rows = [{"uri": "hoard://writer/writing/w1", "kind": "writing", "title": "Capítulo 4", "project": {"title": "La sal"}, "summary": "900 palabras"},
            {"uri": "hoard://writer/character/c1", "kind": "character", "title": "Inés"},
            {"uri": "hoard://writer/project/p1", "kind": "project", "title": "La sal", "summary": "5 capítulos"}]
    asked = []
    monkeypatch.setattr(figure_delivery._hubclient, "fetch", lambda url, *a, **k: asked.append(url) or (200, {"ok": True, "things": rows}))
    got = client.get("/api/family/figure-targets?destination=writer&q=sal").json()
    assert [(row["uri"], row["detail"]) for row in got["targets"]] == [("hoard://writer/writing/w1", "La sal"), ("hoard://writer/project/p1", "5 capítulos")]
    assert "app=writer" in asked[0] and "q=sal" in asked[0]
    monkeypatch.setattr(figure_delivery._hubclient, "fetch", lambda *a, **k: (None, None))
    assert client.get("/api/family/figure-targets?destination=mercator").json() == {"status": "unavailable", "targets": []}
