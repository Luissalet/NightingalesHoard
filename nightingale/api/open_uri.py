"""``GET /api/open?uri=&locator=`` (under the data module: ``/data/api/open``): where a ``hoard://nightingale/...`` URI
of the central memory opens in this interface. Read only; see :mod:`nightingale.open_uri`."""

from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from ..open_uri import OpenError, resolve
from .deps import services

router = APIRouter()


@router.get("/api/open")
async def open_uri(request: Request, uri: str = Query(..., min_length=1, max_length=2048),
                   locator: Optional[str] = Query(None, max_length=512)):
    """``{ok, kind, id, title, path}``; 400 ``bad_uri``, 404 ``not_found``."""
    try:
        return await asyncio.to_thread(resolve, services(request), uri, locator)
    except OpenError as error:
        return JSONResponse(error.to_dict(), status_code=error.status)
    except ValueError as error:                                   # e.g. a dataset id too large for SQLite
        return JSONResponse({"ok": False, "code": "not_found", "error": str(error)}, status_code=404)
