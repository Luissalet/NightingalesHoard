import json

from nightingale import family_delivery


def test_receive_two_revisions_with_stable_receipts_and_declared_types(client, monkeypatch):
    raw = [b"code,amount\n001,5\n002,7\n"]
    calls = []

    def download(asset):
        calls.append(asset.file.revision)
        return raw[0], "stock.csv"

    monkeypatch.setattr(family_delivery, "download", download)
    data = {"v": 1, "request_id": "stock-1", "flow_id": "stock",
            "origin": {"uri": "hoard://atlas/file/sample-stock", "revision": "1"},
            "project": {"uri": "hoard://atlas/project/sample", "revision": "1"},
            "scope": {"sphere": "personal"},
            "payload": {
                "table": {"file": {"uri": "hoard://atlas/file/sample-stock", "revision": "1"},
                          "sha256": family_delivery.checksum(raw[0]), "size_bytes": len(raw[0]), "mime": "text/csv"},
                "columns": [{"name": "code", "type": "text"}, {"name": "amount", "type": "integer", "unit": "kg"}],
                "row_key": "code",
            }}
    endpoint = "/api/family/dataset-from-revision"
    first = client.post(endpoint, json=data).json()
    assert first["status"] == "done"
    assert client.post(endpoint, json=data).json() == first
    assert client.get("/api/family/deliveries/stock-1").json() == first and calls == ["1"]
    raw[0] = b"code,amount\n001,10\n002,30\n"
    data["request_id"] = "stock-2"
    data["payload"]["table"]["file"]["revision"] = "2"
    data["payload"]["table"].update(sha256=family_delivery.checksum(raw[0]), size_bytes=len(raw[0]))
    second = client.post(endpoint, json=data).json()
    assert second["result"]["uri"] == first["result"]["uri"]
    assert second["details"]["version"] == 1 and second["result"]["revision"] != first["result"]["revision"]
    name = second["details"]["dataset"]
    assert client.get(f"/api/datasets/{name}/preview").json()["rows"][0] == {"code": "001", "amount": 10}
    address = client.get("/api/open", params={"uri": first["result"]["uri"], "locator": first["result"]["locator"]}).json()
    assert address["path"] == f"#/datasets/{name}?revision={first['result']['revision']}"
    assert client.get(f"/api/datasets/{name}/revision/{first['result']['revision']}").json()["rows"][0]["amount"] == 5
    ds = client.services.meta.get_dataset(name)
    params = json.loads(client.services.meta.get_version(ds["id"], 1)["params_json"])
    assert params["columns"][1]["unit"] == "kg" and params["table"]["file"]["revision"] == "2"
