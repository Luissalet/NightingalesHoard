from nightingale import family_delivery, figures
from nightingale.hoard_link import fam_know


def test_publish_figure_links_its_exact_source_revision(client, monkeypatch):
    svc = client.services
    svc.ingest_text("region,amount\nnorth,5\nnorth,7\n", "inventory")
    chart_id = svc.chart_create("inventory", "bar", x="region", y="amount")["chart_id"]
    figure = figures.publish(svc, chart_id)
    cards, edges = [], []

    def remember(card, **params):
        cards.append((card, params))
        return {"ok": len(cards) > 1, "queued": len(cards) == 1}

    def link(app, tool, args):
        edges.append((app, tool, args))
        return {"ok": True, "edge_id": "hoard://mopple/revision-edge/sample"}

    monkeypatch.setattr(fam_know, "remember", remember)
    monkeypatch.setattr(family_delivery, "reply", link)
    route = f"/api/figures/{figure['id']}/memory"
    assert client.post(route).json()["queued"] and not edges
    assert client.post(route).json()["linked"]
    assert cards[0] == cards[1]
    card = cards[0][0]
    assert card["meta"]["rows"] == {**figure["ref"], "locator": "rows"}
    app, tool, edge = edges[0]
    assert (app, tool) == ("mopple", "mopple_link_revision")
    assert edge["source"]["revision"] == figure["source"]["revision"] and edge["result"] == figure["ref"]
    assert edge["source"]["locator"] == "revision:" + figure["source"]["revision"]
