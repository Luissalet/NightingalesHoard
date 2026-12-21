"""Tables that live in another app: opened here with their rows, worked on, and sent back to their place as a proposal.

Every app that keeps proposals can read its things as tables (``proposal_document`` of ``hoard_link.fam_proposals``): lists
whose rows have an ``id``. :func:`open_table` brings one in as a dataset that remembers where it came from; the recipe,
the cells typed by hand and the charts work on it like on any other. :func:`changes` compares it with what came, and
:func:`send_back` proposes exactly those cells in the app they belong to, where the person keeps or discards each one."""

from __future__ import annotations

import json
import secrets
from pathlib import Path
from typing import Any, Mapping, Optional
from urllib.parse import quote

from . import hoard_source, recipes
from .workbench.engine import DataError, IngestResult, is_numeric_type, json_safe, q, slugify_name
from .workbench.steps import lit

KEY = "id"
PAGE = 1000
MAX_ROWS = 50_000
MAX_CHANGES = 2000
_TYPES = {"number": "DOUBLE", "boolean": "BOOLEAN", "date": "DATE"}


def _ask(app: str, tool: str, args: dict[str, Any], timeout: float = 60.0) -> dict[str, Any]:
    answer = hoard_source._as_json(hoard_source._answer(app, tool, args, timeout, hoard_source._hub_call))
    if not isinstance(answer, dict):
        raise DataError(f"{app} did not answer {tool} as expected")
    return answer


def app_of(uri: str) -> str:
    text = str(uri or "").strip()
    app = text.removeprefix("hoard://").split("/", 1)[0]
    if not text.startswith("hoard://") or not app:
        raise DataError(f"not a family address: {uri!r}")
    return app


def _choose(found: list[dict[str, Any]], path: str) -> dict[str, Any]:
    if path:
        for table in found:
            if table["path"] == path:
                return table
        raise DataError(f"there is no table {path!r}; there are: {', '.join(t['path'] for t in found) or 'none'}")
    if not found:
        raise DataError("there is no table in it")
    depth = min(t["path"].count("/") for t in found)
    return max((t for t in found if t["path"].count("/") == depth), key=lambda t: t["rows"])


def _column_types(columns: list[dict[str, str]], rows: list[dict[str, Any]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for column in columns:
        name, kind = column["name"], column["type"]
        sql = _TYPES.get(kind, "VARCHAR")
        values = [r.get(name) for r in rows if r.get(name) not in (None, "")]
        if kind == "number" and all(isinstance(v, int) for v in values):
            sql = "BIGINT"
        if kind == "date" and any(len(str(v)) > 10 for v in values):
            sql = "VARCHAR"                                       # with an hour and a zone: kept letter by letter
        if kind == "date" and any(r.get(name) == "" for r in rows):
            sql = "VARCHAR"
        out[name] = sql
    return out


def _fetch(uri: str, path: str) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """The outline of the thing, the table chosen and all its rows."""
    app = app_of(uri)
    outline = _ask(app, "proposal_document", {"uri": uri})
    table = _choose(outline.get("tables") or [], path)
    rows: list[dict[str, Any]] = []
    offset: Optional[int] = 0
    while offset is not None and len(rows) < MAX_ROWS:
        page = _ask(app, "proposal_document", {"uri": uri, "path": table["path"], "offset": offset, "limit": PAGE})
        rows += page.get("rows") or []
        table = {**table, "columns": page.get("columns") or table["columns"]}
        offset = page.get("next")
    if offset is not None:
        raise DataError(f"the table has more than {MAX_ROWS} rows")
    return outline, table, rows


def _load(services, table: Mapping[str, Any], rows: list[dict[str, Any]]) -> IngestResult:
    types = _column_types(table["columns"], rows)
    temp = services.engine.cache_dir / f"__table_{secrets.token_hex(6)}.ndjson"

    def cell(value: Any) -> Any:
        return json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value

    temp.write_text("\n".join(json.dumps({n: cell(r.get(n)) if types[n] != "VARCHAR" or r.get(n) is None else recipes.json_text(r[n])
                                          for n in types}, ensure_ascii=False) for r in rows), encoding="utf-8")
    name = f"__probe_{secrets.token_hex(6)}"
    shape = "{" + ", ".join(f"{lit(c)}: {lit(t)}" for c, t in types.items()) + "}"
    select = f"SELECT * FROM read_json({lit(temp.as_posix())}, format='newline_delimited', columns={shape})"
    try:
        count, columns = services.engine.materialize(name, select)
    finally:
        temp.unlink(missing_ok=True)
    return IngestResult(select_sql="SELECT * FROM source", columns=columns, row_count=count, extra={}, table_name=name)


def read_again(services, options: dict[str, Any]) -> tuple[IngestResult, dict[str, Any]]:
    """The rows as their app has them now (a refresh)."""
    outline, table, rows = _fetch(options["uri"], options["path"])
    return _load(services, table, rows), {**options, "revision": outline.get("revision"), "nested": _nested(table)}


def _nested(table: Mapping[str, Any]) -> list[str]:
    return [c["name"] for c in table["columns"] if c["type"] == "json"]


def link_of(services, dataset_row) -> Optional[dict[str, Any]]:
    """Where a dataset came from, when it is a table of another app."""
    source = services.meta.get_source(dataset_row["source_id"]) if dataset_row["source_id"] else None
    if source is None or source["kind"] != "table":
        return None
    return {**json.loads(source["options_json"] or "{}"), "source_id": source["id"], "read_at": source["last_refreshed_at"] or source["created_at"]}


def _existing(services, uri: str, path: str):
    for source in services.meta.list_sources():
        if source["kind"] == "table" and source["path"] == uri:
            options = json.loads(source["options_json"] or "{}")
            row = services.meta.db.one("SELECT * FROM datasets WHERE source_id=?", (source["id"],))
            if row is not None and (not path or options.get("path") == path):
                return row
    return None


def open_table(services, uri: str = "", path: str = "", name: str = "", file: str = "", title: str = "", source: str = "ui") -> dict[str, Any]:
    """Open the table of a thing of any app. ``file`` is the thing already exported: what is used when the thing has no
    address, or when its app cannot read it row by row (then it is a copy that does not go back by itself)."""
    if not uri:
        if not file:
            raise DataError("say what to open: uri (a hoard:// address) or a file")
        return _open_file(services, file, name or title, None, "", source)
    app = app_of(uri)
    if app == "nightingale":
        from .open_uri import resolve
        found = resolve(services, uri)
        if found["kind"] != "dataset":
            raise DataError("that is not a table")
        return {**services.dataset_summary(services._dataset_row(found["title"])), "already": True}
    known = _existing(services, uri, path)
    if known is not None:
        if not changes(services, known["name"])["total"]:
            out = services.refresh(known["name"], source=source)
        else:
            out = services.dataset_summary(services._dataset_row(known["name"]))
        return {**out, "already": True, "link": link_of(services, services._dataset_row(known["name"]))}
    try:
        outline, table, rows = _fetch(uri, path)
    except DataError as error:
        if file:
            return _open_file(services, file, name or title, uri, str(error), source)
        raise

    def do() -> dict[str, Any]:
        label = name or outline.get("title") or title or uri.rsplit("/", 1)[-1]
        inner = table["path"].rsplit("/", 1)[-1]
        if len([t for t in outline["tables"] if t["path"].count("/") == table["path"].count("/")]) > 1:
            label = f"{label} {inner}"
        options = {"uri": outline.get("uri") or uri, "path": table["path"], "app": app, "title": outline.get("title") or title or label,
                   "revision": outline.get("revision"), "nested": _nested(table)}
        result = _load(services, table, rows)
        try:
            source_id = services.meta.add_source(label, "table", options["uri"], options)
            out = services._finish_ingest(_free(services, slugify_name(label)), source_id, result.select_sql, result.row_count, result.columns,
                                          "ingest", options, {}, probe_table=result.table_name)
        except Exception:
            services.engine.drop_table(result.table_name)
            raise
        return {**out, "link": link_of(services, services._dataset_row(out["name"])),
                "tables": [{"path": t["path"], "rows": t["rows"]} for t in outline["tables"]],
                "_log_summary": f"opened {options['title']!r} ({options['path']}) from {app}: {result.row_count} rows"}

    return services._log("table_open", source, None, {"uri": uri, "path": path}, do)


def _free(services, name: str) -> str:
    base, n = name, 2
    while services.meta.get_dataset(name) is not None:
        name, n = f"{base}_{n}", n + 1
    return name


def _open_file(services, file: str, label: str, uri: Optional[str], why: str, source: str) -> dict[str, Any]:
    path = Path(file)
    if not path.is_file():
        raise DataError("the file is not there")
    out = services.ingest_file(str(path), _free(services, slugify_name(label or path.stem)), None, source=source)
    first = (out.get("datasets") or [out])[0] if isinstance(out.get("datasets"), list) else out
    return {**first, "link": None, "copy_of": uri, **({"why_copy": why} if why else {})}


# ------------------------------------------------------------------------------------------------------------- the way back
def _value(value: Any, like: Any, type_name: str) -> Any:
    out = json_safe(value)
    if isinstance(out, float) and out.is_integer() and (isinstance(like, int) or like is None and "INT" in type_name):
        return int(out)
    return out


def changes(services, name: str, limit: int = MAX_CHANGES) -> dict[str, Any]:
    """What this dataset changes in the table it came from: ``set`` (cells), ``insert`` and ``delete`` (rows), and the
    columns that have no place there."""
    dataset_row = services._dataset_row(name)
    link = link_of(services, dataset_row)
    if link is None:
        raise DataError(f"{name!r} did not come from another app")
    base = services.meta.get_version(dataset_row["id"], 0)
    tip = services._version_row(dataset_row)
    before = {c["name"]: c["type"] for c in json.loads(base["columns_json"])}
    after = {c["name"]: c["type"] for c in json.loads(tip["columns_json"])}
    out: dict[str, Any] = {"dataset": dataset_row["name"], "link": link, "set": [], "insert": [], "delete": [], "total": 0,
                           "new_columns": [c for c in after if c not in before], "missing_columns": [c for c in before if c not in after]}
    if tip["version"] == 0:
        return out
    old, new = q(base["table_name"]), q(tip["table_name"])
    with services.engine.lock() as conn:
        if KEY not in after or conn.execute(f'SELECT COUNT(*) - COUNT(DISTINCT "{KEY}") FROM {new}').fetchone()[0]:
            return {**out, "cannot": "rows"}                       # grouped, joined or without its id: nothing to put where it was
        join = f'FROM {old} a JOIN {new} b ON CAST(a."{KEY}" AS VARCHAR) = CAST(b."{KEY}" AS VARCHAR)'
        cells: list[tuple] = []
        for column in after:
            if column == KEY or column not in before or column in link.get("nested", []):
                continue
            same = before[column] == after[column]
            mine = f"a.{q(column)}" if same else f"TRY_CAST(a.{q(column)} AS {after[column]})"
            for key, was, now in conn.execute(f'SELECT a."{KEY}", a.{q(column)}, b.{q(column)} {join} WHERE {mine} IS DISTINCT FROM b.{q(column)} '
                                              f"OR (a.{q(column)} IS NOT NULL AND b.{q(column)} IS NULL) LIMIT {limit + 1}").fetchall():
                cells.append((key, column, was, now))
        gone = [r[0] for r in conn.execute(f'SELECT "{KEY}" FROM {old} WHERE CAST("{KEY}" AS VARCHAR) NOT IN (SELECT CAST("{KEY}" AS VARCHAR) FROM {new})').fetchall()]
        shared = [c for c in after if c in before]
        fresh = conn.execute(f'SELECT {", ".join(q(c) for c in shared)} FROM {new} WHERE CAST("{KEY}" AS VARCHAR) NOT IN (SELECT CAST("{KEY}" AS VARCHAR) FROM {old})').fetchall()
    why = _reasons(services, dataset_row)
    text = {c for c, t in before.items() if not is_numeric_type(t)}
    out["set"] = [{"row": json_safe(k), "column": c, "before": _value(was, None, before[c]),
                   "after": recipes.json_text(_value(now, was, after[c])) if c in text and now is not None and before[c] == "VARCHAR" else _value(now, was, before[c]),
                   "reason": why.get(c, "")} for k, c, was, now in cells]
    out["delete"] = [{"row": json_safe(k)} for k in gone]
    out["insert"] = [{"row": json_safe(dict(zip(shared, r))[KEY]), "values": {c: _value(v, None, before[c]) for c, v in zip(shared, r) if v is not None and c not in link.get("nested", [])}}
                     for r in fresh]
    out["total"] = len(out["set"]) + len(out["delete"]) + len(out["insert"])
    return out


def _reasons(services, dataset_row) -> dict[str, str]:
    """The step that wrote each column, in words: the reason that goes with its cells."""
    out: dict[str, str] = {}
    for step in recipes.steps_of(services, dataset_row):
        p = step["params"]
        column = p.get("new_column") or p.get("name") or p.get("column")
        if step["op"] == "edit":
            for cell in p.get("cells") or []:
                out.pop(cell["column"], None)
        elif column:
            out[str(column)] = recipes.sentence(step["op"], p)
    return out


def send_back(services, name: str, summary: str = "", source: str = "ui") -> dict[str, Any]:
    """Propose the changes in the app the table came from. A proposal sent before and still waiting gets the new changes."""
    found = changes(services, name)
    link = found["link"]
    if found.get("cannot"):
        raise DataError("the table no longer has one row per id, so its cells have no place to go back to")
    if not found["total"]:
        raise DataError("there is nothing to send back")
    if found["total"] > MAX_CHANGES:
        raise DataError(f"{found['total']} changes are too many to look at one by one (up to {MAX_CHANGES})")
    root = link["path"]
    place = lambda row, column="": f"{root}/{quote(str(row), safe='')}" + (f"/{quote(column, safe='')}" if column else "")  # noqa: E731
    sent = ([{"path": place(c["row"], c["column"]), "after": c["after"], "split": False, **({"reason": c["reason"]} if c["reason"] else {})} for c in found["set"]]
            + [{"path": place(i["row"]), "op": "insert", "after": i["values"]} for i in found["insert"]]
            + [{"path": place(d["row"]), "op": "delete"} for d in found["delete"]])

    def do() -> dict[str, Any]:
        app, dataset_row = link["app"], services._dataset_row(name)
        pid = _waiting(app, link)
        if pid is None:
            pid = _ask(app, "proposal_open", {"uri": link["uri"], "request": summary or f"Cambios hechos en la tabla «{name}» de Nightingale"})["id"]
        for i in range(0, len(sent), 200):
            _ask(app, "proposal_add", {"proposal": pid, "changes": sent[i:i + 200]})
        done = _ask(app, "proposal_ready", {"proposal": pid, "summary": summary or _said(found)})
        proposal = done.get("proposal") if isinstance(done.get("proposal"), dict) else done
        options = {k: v for k, v in link.items() if k not in ("source_id", "read_at")}
        services.meta.set_source_options(link["source_id"], {**options, "sent": pid})
        return {"ok": True, "dataset": dataset_row["name"], "app": app, "uri": link["uri"], "proposal": pid, "changes": len(sent),
                "counts": proposal.get("counts"), "open": f"{link['uri']}#proposal:{pid}", "left_out": found["new_columns"],
                "_log_summary": f"proposed {len(sent)} change(s) in {app}: {link['title']!r}"}

    return services._log("table_return", source, name, {"uri": link["uri"], "changes": len(sent)}, do)


def _waiting(app: str, link: Mapping[str, Any]) -> Optional[str]:
    if not link.get("sent"):
        return None
    try:
        got = _ask(app, "proposal_get", {"proposal": link["sent"]})
    except DataError:
        return None
    return link["sent"] if got.get("status") in ("open", "ready") else None


def _said(found: Mapping[str, Any]) -> str:
    parts = [(len(found["set"]), "celda", "celdas"), (len(found["insert"]), "fila nueva", "filas nuevas"), (len(found["delete"]), "fila fuera", "filas fuera")]
    return ", ".join(f"{n} {one if n == 1 else many}" for n, one, many in parts if n)


def state(services, name: str) -> dict[str, Any]:
    """For the strip over the grid: where the table lives, what is waiting to go back and how what went is doing."""
    dataset_row = services._dataset_row(name)
    link = link_of(services, dataset_row)
    if link is None:
        return {"linked": False}
    found = changes(services, name)
    out = {"linked": True, "app": link["app"], "uri": link["uri"], "path": link["path"], "title": link["title"], "read_at": link["read_at"],
           "changes": found["total"], "cannot": found.get("cannot"), "new_columns": found["new_columns"], "summary": _said(found), "sent": None}
    if link.get("sent"):
        try:
            got = _ask(link["app"], "proposal_get", {"proposal": link["sent"]}, timeout=6)
            out["sent"] = {"proposal": link["sent"], "status": got.get("status"), "counts": got.get("counts")}
        except DataError as error:
            out["sent"] = {"proposal": link["sent"], "status": "unknown", "error": str(error)}
    return out
