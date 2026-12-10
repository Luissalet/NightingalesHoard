"""«Related across the family» for a dataset: what the other apps of the family know about it.

The page only names the dataset on screen (``GET /data/api/datasets/{name}/related``). The server builds the question
itself from the dataset's name and the names of the columns the family ontology recognises as business terms (the
same lookup as ``/api/datasets/{name}/ontology``), never from values or rows, and fixes the scope, so whatever the page
sends as ``title``, ``text`` or ``scope`` is ignored. It follows the setting ``knowledge.ontology``: with ``off`` the
memory is not asked at all (``{ok: false, reason: "off"}``) and the page does not show the section. The shared
element (``hoard_link.related_element``) is served at ``/data/api/family/related.js``; each entry opens through
``.../related/open`` (the hub's ``/api/open`` relayed with the app's token)."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from ..hoard_link import fam_related
from ..hoard_link.related_element import RELATED_JS
from .deps import services

router = APIRouter()

#: datasets carry no sphere of their own: they all live in the personal sphere of the family memory
SCOPE = {"sphere": "personal"}
APP = "nightingale"
#: at most this many recognised column names make up the text the question is built from
MAX_COLUMNS = 24
RELATED_TIMEOUT_S = 3.5
NO_STORE = {"Cache-Control": "no-store"}


def dataset_uri(dataset_id: int) -> str:
    return f"hoard://nightingale/dataset/{dataset_id}"


def _off(svc) -> bool:
    return svc.ontology.setting()["value"] == "off"


def dataset_question(svc, name: str) -> dict:
    """``{uri, title, text, scope}`` for a dataset: its name and the names of its recognised columns (none when the
    ontology is unavailable). ``LookupError``/``ValueError`` for an unknown dataset."""
    row = svc._dataset_row(name)
    block = svc.ontology_for(row["name"])
    columns: list[str] = []
    if block.get("status") == "ok":
        for hint in block.get("columns") or []:
            column = hint.get("column") if isinstance(hint, dict) else None
            if isinstance(column, str) and column not in columns:
                columns.append(column)
    return {"uri": dataset_uri(row["id"]), "title": row["name"], "text": " ".join(columns[:MAX_COLUMNS]),
            "scope": dict(SCOPE)}


def _question(request: Request, name: str, *, build: bool = True):
    """The question for ``name`` (``True`` instead when ``build`` is false), ``None`` when the setting is off; 404 for
    an unknown dataset either way."""
    svc = services(request)
    try:
        if _off(svc) or not build:
            svc._dataset_row(name)
            return None if _off(svc) else True
        return dataset_question(svc, name)
    except (LookupError, ValueError) as error:
        raise HTTPException(404, str(error) or "Dataset not found") from error


@router.get("/api/datasets/{name}/related", include_in_schema=False)
async def related(request: Request, name: str, limit: int = fam_related.DEFAULT_LIMIT):
    question = await asyncio.to_thread(_question, request, name)
    if question is None:
        return JSONResponse({"ok": False, "items": [], "apps": [], "terms": [], "took_ms": 0, "reason": "off"},
                            headers=NO_STORE)
    body = await asyncio.to_thread(fam_related.related, uri=question["uri"], title=question["title"],
                                   text=question["text"] or None, scope=question["scope"], exclude_app=APP,
                                   limit=limit, timeout_s=RELATED_TIMEOUT_S)
    return JSONResponse(body, headers=NO_STORE)


@router.get("/api/datasets/{name}/related/open", include_in_schema=False)
async def related_open(request: Request, name: str, uri: str = "", locator: str | None = None):
    if await asyncio.to_thread(lambda: _question(request, name, build=False)) is None:
        return JSONResponse({"ok": False, "reason": "off"}, headers=NO_STORE)
    body = await asyncio.to_thread(fam_related.open_target, uri, locator or None)
    return JSONResponse(body, headers=NO_STORE)


@router.get(fam_related.SCRIPT_PATH, include_in_schema=False)
def related_script():
    return Response(RELATED_JS, media_type="application/javascript", headers={"Cache-Control": "no-cache"})
