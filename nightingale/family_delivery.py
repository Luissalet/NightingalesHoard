"""Revision references and receipts for table and figure handoffs."""
from __future__ import annotations

import csv
import hashlib
import io
import json
from contextlib import nullcontext
from pathlib import Path
from threading import RLock
from typing import Literal
from urllib.parse import urljoin
from urllib.request import urlopen
from uuid import uuid4

import pandas as pd
from pydantic import BaseModel

from .hoard_link import fam_open, family
from .open_uri import dataset_uri
from .workbench.engine import DataError, q, slugify_name

_TYPES = {"text": "VARCHAR", "integer": "BIGINT", "number": "DOUBLE", "boolean": "BOOLEAN",
          "date": "DATE", "timestamp": "TIMESTAMPTZ"}
_REVISION = "dataset_from_revision"
_lock = RLock()


class Ref(BaseModel):
    uri: str
    revision: str
    locator: str | None = None


class Asset(BaseModel):
    file: Ref
    mime: str
    sha256: str
    size_bytes: int


class Column(BaseModel):
    name: str
    type: Literal["text", "integer", "number", "boolean", "date", "timestamp"]
    unit: str | None = None


class RevisionPayload(BaseModel):
    table: Asset
    columns: list[Column]
    row_key: str


class RevisionRequest(BaseModel):
    v: Literal[1] = 1
    request_id: str
    flow_id: str
    origin: Ref
    scope: dict
    project: Ref
    payload: RevisionPayload


class DeliveryProblem(ValueError):
    def __init__(self, code, retryable=False, detail=None):
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.detail = detail


def failure(request_id, error):
    failed = {"status": "failed", "request_id": request_id, "code": error.code, "retryable": error.retryable}
    return {**failed, "detail": error.detail} if error.detail else failed


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def digest(value):
    return checksum(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8"))


def reply(app, tool, arguments):
    response = family.call(app, tool, arguments, timeout=60)
    if not response.get("ok"):
        kind = response.get("kind") or response.get("status")
        raise DeliveryProblem("destination_unavailable" if not isinstance(kind, str) else kind, True,
                              f"{app}: {response['error']}"[:300] if response.get("error") else None)
    return response.get("result") or {}


def download(asset):
    ref = asset.file
    address = fam_open.parse(ref.uri)
    if not address or (address["app"], address["kind"]) != ("atlas", "file"):
        raise DeliveryProblem("revision_unavailable")
    descriptor = reply("atlas", "atlas_file_download", {"file_id": address["id"], "revision": ref.revision})
    atlas = fam_open.apps().get("atlas", {}).get("url")
    if descriptor.get("state") != "available" or not descriptor.get("download_url") or not atlas:
        raise DeliveryProblem("revision_unavailable", True)
    try:
        with urlopen(urljoin(atlas.rstrip("/") + "/", descriptor["download_url"]), timeout=60) as response:
            data = response.read()
    except OSError as error:
        raise DeliveryProblem("revision_unavailable", True) from error
    if len(data) != asset.size_bytes or checksum(data) != asset.sha256.lower():
        raise DeliveryProblem("revision_unavailable", True)
    return data, descriptor.get("filename") or "table.csv"


def receipt(services, operation, origin, request_id, signature):
    row = services.meta.db.one(
        "SELECT signature, receipt_json FROM family_deliveries WHERE operation=? AND origin=? AND request_id=?",
        (operation, origin, request_id),
    )
    if row is not None:
        if row["signature"] != signature:
            raise DeliveryProblem("request_mismatch")
        return json.loads(row["receipt_json"])
    return None


def save_receipt(services, operation, origin, request_id, signature, result):
    services.meta.db.execute(
        "INSERT INTO family_deliveries (operation, origin, request_id, signature, receipt_json) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(operation, origin, request_id) DO UPDATE SET receipt_json=excluded.receipt_json",
        (operation, origin, request_id, signature, json.dumps(result, ensure_ascii=False)),
    )


def get_receipt(services, request_id):
    row = services.meta.db.one("SELECT receipt_json FROM family_deliveries WHERE request_id=? ORDER BY rowid DESC LIMIT 1", (request_id,))
    return json.loads(row["receipt_json"]) if row else {"status": "missing", "request_id": request_id}


def related_receipts(services, operation, origin=None):
    if origin is None:
        rows = services.meta.db.query("SELECT receipt_json FROM family_deliveries WHERE operation=? ORDER BY rowid DESC", (operation,))
    else:
        rows = services.meta.db.query(
            "SELECT receipt_json FROM family_deliveries WHERE operation=? AND origin=? ORDER BY rowid DESC", (operation, origin))
    return [json.loads(row["receipt_json"]) for row in rows]


def _snapshot(services, payload, data, filename, table):
    names = [column.name for column in payload.columns]
    delimiter = "\t" if payload.table.mime == "text/tab-separated-values" or filename.lower().endswith(".tsv") else ","
    records = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), delimiter=delimiter)
    if payload.row_key not in names or not set(names).issubset(records.fieldnames or ()):
        raise DeliveryProblem("table_schema")
    frame = pd.DataFrame.from_records(records, columns=names).astype("string")
    raw = table + "_raw"
    services.engine.materialize_from_dataframe(raw, frame)
    try:
        projection = ", ".join(
            q(column.name) if column.type == "text" else f"CAST(NULLIF({q(column.name)}, '') AS {_TYPES[column.type]}) AS {q(column.name)}"
            for column in payload.columns
        )
        count, schema = services.engine.materialize(table, f"SELECT {projection} FROM {q(raw)}")
        key = q(payload.row_key)
        unique = services.engine.query(f"SELECT COUNT(DISTINCT NULLIF(CAST({key} AS VARCHAR), '')) AS n FROM {q(table)}", limit=1)
        if unique["rows"][0]["n"] != count:
            raise DeliveryProblem("row_key")
        return count, schema
    finally:
        services.engine.drop_table(raw)


def receive_revision(services, request):
    envelope = request.model_dump(exclude_none=True)
    signature = digest(envelope)
    origin = request.origin.uri
    key = request.request_id
    source = request.payload.table.file.uri
    incoming = "received_" + uuid4().hex
    target_table = None
    committed = False
    try:
        with _lock:
            previous = receipt(services, _REVISION, origin, key, signature)
            if previous is not None:
                return previous
            data, filename = download(request.payload.table)
            count, columns = _snapshot(services, request.payload, data, filename, incoming)
            dataset = services.meta.db.one(
                "SELECT d.* FROM datasets d JOIN sources s ON d.source_id=s.id WHERE s.kind=? AND s.path=?",
                ("family-revision", source),
            )
            lock = services._dataset_lock(dataset["id"]) if dataset is not None else nullcontext()
            with lock:
                with services.meta.db.tx():
                    if dataset is None:
                        name = slugify_name(Path(filename).stem)[:40] + "_" + digest(source)[:8]
                        source_id = services.meta.add_source(name, "family-revision", source, {})
                        dataset_id = services.meta.add_dataset(name, source_id)
                        version, parent = 0, None
                    else:
                        dataset_id, name = dataset["id"], dataset["name"]
                        current = services.meta.get_dataset_by_id(dataset_id)
                        parent = current["current_version"]
                        version = max(row["version"] for row in services.meta.list_versions(dataset_id)) + 1
                    target_table = f"ds_{dataset_id}_v{version}"
                    services.engine.rename_table(incoming, target_table)
                    params = {**envelope["payload"], "origin": envelope["origin"], "project": envelope["project"]}
                    services.meta.add_version(dataset_id, version, parent, "ingest", params, "", target_table, count, columns)
                    services.meta.set_current_version(dataset_id, version)
                    saved = services.meta.get_version(dataset_id, version)
                    result = {"status": "done", "request_id": key,
                              "result": {"uri": dataset_uri(dataset_id), "revision": str(saved["id"]),
                                         "locator": f"revision:{saved['id']}"},
                              "outputs": [], "details": {"dataset": name, "version": version, "row_count": count,
                                                          "source": request.payload.table.file.model_dump(exclude_none=True)}}
                    save_receipt(services, _REVISION, origin, key, signature, result)
                committed = True
                services.engine.set_view(name, target_table)
            return result
    except DeliveryProblem as error:
        return failure(key, error)
    except (DataError, UnicodeError, csv.Error):
        return failure(key, DeliveryProblem("table_format"))
    finally:
        if not committed:
            services.engine.drop_table(target_table or incoming)
