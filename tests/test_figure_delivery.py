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
        sent.append((app, method, args))
        if method == "atlas_file_upload":
            return {"ok": True}
        if method == "register_work_file":
            return {"status": "done", "result": {"uri": "hoard://atlas/file/figure", "revision": "png-1"}}
        assert method == "attach_finding"
        return {"status": "done", "result": {"uri": "hoard://mercator/post/posted", "revision": "2", "locator": "finding:1"}}

    monkeypatch.setattr(figure_delivery, "render_png", render)
    monkeypatch.setattr(family_delivery, "reply", reply)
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
