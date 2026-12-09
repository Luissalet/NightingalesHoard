"""The SQL editor and the agent read the same replayable query history."""

import json


def test_query_history_keeps_complete_sql(client):
    client.services.ingest_text("region,amount\nnorth,5\nsouth,8\nnorth,3\n", "inventory")
    sql = "SELECT " + " " * 520 + "SUM(amount) AS total FROM inventory WHERE region = 'north'"
    response = client.post("/api/query", json={"sql": sql, "limit": 25})
    assert response.status_code == 200
    result = response.json()
    assert result["rows"] == [{"total": 8}]

    args = client.get("/api/log/" + result["log_id"]).json()["input_json"]
    assert json.loads(args) == {"sql": sql, "limit": 25}
    assert client.post("/api/query", json=json.loads(args)).json()["rows"] == result["rows"]
