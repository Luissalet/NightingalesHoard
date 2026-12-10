from nightingale import family_delivery


def test_revision_changes_use_identity_instead_of_row_order(client, monkeypatch):
    files = [b"sku,stock\n01,3\n02,4\n03,5\n", b"sku,stock\n03,5\n01,8\n04,0\n"]
    monkeypatch.setattr(family_delivery, "download", lambda asset: (files[int(asset.file.revision)], "stock.csv"))
    results = []
    for index in range(2):
        ref = {"uri": "hoard://atlas/file/stock", "revision": str(index)}
        results.append(client.post("/api/family/dataset-from-revision", json={
            "v": 1, "request_id": str(index), "flow_id": "stock", "origin": ref,
            "project": {"uri": "hoard://atlas/project/example", "revision": "1"}, "scope": {"sphere": "personal"},
            "payload": {"table": {"file": ref, "mime": "text/csv", "sha256": family_delivery.checksum(files[index]),
                                  "size_bytes": len(files[index])},
                        "row_key": "sku", "columns": [{"name": "sku", "type": "text"}, {"name": "stock", "type": "integer"}]},
        }).json())
    latest = results[-1]
    result = client.get(f"/api/datasets/{latest['details']['dataset']}/revision/{latest['result']['revision']}/changes").json()
    assert result["counts"] == {"added": 1, "removed": 1, "changed": 1}
    assert [row["key"] for row in result["rows"]] == ["01", "02", "04"]
    assert result["rows"][0]["cells"] == [{"column": "stock", "before": "3", "after": "8"}]
    assert result["before"]["id"] == int(results[0]["result"]["revision"])
