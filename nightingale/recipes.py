"""The recipe as something a person edits: cells typed by hand, steps changed, removed or moved, and what any of it would do.

A dataset is a chain of steps over its first version. Until now a step could only be added at the end or undone; here the
whole list can be set (:func:`set_steps`): the part that does not change is kept as it is and the rest is built apart, so a
step that fails leaves everything as it was. :func:`edit_cells` turns typing in the grid into one ``edit`` step, and
:func:`trace` compares, row by row, the table as it is with the table some other steps would give, writing nothing.
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
import secrets
import time
from calendar import timegm
from datetime import datetime
from typing import Any, Mapping, Optional, Sequence

import duckdb

from .sqlgate import gate_sql
from .workbench.engine import DataError, _first_lines, is_numeric_type, json_safe, q
from .workbench.steps import STEP_BUILDERS, StepContext, StepError, build_step_sql, lit

POS = "__pos"
MAX_CELLS = 5000                       # cells one edit step may hold
MERGE_SECONDS = 3600                   # typing within an hour is one step, not one per cell
MAX_PAGE = 1000


class ChangedError(DataError):
    """The recipe is no longer the one the caller was looking at."""

    status = 409


def alone(fn):
    """Read the recipe and write it with nobody writing in between: two windows typing at once keep both edits."""
    @functools.wraps(fn)
    def run(services, name, *args, **kwargs):
        with services._dataset_lock(services._dataset_row(name)["id"]):
            return fn(services, name, *args, **kwargs)
    return run


def token_of(steps: Sequence[Mapping[str, Any]]) -> str:
    """The recipe in one word, the same while nobody changes it."""
    said = json.dumps([[s["id"], s["op"], s["params"]] for s in steps], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(said.encode("utf-8", "replace")).hexdigest()[:16]


def new_step_id() -> str:
    return "s" + secrets.token_hex(5)


def step_id(version: Mapping[str, Any]) -> str:
    """The name of a step, the same after its table is built again."""
    return version["step_id"] or f"v{version['id']}"


def steps_of(services, dataset_row) -> list[dict[str, Any]]:
    """The steps after the first version, in order: ``{id, version, op, params}``."""
    return [{"id": step_id(v), "version": v["version"], "op": v["op"], "params": json.loads(v["params_json"] or "{}")}
            for v in services.meta.list_versions(dataset_row["id"]) if 0 < v["version"] <= dataset_row["current_version"]]


def _same(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    return a["id"] == b["id"] and a["op"] == b["op"] and a["params"] == b["params"]


def set_steps(services, name: str, steps: Sequence[Mapping[str, Any]], source: str = "ui", summary: str = "", expected: str = "") -> dict[str, Any]:
    """Make ``steps`` the recipe of a dataset. All or nothing. The answer carries ``previous``, the list to put back, and
    ``recipe``, its word now: given back as ``expected``, nothing is written over what somebody else did since."""
    from .services import NotFoundError
    dataset_row = services._dataset_row(name)
    wanted = [{"id": str(s.get("id") or new_step_id()), "op": str(s.get("op") or ""), "params": dict(s.get("params") or {})} for s in steps]
    if len({s["id"] for s in wanted}) != len(wanted):
        raise DataError("two steps of the recipe have the same id")

    def do() -> dict[str, Any]:
        with services._dataset_lock(dataset_row["id"]):
            fresh = services.meta.get_dataset_by_id(dataset_row["id"])
            if fresh is None:
                raise NotFoundError(f"dataset {dataset_row['name']!r} no longer exists")
            current = steps_of(services, fresh)
            if expected and expected != token_of(current):
                raise ChangedError(f"{fresh['name']!r} has changed since then; nothing was written over it")
            kept = 0
            while kept < min(len(current), len(wanted)) and _same(current[kept], wanted[kept]):
                kept += 1
            base = services.meta.get_version(fresh["id"], current[kept - 1]["version"] if kept else 0)
            built: list[tuple[dict, str, str, int, list]] = []
            table, number = base["table_name"], base["version"]
            token = secrets.token_hex(5)
            try:
                for i, step in enumerate(wanted[kept:]):
                    if step["op"] not in STEP_BUILDERS:
                        raise DataError(f"step {kept + i + 1} ({step['op']}) was not made by the recipe and cannot be built again")
                    temp = f"__new_{token}_{i}"
                    try:
                        sql, rows, columns = services.engine.apply_step(table, temp, step["op"], step["params"], services._resolve_table_by_name)
                    except (DataError, StepError) as error:
                        raise DataError(f"step {kept + i + 1} ({step['op']}): {error}") from error
                    built.append((step, temp, sql, rows, columns))
                    table = temp
            except Exception:
                for _step, temp, *_rest in built:
                    services.engine.drop_table(temp)
                raise
            services.retire(services.meta.delete_versions_after(fresh["id"], number))
            names: dict[str, str] = {}
            parent = number
            for step, temp, sql, rows, columns in built:
                version = parent + 1
                final = f"ds_{fresh['id']}_v{version}"
                services.engine.rename_table(temp, final)
                for old, new in names.items():
                    sql = sql.replace(old, new)
                names[temp] = final
                services.meta.add_version(fresh["id"], version, parent, step["op"], step["params"], sql, final, rows, columns, step_id=step["id"])
                parent = version
            services.meta.set_current_version(fresh["id"], parent)
            row = services.meta.get_dataset_by_id(fresh["id"])
        services._refresh_view(row)
        out = services.dataset_summary(row)
        out["previous"] = [{k: s[k] for k in ("id", "op", "params")} for s in current]
        out["recipe"] = token_of(steps_of(services, row))
        out["steps"] = len(wanted)
        out["_log_summary"] = summary or f"recipe of {row['name']!r}: {len(wanted)} step(s), {len(built)} built again"
        return out

    return services._log("recipe", source, dataset_row["name"], {"steps": [{"op": s["op"], "params": s["params"]} for s in wanted]}, do)


@alone
def change_step(services, name: str, step: str, action: str, *, op: Optional[str] = None, params: Optional[dict] = None,
                after: Optional[str] = None, source: str = "ui") -> dict[str, Any]:
    """``edit``, ``remove`` or ``move`` one step (``after``: the step it goes behind, None for the first), or ``insert`` one."""
    steps = steps_of(services, services._dataset_row(name))
    at = next((i for i, s in enumerate(steps) if step in (s["id"], str(s["version"]))), None)
    if action == "insert":
        new = {"id": step or new_step_id(), "op": op or "", "params": params or {}}
        place = len(steps) if after == "end" else _place(steps, after)
        return {**set_steps(services, name, [*steps[:place], new, *steps[place:]], source), "step": new["id"]}
    if at is None:
        raise DataError(f"the recipe has no step {step!r}")
    if action == "edit":
        steps[at] = {**steps[at], "op": op or steps[at]["op"], "params": params if params is not None else steps[at]["params"]}
    elif action == "remove":
        steps.pop(at)
    elif action == "move":
        moved = steps.pop(at)
        steps.insert(_place(steps, after), moved)
    else:
        raise DataError(f"unknown action {action!r}; choose edit, remove, move or insert")
    return set_steps(services, name, steps, source)


def _place(steps: Sequence[Mapping[str, Any]], after: Optional[str]) -> int:
    if after in (None, ""):
        return 0
    at = next((i for i, s in enumerate(steps) if after in (s["id"], str(s["version"]))), None)
    if at is None:
        raise DataError(f"the recipe has no step {after!r}")
    return at + 1


# ------------------------------------------------------------------------------------------------------------- cells
def row_key(services, version_row) -> Optional[str]:
    """The column that names each row (``id``, when it is there, filled and not repeated), or None: rows go by position."""
    columns = {c["name"] for c in json.loads(version_row["columns_json"] or "[]")}
    if "id" not in columns:
        return None
    with services.engine.lock() as conn:
        total, filled = conn.execute(f'SELECT COUNT(*), COUNT(DISTINCT "id") FROM {q(version_row["table_name"])}').fetchone()
    return "id" if total == filled else None


def _match(key: Optional[str], row: Any) -> str:
    return f"CAST({q(key)} AS VARCHAR) = {lit(str(row))}" if key else f"{q(POS)} = {_position(row)}"


def _position(row: Any) -> int:
    try:
        return int(row)
    except (TypeError, ValueError) as error:
        raise DataError(f"{row!r} is not a row number") from error


@alone
def edit_cells(services, name: str, cells: Sequence[Mapping[str, Any]] = (), insert: Sequence[Mapping[str, Any]] = (),
               delete: Sequence[Any] = (), source: str = "ui") -> dict[str, Any]:
    """Write values straight into the current version. ``cells``: ``{row, column, value}``; a row goes by its ``id`` when the
    table has one, else by its position. Edits made in a row join the same step."""
    dataset_row = services._dataset_row(name)
    version = services._version_row(dataset_row)
    columns = {c["name"]: c["type"] for c in json.loads(version["columns_json"] or "[]")}
    key = row_key(services, version)
    if len(cells) + len(insert) + len(delete) > MAX_CELLS:
        raise DataError(f"that is more than {MAX_CELLS} changes at once; use a transform step")
    now: list[dict[str, Any]] = []
    with services.engine.lock() as conn:
        for cell in cells:
            column = str(cell.get("column") or "")
            if column not in columns:
                raise DataError(f"unknown column {column!r}; available: {list(columns)}")
            if column == key:
                raise DataError(f"{column!r} names the rows and is not edited")
            value = typed(cell.get("value"), columns[column], column)
            found = conn.execute(
                f"SELECT CAST({q(column)} AS VARCHAR), {q(column)} IS NOT DISTINCT FROM {'NULL' if value is None else lit(value)}, "
                f"{q(column)} FROM (SELECT *, row_number() OVER () AS {q(POS)} FROM {q(version['table_name'])}) "
                f"WHERE {_match(key, cell.get('row'))} LIMIT 1").fetchone()
            if found is None:
                raise DataError(f"there is no row {cell.get('row')!r}")
            if not found[1]:
                now.append({"row": cell["row"], "column": column, "value": value, "was": found[0]})
    if not now and not insert and not delete:
        return {**services.dataset_summary(dataset_row), "unchanged": True, "cells": 0}
    params: dict[str, Any] = {**({"key": key} if key else {}), "cells": now}
    if insert:
        params["insert"] = [{**i, "values": {c: typed(v, columns[c], c) if c in columns else v for c, v in (i.get("values") or {}).items()}} for i in insert]
    if delete:
        params["delete"] = list(delete)
    steps = steps_of(services, dataset_row)
    tip = steps[-1] if steps else None
    joined = tip and tip["op"] == "edit" and tip["params"].get("key") == key and not insert and not delete \
        and not tip["params"].get("insert") and not tip["params"].get("delete") and _age(version) < MERGE_SECONDS \
        and len(tip["params"].get("cells") or []) + len(now) <= MAX_CELLS
    previous = [{k: s[k] for k in ("id", "op", "params")} for s in steps]
    if not joined:
        out = set_steps(services, name, [*steps, {"id": new_step_id(), "op": "edit", "params": params}], source, f"edited {len(now)} cell(s) of {name!r}")
        return {**out, "cells": len(now), "key": key}
    merged = {(str(c["row"]), c["column"]): dict(c) for c in tip["params"].get("cells") or []}
    for cell in now:
        place = (str(cell["row"]), cell["column"])
        if place in merged:
            cell = {**cell, "was": merged[place].get("was")}
        merged[place] = cell
        if _back(cell["value"], cell["was"], columns[cell["column"]]):
            merged.pop(place)                                       # back to what it was: nothing to keep
    steps = steps[:-1] + ([{**tip, "params": {**tip["params"], "cells": list(merged.values())}}] if merged else [])
    out = set_steps(services, name, steps, source, f"edited {len(now)} cell(s) of {name!r}")
    return {**out, "previous": previous, "cells": len(now), "key": key}


_YES, _NO = {"true", "yes", "y", "sí", "si", "s", "1", "verdadero"}, {"false", "no", "n", "0", "falso"}


def typed(value: Any, type_name: str, column: str = "") -> Any:
    """``value`` as its column holds it: numbers with a comma or a point, dates as day/month/year or ISO. An empty text in a
    column that is not text is no value."""
    if value is None or type_name == "VARCHAR":
        return None if value is None else json_text(value)
    text = str(value).strip()
    if text == "":
        return None
    wrong = DataError(f"«{text}» does not fit {column} ({type_name})")
    if is_numeric_type(type_name):
        if isinstance(value, (bool, int, float)):
            return int(value) if isinstance(value, bool) else value
        clean = re.sub(r"[\s€$%]", "", text)
        if re.fullmatch(r"[+-]?(\d{1,3}(\.\d{3})+|\d+),\d+", clean):
            clean = clean.replace(".", "").replace(",", ".")
        elif re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?", clean):
            clean = clean.replace(",", "")
        try:
            return int(clean) if re.fullmatch(r"[+-]?\d+", clean) else float(clean)
        except ValueError:
            raise wrong from None
    if type_name == "BOOLEAN":
        if text.lower() in _YES | _NO:
            return text.lower() in _YES
        raise wrong
    if type_name.startswith(("DATE", "TIMESTAMP")):
        day = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})(.*)", text)
        if day:
            text = f"{day[3]}-{int(day[2]):02d}-{int(day[1]):02d}{day[4]}"
        try:
            datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            raise wrong from None
    return text


def json_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list, bool)) else str(value)


def _back(value: Any, was: Optional[str], type_name: str) -> bool:
    if value is None or was is None:
        return value is was
    try:
        return typed(was, type_name) == value
    except DataError:
        return False


def _age(version: Mapping[str, Any]) -> float:
    try:
        return time.time() - timegm(time.strptime(version["created_at"], "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        return float("inf")


# ------------------------------------------------------------------------------------------------------------- reading
def rows(services, name: str, *, version: Optional[int] = None, offset: int = 0, limit: int = 200, sort: str = "", desc: bool = False,
         search: str = "", where: str = "") -> dict[str, Any]:
    """A page of a version for the grid: every row with its position, sorted and filtered without making a step."""
    dataset_row = services._dataset_row(name)
    v = services._version_row(dataset_row, version)
    columns = json.loads(v["columns_json"] or "[]")
    names = [c["name"] for c in columns]
    if sort and sort not in names:
        raise DataError(f"unknown column {sort!r}; available: {names}")
    tests = []
    if where.strip():
        gate_sql(f"SELECT * FROM t WHERE ({where})")
        tests.append(f"({where})")
    if search.strip():
        like = lit("%" + search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        tests.append("(" + " OR ".join(f"CAST({q(c)} AS VARCHAR) ILIKE {like} ESCAPE '\\'" for c in names) + ")")
    base = f"FROM (SELECT row_number() OVER () AS {q(POS)}, * FROM {q(v['table_name'])})" + (f" WHERE {' AND '.join(tests)}" if tests else "")
    order = f"ORDER BY {q(sort)} {'DESC' if desc else 'ASC'} NULLS LAST, {q(POS)}" if sort else f"ORDER BY {q(POS)}"
    limit, offset = max(1, min(int(limit), MAX_PAGE)), max(0, int(offset))
    with services.engine.lock() as conn:
        try:
            total = conn.execute(f"SELECT COUNT(*) {base}").fetchone()[0] if tests else v["row_count"]
            got = conn.execute(f"SELECT * {base} {order} LIMIT {limit} OFFSET {offset}").fetchall()
        except duckdb.Error as error:
            raise DataError(_first_lines(str(error))) from error
    return {"dataset": dataset_row["name"], "version": v["version"], "columns": columns, "offset": offset, "total": int(total),
            "row_count": v["row_count"], "key": row_key(services, v), "rows": [[json_safe(x, cap=500) for x in r] for r in got]}


# ------------------------------------------------------------------------------------------------------------- trace
def _carry(op: str, params: dict, columns: list[str]) -> dict:
    """The same step, told to let the row number through."""
    if op == "select":
        return {**params, "columns": [*(params.get("columns") or []), POS]}
    if op == "drop_duplicates" and not params.get("subset"):
        return {**params, "subset": [c for c in columns if c != POS]}
    return params


def trace(services, name: str, steps: Sequence[Mapping[str, Any]], *, offset: int = 0, limit: int = 200, changed_only: bool = False) -> dict[str, Any]:
    """What the dataset would be with ``steps`` as its recipe, against what it is. Writes nothing.

    ``mapped`` true: both sides share their rows, so ``rows`` pairs them (``[position, before, after]``, either None) and
    ``changed`` counts the cells that differ in each column. False (a group, a pivot…): ``rows`` is the resulting table."""
    dataset_row = services._dataset_row(name)
    current = steps_of(services, dataset_row)
    wanted = [{"id": str(s.get("id") or ""), "op": str(s.get("op") or ""), "params": dict(s.get("params") or {})} for s in steps]
    kept = 0
    while kept < min(len(current), len(wanted)) and _same(current[kept], wanted[kept]):
        kept += 1
    base = services.meta.get_version(dataset_row["id"], current[kept - 1]["version"] if kept else 0)
    token = secrets.token_hex(5)
    made: list[str] = []
    limit, offset = max(1, min(int(limit), MAX_PAGE)), max(0, int(offset))
    with services.engine.lock() as conn:
        def build(chain: Sequence[Mapping[str, Any]], side: str) -> str:
            table = root
            for i, step in enumerate(chain):
                view = f"__tr_{token}_{side}{i}"
                described = conn.execute(f"DESCRIBE {q(table)}").fetchall()
                columns = [r[0] for r in described]
                context = StepContext(prev_table=table, columns=columns, resolve_dataset_table=services._resolve_table_by_name,
                                      types={r[0]: r[1] for r in described})
                try:
                    sql = build_step_sql(step["op"], context, _carry(step["op"], step["params"], columns))
                    conn.execute(f"CREATE TEMP TABLE {q(view)} AS {sql}")
                except duckdb.Error as error:
                    raise DataError(f"{step['op']}: {_first_lines(str(error))}") from error
                made.append(view)
                table = view
            return table

        try:
            root = f"__tr_{token}_root"
            conn.execute(f"CREATE TEMP TABLE {q(root)} AS SELECT *, row_number() OVER () AS {q(POS)} FROM {q(base['table_name'])}")
            made.append(root)
            before, after = build(current[kept:], "b"), build(wanted[kept:], "a")
            return _compare(conn, before, after, offset, limit, changed_only)
        finally:
            for table in made:
                conn.execute(f"DROP TABLE IF EXISTS {q(table)}")


def _compare(conn, before: str, after: str, offset: int, limit: int, changed_only: bool) -> dict[str, Any]:
    def describe(table: str) -> dict[str, str]:
        return {r[0]: r[1] for r in conn.execute(f"DESCRIBE {q(table)}").fetchall()}

    def one_to_one(table: str, columns: dict[str, str]) -> bool:
        if POS not in columns:
            return False
        filled, distinct = conn.execute(f"SELECT COUNT({q(POS)}), COUNT(DISTINCT {q(POS)}) FROM {q(table)}").fetchone()
        return filled == distinct

    left, right = describe(before), describe(after)
    was, will = [c for c in left if c != POS], [c for c in right if c != POS]
    count = lambda table: int(conn.execute(f"SELECT COUNT(*) FROM {q(table)}").fetchone()[0])  # noqa: E731
    out: dict[str, Any] = {
        "columns_before": [{"name": c, "type": left[c]} for c in was], "columns": [{"name": c, "type": right[c]} for c in will],
        "added": [c for c in will if c not in left], "removed": [c for c in was if c not in right],
        "row_count_before": count(before), "row_count": count(after), "offset": offset}
    if not (one_to_one(before, left) and one_to_one(after, right)):
        got = conn.execute(f"SELECT {', '.join(q(c) for c in will)} FROM {q(after)} LIMIT {limit} OFFSET {offset}").fetchall()
        return {**out, "mapped": False, "total": out["row_count"], "rows": [[json_safe(x, cap=500) for x in r] for r in got]}
    shared = [c for c in was if c in right]

    def differs(c: str) -> str:
        mine = f"b.{q(c)}" if left[c] == right[c] else f"TRY_CAST(b.{q(c)} AS {right[c]})"
        lost = "" if left[c] == right[c] else f" OR (b.{q(c)} IS NOT NULL AND a.{q(c)} IS NULL)"
        return f"({mine} IS DISTINCT FROM a.{q(c)}{lost})"

    both = f"b.{q(POS)} IS NOT NULL AND a.{q(POS)} IS NOT NULL"
    join = (f"FROM (SELECT *, row_number() OVER () AS __n FROM {q(before)}) b FULL JOIN (SELECT *, row_number() OVER () AS __n FROM {q(after)}) a "
            f"ON a.{q(POS)} = b.{q(POS)}")
    counts = conn.execute(f"SELECT COUNT(*) FILTER (WHERE a.__n IS NULL), COUNT(*) FILTER (WHERE b.__n IS NULL)"
                          + "".join(f", COUNT(*) FILTER (WHERE {both} AND {differs(c)})" for c in shared) + f" {join}").fetchone()
    changed = {c: int(n) for c, n in zip(shared, counts[2:]) if n}
    touched = " OR ".join(["a.__n IS NULL", "b.__n IS NULL", *(f"({both} AND {differs(c)})" for c in changed), *(["TRUE"] if out["added"] else [])])
    where = f"WHERE {touched}" if changed_only else ""
    select = ", ".join([f"COALESCE(b.{q(POS)}, a.{q(POS)})", "b.__n IS NOT NULL", "a.__n IS NOT NULL",
                        *(f"b.{q(c)}" for c in was), *(f"a.{q(c)}" for c in will)])
    got = conn.execute(f"SELECT {select} {join} {where} ORDER BY COALESCE(b.__n, a.__n - 0.5), a.__n LIMIT {limit} OFFSET {offset}").fetchall()
    n = len(was)
    paired = [[r[0], [json_safe(x, cap=500) for x in r[3:3 + n]] if r[1] else None, [json_safe(x, cap=500) for x in r[3 + n:]] if r[2] else None] for r in got]
    first = conn.execute(f"SELECT MIN(b.__n) {join} WHERE {touched}").fetchone()[0] if changed or counts[0] or counts[1] else None
    total = conn.execute(f"SELECT COUNT(*) {join} {where}").fetchone()[0]
    return {**out, "mapped": True, "changed": changed, "removed_rows": int(counts[0]), "inserted_rows": int(counts[1]),
            "total": int(total), "first_changed": int(first) if first is not None else None, "rows": paired}


# ------------------------------------------------------------------------------------------------------------- words
_ES = {"sum": "suma", "avg": "media", "min": "mínimo", "max": "máximo", "count": "número", "count_distinct": "distintos", "median": "mediana", "stddev": "desviación"}


def sentence(op: str, params: Mapping[str, Any], lang: str = "es") -> str:
    """What a step does, in one line."""
    es, p = lang != "en", params or {}

    def names(value: Any) -> str:
        return ", ".join(str(v.get("column") if isinstance(v, Mapping) else v) for v in value or [])

    col = p.get("column")
    if op == "edit":
        parts = [(len(p.get(k) or []), s, m) for k, s, m in (
            ("cells", "celda" if es else "cell", "celdas" if es else "cells"), ("insert", "fila nueva" if es else "new row", "filas nuevas" if es else "new rows"),
            ("delete", "fila fuera" if es else "row out", "filas fuera" if es else "rows out"))]
        said = ", ".join(f"{n} {s if n == 1 else m}" for n, s, m in parts if n)
        return f"{'A mano' if es else 'By hand'}: {said}"
    if op == "group":
        made = ", ".join(f"{(_ES.get(a.get('fn') or 'sum') if es else a.get('fn')) or a.get('fn')} {a.get('column') or ''}".strip() for a in p.get("aggregations") or [])
        return f"{'Agrupa por' if es else 'Group by'} {names(p.get('group_by'))}: {made}"
    texts = {
        "filter": ("Deja las filas con {expr}", "Keep rows where {expr}"), "derive": ("{name} = {expr}", "{name} = {expr}"),
        "select": ("Deja {columns}", "Keep {columns}"), "drop": ("Quita {columns}", "Drop {columns}"), "cast": ("{column} pasa a {to}", "{column} becomes {to}"),
        "fill_null": ("Rellena los huecos de {column}", "Fill the gaps in {column}"), "drop_duplicates": ("Quita filas repetidas", "Drop repeated rows"),
        "split_column": ("Parte {column} en {into}", "Split {column} into {into}"), "text": ("Texto de {column}: {op}", "Text of {column}: {op}"),
        "replace": ("En {column}, «{pattern}» pasa a «{replacement}»", "In {column}, “{pattern}” becomes “{replacement}”"),
        "bin": ("Tramos de {column}", "Bins of {column}"), "date_parts": ("Partes de la fecha {column}", "Date parts of {column}"),
        "pivot": ("Columnas por {on} con {value}", "Columns by {on} with {value}"), "unpivot": ("Pasa a filas {on}", "Unpivot {on}"),
        "join": ("Cruza con {other_dataset}", "Join with {other_dataset}"), "union": ("Añade las filas de {other_dataset}", "Append the rows of {other_dataset}"),
        "sort": ("Ordena por {by}", "Sort by {by}"), "sample": ("Muestra de filas", "Sample of rows"), "window": ("Ventana {fn} de {column}", "Window {fn} of {column}"),
        "sql": ("SQL propio", "Custom SQL"), "ingest": ("Datos de partida", "Starting data"),
    }
    if op == "rename":
        return ", ".join(f"{a} → {b}" for a, b in (p.get("mapping") or {}).items())
    shape = texts.get(op)
    if shape is None:
        return op.replace("_", " ")
    known = {**{k: names(v) if isinstance(v, (list, tuple)) else v for k, v in p.items()}, "column": col}

    class Known(dict):
        def __missing__(self, key: str) -> str:
            return ""

    return " ".join(shape[0 if es else 1].format_map(Known({k: "" if v is None else v for k, v in known.items()})).split())[:200]
