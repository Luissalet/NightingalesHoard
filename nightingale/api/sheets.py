"""/api/sheets/* — Excel workbooks compiled to an executable, verified, exportable calculation."""

from __future__ import annotations

import tempfile
from shutil import copyfileobj
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.formparsers import MultiPartException

from ..sheets.store import SUFFIXES, WorkbookStore
from ..texts import t
from .deps import api_errors, services

router = APIRouter(prefix="/api/sheets")
MAX_WORKBOOK_UPLOAD_MIB = 64
MAX_WORKBOOK_UPLOAD_BYTES = MAX_WORKBOOK_UPLOAD_MIB * 1024 * 1024
MAX_WORKBOOK_FORM_OVERHEAD_BYTES = 1024 * 1024


def _upload_limit_error(lang=None):
    return HTTPException(413, t("wb.upload_too_large", lang, size=MAX_WORKBOOK_UPLOAD_MIB))


class WorkbookUploadRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def bounded_upload(request):
            remaining = MAX_WORKBOOK_UPLOAD_BYTES + MAX_WORKBOOK_FORM_OVERHEAD_BYTES

            async def receive():
                nonlocal remaining
                message = await request.receive()
                remaining -= len(message.get("body", b""))
                if remaining < 0:
                    # This exception lets the multipart parser close its partial files.
                    raise MultiPartException("Workbook upload too large")
                return message

            try:
                return await handle(Request(request.scope, receive))
            except StarletteHTTPException:
                if remaining < 0:
                    raise _upload_limit_error(request.query_params.get("lang")) from None
                raise

        return bounded_upload


def store(request: Request) -> WorkbookStore:
    return WorkbookStore(services(request).config.data_dir)


@router.get("")
@api_errors
def list_workbooks(request: Request):
    from ..sheets.reference import engines
    return {"workbooks": store(request).list(), "engines": engines()}


class CompileBody(BaseModel):
    path: str
    name: Optional[str] = None


@router.post("/compile")
@api_errors
def compile_path(request: Request, body: CompileBody):
    st = store(request)
    path = st.user_path(services(request).config.data_dir, body.path)
    return st.compile(path, body.name, original=str(path))


@api_errors
def compile_upload(request: Request, file: UploadFile = File(...), name: Optional[str] = Form(None)):
    if file.size is not None and file.size > MAX_WORKBOOK_UPLOAD_BYTES:
        raise _upload_limit_error()
    suffix = Path(file.filename or "workbook.xlsx").suffix.lower()
    if suffix not in SUFFIXES:
        raise ValueError(t("wb.upload_suffix"))
    with tempfile.TemporaryDirectory(prefix="nightingale-upload-") as tmp:
        p = Path(tmp) / ("upload" + suffix)
        with p.open("wb") as target:
            copyfileobj(file.file, target)
        return store(request).compile(p, name or Path(file.filename or "libro").stem, original=file.filename)


router.add_api_route("/upload", compile_upload, methods=["POST"], route_class_override=WorkbookUploadRoute)


@router.get("/{wid}")
@api_errors
def get_workbook(request: Request, wid: str):
    return store(request).get(wid)


@router.delete("/{wid}")
@api_errors
def delete_workbook(request: Request, wid: str):
    return store(request).delete(wid)


class EvaluateBody(BaseModel):
    inputs: dict[str, Any] = Field(default_factory=dict)
    as_of: Optional[str] = None


@router.post("/{wid}/evaluate")
@api_errors
def evaluate(request: Request, wid: str, body: EvaluateBody):
    return store(request).evaluate(wid, body.inputs, body.as_of)


@router.post("/{wid}/check")
@api_errors
def check(request: Request, wid: str):
    return store(request).check(wid)


class VerifyBody(BaseModel):
    engine: Optional[Literal["excel", "libreoffice"]] = None
    cases: Optional[list[dict[str, Any]]] = None
    n: int = Field(default=12, ge=1, le=200)
    seed: int = 7


@router.post("/{wid}/verify")
@api_errors
def verify(request: Request, wid: str, body: VerifyBody):
    return store(request).verify(wid, engine=body.engine, cases=body.cases, n=body.n, seed=body.seed)


@router.get("/{wid}/trace")
@api_errors
def trace(request: Request, wid: str, cell: str):
    return store(request).trace(wid, cell)


@router.get("/{wid}/export.py")
@api_errors
def export_py(request: Request, wid: str):
    filename, code = store(request).export_code(wid)
    return Response(code, media_type="text/x-python; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# --- explain: sensitivity, scenarios, units -------------------------------------

class SensitivityBody(BaseModel):
    output: Optional[str] = None
    delta: float = Field(default=0.1, gt=0)
    steps: Optional[dict[str, float]] = None


@router.post("/{wid}/sensitivity")
@api_errors
def sensitivity(request: Request, wid: str, body: SensitivityBody):
    from ..sheets import explain_ops
    return explain_ops.sensitivity(services(request), store(request), wid, body.output, body.delta, body.steps)


class ScenarioBody(BaseModel):
    inputs: dict[str, Any]
    note: Optional[str] = None


class CompareBody(BaseModel):
    scenarios: Optional[list[str]] = None


@router.get("/{wid}/scenarios")
@api_errors
def scenarios_list(request: Request, wid: str):
    return store(request).scenario_list(wid)


@router.post("/{wid}/scenarios/compare")
@api_errors
def scenarios_compare(request: Request, wid: str, body: CompareBody):
    from ..sheets import explain_ops
    return explain_ops.scenario_compare(services(request), store(request), wid, body.scenarios)


@router.put("/{wid}/scenarios/{name}")
@api_errors
def scenario_put(request: Request, wid: str, name: str, body: ScenarioBody):
    from ..sheets import explain_ops
    return explain_ops.scenario_save(services(request), store(request), wid, name, body.inputs, body.note)


@router.delete("/{wid}/scenarios/{name}")
@api_errors
def scenario_del(request: Request, wid: str, name: str):
    from ..sheets import explain_ops
    return explain_ops.scenario_delete(services(request), store(request), wid, name)


class UnitsBody(BaseModel):
    units: dict[str, Optional[str]] = Field(default_factory=dict)


@router.get("/{wid}/units")
@api_errors
def units_get(request: Request, wid: str):
    from ..sheets import explain_ops
    return explain_ops.units(services(request), store(request), wid)


@router.put("/{wid}/units")
@api_errors
def units_put(request: Request, wid: str, body: UnitsBody):
    from ..sheets import explain_ops
    return explain_ops.units(services(request), store(request), wid, body.units)


@router.get("/{wid}/export.app.py")
@api_errors
def export_app(request: Request, wid: str):
    filename, code = store(request).export_code(wid, format="app")
    return Response(code, media_type="text/x-python; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})
