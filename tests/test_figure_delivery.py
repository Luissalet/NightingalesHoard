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
