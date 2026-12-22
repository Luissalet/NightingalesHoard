"""The grid: pages of rows, cells written by hand, the recipe as a list to edit, and the tables that come from other apps."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from .. import branch, recipes, tables
from ..open_uri import dataset_uri
from ..workbench.engine import DataError
from ..workbench.steps import StepError
from .deps import api_errors, services

router = APIRouter(prefix="/api")


@router.get("/datasets/{name}/rows")
@api_errors
def rows(request: Request, name: str, version: Optional[int] = None, offset: int = 0, limit: int = 200, sort: str = "", desc: bool = False,
         search: str = "", where: str = ""):
    return recipes.rows(services(request), name, version=version, offset=offset, limit=limit, sort=sort, desc=desc, search=search, where=where)


class CellsBody(BaseModel):
    cells: list[dict[str, Any]] = Field(default_factory=list)
    insert: list[dict[str, Any]] = Field(default_factory=list)
    delete: list[Any] = Field(default_factory=list)


@router.post("/datasets/{name}/cells")
@api_errors
def cells(request: Request, name: str, body: CellsBody):
    return recipes.edit_cells(services(request), name, body.cells, body.insert, body.delete)


class StepsBody(BaseModel):
    steps: list[dict[str, Any]]
    expected: str = ""                      # the ``recipe`` it was read with: another one means somebody changed it meanwhile


@router.put("/datasets/{name}/steps")
@api_errors
def set_steps(request: Request, name: str, body: StepsBody):
    return recipes.set_steps(services(request), name, body.steps, expected=body.expected)


class TraceBody(BaseModel):
    steps: Optional[list[dict[str, Any]]] = None
    proposal: str = ""
    changes: Optional[list[Any]] = None
    offset: int = 0
    limit: int = 200
    changed_only: bool = False


@router.post("/datasets/{name}/trace")
@api_errors
def trace(request: Request, name: str, body: TraceBody):
    """What the table would be with other steps, or with the waiting changes of a proposal, row by row. Writes nothing."""
    svc = services(request)
    steps = body.steps
    if steps is None:
        dataset = svc._dataset_row(name)
        waiting = branch.pending_steps(request.app.state.proposals, dataset_uri(dataset["id"]), body.proposal, body.changes)
        steps = branch.recipe_with(svc, dataset, waiting)
    try:
        return {**recipes.trace(svc, name, steps, offset=body.offset, limit=body.limit, changed_only=body.changed_only), "steps": steps}
    except (DataError, StepError) as error:                        # a formula half written is an answer, not a failure
        return {"ok": False, "error": str(error)}


class OpenBody(BaseModel):
    uri: str
    path: str = ""
    name: str = ""


@router.post("/tables/open")
@api_errors
def open_table(request: Request, body: OpenBody):
    return tables.open_table(services(request), body.uri, body.path, body.name)


@router.get("/datasets/{name}/link")
@api_errors
def link(request: Request, name: str):
    return tables.state(services(request), name)


@router.get("/datasets/{name}/changes")
@api_errors
def changes(request: Request, name: str):
    return tables.changes(services(request), name)


class ReturnBody(BaseModel):
    summary: str = ""


@router.post("/datasets/{name}/return")
@api_errors
def send_back(request: Request, name: str, body: ReturnBody):
    return tables.send_back(services(request), name, body.summary)
