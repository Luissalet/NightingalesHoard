"""Proposals over a dataset: what an agent would change in its cells and in its recipe, for the person to keep or discard.

The document of a dataset is its recipe (``steps/<id>/params/expr`` is the formula of a column) and, up to ``MAX_ROWS``
rows, its cells (``rows/<row>/<column>``; a row goes by its ``id`` or by its position). The write tools are not rehearsed,
because the rows live in DuckDB: :func:`meaning` says which changes each call would make."""

from __future__ import annotations

import json
from typing import Any, Optional

from . import recipes
from .hoard_link import fam_proposals
from .hoard_link.agentkit import AppError
from .open_uri import dataset_uri
from .workbench.engine import DataError, json_safe, q
from .workbench.steps import StepError

MAX_ROWS = 3000
MISSING = fam_proposals.MISSING


def _row(svc, ident: str):
    return svc.meta.get_dataset_by_id(int(ident)) if ident.isdecimal() else svc.meta.get_dataset(ident)


def load(svc, ident: str) -> Optional[dict[str, Any]]:
    dataset = _row(svc, ident)
    if dataset is None:
        return None
    version = svc._version_row(dataset)
    out: dict[str, Any] = {"title": dataset["name"],
                           "steps": [{"id": s["id"], "op": s["op"], "params": s["params"]} for s in recipes.steps_of(svc, dataset)]}
    if version["row_count"] <= MAX_ROWS:
        key = recipes.row_key(svc, version)
        names = [c["name"] for c in json.loads(version["columns_json"] or "[]")]
        with svc.engine.lock() as conn:
            got = conn.execute(f"SELECT * FROM {q(version['table_name'])}").fetchall()
        rows = []
        for n, values in enumerate(got, 1):
            row = {c: json_safe(v) for c, v in zip(names, values) if c != "id"}
            rows.append({"id": str(json_safe(values[names.index("id")])) if key else str(n), **row})
        out["rows"] = rows
    return out


def apply(svc, ref, value: Any) -> Optional[str]:
    dataset = _row(svc, ref.id)
    if dataset is None:
        raise AppError("not_found", "That dataset is not there any more.")
    name, parts = dataset["name"], ref.parts
    try:
        if parts[0] == "rows":
            return _apply_row(svc, name, ref, value)
        if parts[0] == "steps" and len(parts) == 2:
            if value is MISSING:
                recipes.change_step(svc, name, parts[1], "remove", source="proposal")
            else:
                recipes.change_step(svc, name, parts[1], "insert", op=value.get("op"), params=value.get("params") or {}, after=ref.after, source="proposal")
            return None
        if parts[0] == "steps" and parts[2] == fam_proposals.AFTER:
            recipes.change_step(svc, name, parts[1], "move", after=value, source="proposal")
            return None
        if parts[0] == "steps":
            step = next((s for s in recipes.steps_of(svc, dataset) if s["id"] == parts[1]), None)
            if step is None:
                raise AppError("not_found", "That step is not there any more.")
            doc = fam_proposals.place_in({"op": step["op"], "params": step["params"]}, parts[2:], value)
            params = {k: v for k, v in (doc.get("params") or {}).items() if v is not None}
            recipes.change_step(svc, name, parts[1], "edit", op=doc["op"], params=params, source="proposal")
            return None
    except (DataError, StepError) as error:
        raise AppError("invalid", str(error)) from error
    raise AppError("unsupported", "Only the cells and the steps of a dataset can be proposed.")


def _apply_row(svc, name: str, ref, value: Any) -> Optional[str]:
    parts = ref.parts
    if len(parts) == 3:
        recipes.edit_cells(svc, name, [{"row": parts[1], "column": parts[2], "value": None if value is MISSING else value}], source="proposal")
        return None
    if value is MISSING:
        recipes.edit_cells(svc, name, delete=[parts[1]], source="proposal")
        return None
    keyed = recipes.row_key(svc, svc._version_row(svc._dataset_row(name)))
    values = {k: v for k, v in value.items() if k != "id" or keyed}
    recipes.edit_cells(svc, name, insert=[{"values": values, "after": ref.after}], source="proposal")
    return None if keyed else f"rows/{int(ref.after) + 1 if ref.after else 1}"


def label(doc: Any, path: str) -> str:
    parts = fam_proposals.split_path(path)
    if parts[0] == "steps":
        step = fam_proposals.walk(doc, parts[:2])
        said = recipes.sentence(step["op"], step.get("params") or {}) if isinstance(step, dict) else ""
        return f"Paso, {said}" if said else "Paso nuevo de la receta"
    row = fam_proposals.walk(doc, parts[:2])
    words = next((str(v) for k, v in row.items() if k != "id" and isinstance(v, str) and v and not v[:4].isdigit()), "") if isinstance(row, dict) else ""
    where = words[:60] or f"Fila {parts[1]}"
    return f"{where}, {parts[2]}" if len(parts) > 2 else where


def pending_steps(proposals: fam_proposals.Proposals, uri: str, pid: str = "", only: Any = None) -> list[dict[str, Any]]:
    """The waiting changes of the recipe of one dataset, oldest first."""
    found = [proposals.get(pid)] if pid else [proposals.get(p["id"]) for p in proposals.list(uri=uri)["proposals"][::-1]]
    return [c for p in found for c in p["changes"] if c["uri"] == uri and c["status"] == "pending" and c["path"].startswith("steps/")
            and (only is None or c["id"] in only or c["n"] in only)]


def recipe_with(svc, dataset, changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The recipe as it would be with those changes kept."""
    doc = {"steps": [{"id": s["id"], "op": s["op"], "params": s["params"]} for s in recipes.steps_of(svc, dataset)]}
    for change in changes:
        parts = fam_proposals.split_path(change["path"])
        value = MISSING if change["op"] == "delete" else change["after"]
        after = (change.get("position") or {}).get("after") if change["op"] == "insert" else None
        doc = fam_proposals.place_in(doc, parts, value, after)
    return doc["steps"]


def build(app, data_dir) -> fam_proposals.Proposals:
    """The proposals of the data module, wired to its tools."""
    from .agent_tools import TOOLS, call_tool_sync

    proposals = fam_proposals.Proposals(data_dir, app="nightingale", ctx=lambda: app.state.services)
    proposals.kind("dataset", load=load, apply=apply, label=label, url=lambda ident, _path: f"/data/#/open?uri={dataset_uri(ident)}")

    def things(_name: str, args: dict[str, Any], _result: Any) -> list[str]:
        svc, name = app.state.services, args.get("dataset")
        row = svc.meta.get_dataset(str(name)) if name else None
        return [dataset_uri(row["id"])] if row is not None else []

    def meaning(svc, name: str, args: dict[str, Any]) -> Any:
        if name not in ("data_transform", "data_cells", "data_recipe") or not args.get("dataset"):
            return None
        dataset = svc._dataset_row(args["dataset"])
        uri = dataset_uri(dataset["id"])
        waiting = pending_steps(proposals, uri)
        added = [c["path"].split("/")[1] for c in waiting if c["op"] == "insert"]
        steps = recipe_with(svc, dataset, waiting)
        last = added[-1] if added else steps[-1]["id"] if steps else None

        def new_step(op: str, params: dict[str, Any]) -> dict[str, Any]:
            ident = recipes.new_step_id()
            recipes.trace(svc, dataset["name"], [*steps, {"id": ident, "op": op, "params": params}], limit=1)      # a wrong step says so now
            return {"uri": uri, "changes": [{"op": "insert", "path": f"steps/{ident}", "after": {"op": op, "params": params}, "position": {"after": last},
                                             "label": recipes.sentence(op, params)}]}

        try:
            if name == "data_transform":
                return None if args.get("op") == "help" or args.get("preview") else new_step(str(args.get("op") or ""), dict(args.get("params") or {}))
            if name == "data_cells":
                return _cells(svc, dataset, uri, args, new_step)
            return _recipe_change(svc, uri, args, steps, new_step)
        except (DataError, StepError) as error:
            raise AppError("invalid", str(error)) from error

    proposals.tools(TOOLS, call=call_tool_sync, things=things, propose=meaning)
    return proposals


def _cells(svc, dataset, uri: str, args: dict[str, Any], new_step) -> dict[str, Any]:
    version = svc._version_row(dataset)
    types = {c["name"]: c["type"] for c in json.loads(version["columns_json"] or "[]")}
    if version["row_count"] > MAX_ROWS:                            # too long to look at cell by cell: one step with all of them
        params = {k: args[k] for k in ("cells", "insert", "delete") if args.get(k)}
        key = recipes.row_key(svc, version)
        return new_step("edit", {**params, **({"key": key} if key else {})})
    out: list[dict[str, Any]] = []
    for cell in args.get("cells") or []:
        column = str(cell.get("column"))
        if column not in types:
            raise DataError(f"unknown column {column!r}; available: {list(types)}")
        out.append({"path": fam_proposals.join_path(["rows", cell.get("row"), column]), "after": recipes.typed(cell.get("value"), types[column], column),
                    "split": False, **({"reason": cell["reason"]} if cell.get("reason") else {})})
    for row in args.get("delete") or []:
        out.append({"op": "delete", "path": fam_proposals.join_path(["rows", row])})
    for n, new in enumerate(args.get("insert") or []):
        values = {c: recipes.typed(v, types.get(c, "VARCHAR"), c) for c, v in (new.get("values") or {}).items()}
        ident = str(values.get("id") or f"{recipes.new_step_id()}{n}")
        out.append({"op": "insert", "path": fam_proposals.join_path(["rows", ident]), "after": values,
                    **({"position": {"after": None if new["after"] is None else str(new["after"])}} if "after" in new else {})})
    return {"uri": uri, "changes": out}


def _recipe_change(svc, uri: str, args: dict[str, Any], steps: list[dict[str, Any]], new_step) -> Any:
    action, wanted = args.get("action") or "show", str(args.get("step") or "")
    if action not in ("edit", "remove", "move"):
        return None
    at = next((i for i, s in enumerate(steps) if wanted == s["id"] or wanted == str(i + 1)), None)
    if at is None:
        raise DataError(f"the recipe has no step {wanted!r}")
    step = steps[at]
    path = f"steps/{step['id']}"
    if action == "remove":
        recipes.trace(svc, args["dataset"], [*steps[:at], *steps[at + 1:]], limit=1)
        return {"uri": uri, "changes": [{"op": "delete", "path": path}]}
    if action == "move":
        after = str(args.get("after") or "") or None
        return {"uri": uri, "changes": [{"path": f"{path}/{fam_proposals.AFTER}", "after": steps[int(after) - 1]["id"] if after and after.isdecimal() else after}]}
    params = {**step["params"], **(args.get("params") or {})}
    recipes.trace(svc, args["dataset"], [*steps[:at], {**step, "params": {k: v for k, v in params.items() if v is not None}}, *steps[at + 1:]], limit=1)
    return {"uri": uri, "changes": [{"path": fam_proposals.join_path(["steps", step["id"], "params", k]), "after": v, "split": False}
                                    for k, v in params.items() if step["params"].get(k) != v]}
