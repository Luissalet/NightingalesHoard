"""Publish the same schema-only dataset card through HTTP and the MCP tool."""

import asyncio

from nightingale.agent_tools import call_tool
from nightingale.hoard_link import fam_know


def test_dataset_card_is_stable_and_uses_the_selected_version(client, monkeypatch):
    svc = client.services
    svc.ingest_text("region,amount\nsynthetic-region,42\nother,7\n", "inventory")
    svc.transform_apply("inventory", "drop", {"columns": ["amount"]})
    sent = []

    def remember(item, *, idempotency_key, timeout_s):
        sent.append((item, idempotency_key))
        return {"ok": len(sent) > 1, "queued": len(sent) == 1}

    monkeypatch.setattr(fam_know, "remember", remember)
    reply = client.post("/api/datasets/inventory/memory?version=0").json()
    assert reply["queued"]
    sent_by_mcp = asyncio.run(call_tool(svc, "data_publish", {"dataset": "inventory", "version": 0}))
    assert sent_by_mcp["ok"] and sent_by_mcp["uri"] == reply["uri"]
    assert sent[0] == sent[1]
    item = sent[0][0]
    assert item["uri"] == reply["uri"] and item["kind"] == "dataset"
    assert item["meta"] == {"dataset_version": 0, "row_count": 2, "columns": [
        {"name": "region", "type": "VARCHAR"}, {"name": "amount", "type": "BIGINT"}]}
    assert "synthetic-region" not in str(item)
