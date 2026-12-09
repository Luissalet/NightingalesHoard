"""Open by URI: from a central-memory URI back to the item of the data module it names (read only).

The memory's importer (``data-files-photos``) writes, for this app:

* ``hoard://nightingale/dataset/<datasets.id>`` (the numeric id, not the name; the page is addressed by name)
* ``hoard://nightingale/chart/<charts.id>``
* ``hoard://nightingale/dashboard/<slug>`` (a dashboard as code, ``dashboards/<slug>.yaml``)
* ``hoard://nightingale/term/<sha256 of [model, role, name]>`` (a term of ``semantic.yaml``: a model, a dimension, a
  metric or the time dimension; the digest is ``json.dumps(..., ensure_ascii=False, sort_keys=True)`` with the default
  separators, so it is recomputed over the current semantic layer)

:func:`resolve` answers ``path``, the hash route of the interface that shows the item. Nothing is written."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Iterator
from urllib.parse import quote, unquote

APP = "nightingale"
KINDS = ("dataset", "chart", "dashboard", "term")
_URI = re.compile(r"^hoard://([a-z0-9][a-z0-9_-]{0,63})/([a-z][a-z0-9-]{0,40})/([^/#\s]+)(?:#(.*))?$")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")


class OpenError(Exception):
    """``status`` 400 (``bad_uri``) or 404 (``not_found``)."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code = status, code

    def to_dict(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def term_digest(model: str, role: str, name: str) -> str:
    """The importer's name for a semantic term."""
    data = json.dumps([model, role, name], ensure_ascii=False, sort_keys=True, allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def terms(doc: Any) -> Iterator[tuple[str, str, str]]:
    """``(model, role, name)`` of every term of a semantic layer, as the importer walks it."""
    models = doc.get("models") if isinstance(doc, dict) else None
    for model, config in sorted((models or {}).items()):
        if not isinstance(config, dict):
            continue
        yield model, "model", model
        for group, role in (("dimensions", "dimension"), ("metrics", "metric")):
            members = config.get(group) or {}
            if isinstance(members, dict):
                for name in sorted(members):
                    yield model, role, name
        time_dimension = config.get("time_dimension")
        if isinstance(time_dimension, str) and time_dimension:
            yield model, "time_dimension", time_dimension


def _enc(value: Any) -> str:
    return quote(str(value), safe="")


def resolve(services: Any, uri: Any, locator: Any = None) -> dict[str, Any]:
    text = str(uri or "").strip()
    m = _URI.match(text) if len(text) <= 2048 else None
    if not m:
        raise OpenError(400, "bad_uri", "uri must look like hoard://<app>/<type>/<id>")
    if m.group(1) != APP:
        raise OpenError(400, "bad_uri", f"this app opens hoard://{APP}/... URIs only")
    kind, ident = m.group(2), unquote(m.group(3))
    if kind not in KINDS:
        raise OpenError(404, "not_found", f"{APP} has no items of type {kind!r} to open")
    loc = locator.strip() if isinstance(locator, str) and locator.strip() else unquote(m.group(4) or "")
    out: dict[str, Any] = {"ok": True, "uri": text, "app": APP, "kind": kind, "locator": loc[:512]}
    meta = services.meta
    if kind == "dataset":
        row = meta.get_dataset_by_id(int(ident)) if ident.isdigit() and len(ident) < 19 else None
        row = row or meta.get_dataset(ident)                      # a name, from a writer that named it that way
        if row is None:
            raise OpenError(404, "not_found", "no dataset with this id (deleted or never ingested here)")
        return {**out, "id": row["id"], "title": row["name"], "path": f"#/datasets/{_enc(row['name'])}"}
    if kind == "chart":
        row = meta.get_chart(int(ident)) if ident.isdigit() and len(ident) < 19 else None
        if row is None:
            raise OpenError(404, "not_found", "no chart with this id (deleted or never made here)")
        return {**out, "id": row["id"], "title": row["name"], "path": f"#/charts/{row['id']}"}
    if kind == "dashboard":
        from .dac import store
        try:
            got = store.get(services.config, ident)
        except (LookupError, ValueError) as error:
            raise OpenError(404, "not_found", "no dashboard as code with this slug") from error
        doc = got.get("doc") if isinstance(got.get("doc"), dict) else {}
        return {**out, "id": ident, "title": doc.get("name") or ident, "path": f"#/dashboards-code/{_enc(ident)}"}
    if not _DIGEST.match(ident):
        raise OpenError(404, "not_found", "semantic terms are named by a 64-character digest")
    from .dac import semantic
    for model, role, name in terms(semantic.load(services.config)):
        if term_digest(model, role, name) == ident:
            return {**out, "id": ident, "title": f"{model} · {name}" if role != "model" else model,
                    "term": {"model": model, "role": role, "name": name},
                    "path": f"#/dashboards-code?view=semantic&model={_enc(model)}&role={_enc(role)}&name={_enc(name)}"}
    raise OpenError(404, "not_found", "no term of the semantic layer has this name (renamed or removed)")


__all__ = ["OpenError", "resolve", "term_digest", "terms"]
