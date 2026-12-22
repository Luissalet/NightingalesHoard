"""/api/* — the REST surface the React client calls. Every call here runs with
source="ui" in the analysis log (never "agent"), so "assistant activity" can
be told apart in the Log screen.
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import applang, family_delivery, figure_delivery
from .deps import api_errors, services

router = APIRouter(prefix="/api")


# ---- sources / ingestion ----------------------------------------------------

class IngestBody(BaseModel):
    kind: str = Field("file", pattern="^(file|folder|url|paste|hoard)$")
    app: Optional[str] = None  # kind=hoard: the family app and its tool
    tool: Optional[str] = None
    args: Optional[dict[str, Any]] = None
    list_path: Optional[str] = None
    preset: Optional[str] = None
    path: Optional[str] = None
    url: Optional[str] = None
    text: Optional[str] = None
    name: Optional[str] = None
    fmt: str = Field("csv", pattern="^(csv|json)$")
    glob: str = "*.csv"
    options: dict[str, Any] = Field(default_factory=dict)


class LanguageBody(BaseModel):
    language: str = Field(..., pattern="^(en|es)$")


@router.get("/language")
@api_errors
def get_language(request: Request):
    """The language the app is configured in: what a caller that does not ask for one gets."""
    return {"language": applang.current()}


@router.put("/language")
@api_errors
def put_language(request: Request, body: LanguageBody):
    """Store the interface language, so the stories and messages built without one come out in it."""
    return {"language": applang.set_language(body.language)}


@router.post("/sources/ingest")
@api_errors
def ingest(request: Request, body: IngestBody):
    svc = services(request)
    if body.kind == "hoard":
        return svc.ingest_hoard(body.app, body.tool, body.args, body.list_path, body.name, body.preset, body.options)
    if body.kind == "file":
        if not body.path:
            raise ValueError("path is required")
        return svc.ingest_file(body.path, body.name, body.options)
    if body.kind == "folder":
        if not body.path:
            raise ValueError("path is required")
        return svc.ingest_folder(body.path, body.name, body.glob)
    if body.kind == "url":
        if not body.url:
            raise ValueError("url is required")
        return svc.ingest_url(body.url, body.name, body.fmt, body.options)
    if not (body.text and body.name):
        raise ValueError("text and name are required")
    return svc.ingest_text(body.text, body.name, body.fmt, body.options)


@router.post("/sources/upload")
@api_errors
def upload_source(request: Request, file: UploadFile = File(...), name: str = Form("")):
    """A file chosen or dropped in the page: kept in the data folder and read like any other."""
    import re
    import shutil

    svc = services(request)
    safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", (file.filename or "datos.csv").replace("\\", "/").rsplit("/", 1)[-1]).strip(". ") or "datos.csv"
    inbox = svc.config.data_dir / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    target, n = inbox / safe, 2
    while target.exists():
        stem, dot, suffix = safe.rpartition(".")
        target, n = inbox / (f"{stem}_{n}.{suffix}" if dot else f"{safe}_{n}"), n + 1
    with target.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    wanted = name
    if not wanted:  # dropping "ventas.csv" twice gives ventas and ventas_2, as with the files
        from ..workbench.engine import slugify_name
        stem = safe.rpartition(".")[0] or safe
        wanted, n = stem, 2
        while svc.meta.get_dataset(slugify_name(wanted)) is not None:
            wanted, n = f"{stem}_{n}", n + 1
    try:
        return svc.ingest_file(str(target), wanted, {})
    except Exception:
        target.unlink(missing_ok=True)
        raise


@router.post("/family/dataset-from-revision")
@api_errors
def dataset_from_revision(request: Request, body: family_delivery.RevisionRequest):
    return family_delivery.receive_revision(services(request), body)


@router.get("/family/revisions")
@api_errors
def received_revisions(request: Request):
    return {"receipts": family_delivery.related_receipts(services(request), "dataset_from_revision")}


@router.get("/family/deliveries/{request_id}")
@api_errors
def family_delivery_get(request: Request, request_id: str):
    return family_delivery.get_receipt(services(request), request_id)


@router.get("/sources/hoard-presets")
@api_errors
def hoard_presets(request: Request, lang: str = ""):
    """Ready-made 'from the family' ingests (ledger transactions, shipments, screen time)."""
    from .. import hoard_source

    return {"presets": hoard_source.list_presets(lang)}


@router.get("/sources")
@api_errors
def sources(request: Request):
    return {"sources": [dict(r) for r in services(request).meta.list_sources()]}


@router.get("/workbooks/{dataset}")
@api_errors
def workbook_inventory(request: Request, dataset: str):
    return services(request).workbook_inventory(dataset)


# ---- datasets ----------------------------------------------------------------

@router.get("/datasets")
@api_errors
def list_datasets(request: Request):
    return services(request).list_datasets()


@router.get("/datasets/{name}/dependents")
@api_errors
def dataset_dependents(request: Request, name: str):
    return services(request).dataset_dependents(name)


@router.delete("/datasets/{name}")
@api_errors
def dataset_delete(request: Request, name: str, force: bool = False):
    return services(request).dataset_delete(name, force)


@router.post("/datasets/{name}/refresh")
@api_errors
def refresh(request: Request, name: str, check_quality: bool = True):
    return services(request).refresh(name, check_quality=check_quality)


@router.get("/datasets/{name}/profile")
@api_errors
def profile(request: Request, name: str, version: Optional[int] = None):
    return services(request).profile(name, version)


@router.get("/datasets/{name}/correlation")
@api_errors
def correlation(request: Request, name: str):
    return services(request).correlation(name)


@router.get("/datasets/{name}/frequencies")
@api_errors
def column_frequencies(request: Request, name: str, column: str, version: Optional[int] = None,
                       offset: int = 0, limit: int = 50):
    return services(request).column_frequencies(name, column, version, offset, limit)


@router.get("/datasets/{name}/versions/compare")
@api_errors
def compare_versions(request: Request, name: str, version_a: int = 0, version_b: Optional[int] = None):
    return services(request).compare_versions(name, version_a, version_b)


class CompareRowsBody(BaseModel):
    version_a: int = 0
    version_b: Optional[int] = None
    columns: Optional[list[str]] = None
    offset_a: int = 0
    offset_b: int = 0
    limit: int = 50


@router.post("/datasets/{name}/versions/rows")
@api_errors
def compare_rows(request: Request, name: str, body: CompareRowsBody):
    return services(request).compare_rows(name, **body.model_dump())


@router.get("/datasets/{name}/revision/{revision_id}/changes")
@api_errors
def dataset_revision_changes(request: Request, name: str, revision_id: int, offset: int = 0):
    from ..revision_changes import changes

    return changes(services(request), name, revision_id, offset)


@router.get("/datasets/{name}/revision/{revision_id}")
@api_errors
def dataset_revision(request: Request, name: str, revision_id: int):
    return services(request).revision(name, revision_id)


@router.get("/datasets/{name}/preview")
@api_errors
def preview(request: Request, name: str, version: Optional[int] = None, limit: int = 50):
    return services(request).preview(name, version, limit)


@router.get("/datasets/{name}/lineage")
@api_errors
def lineage(request: Request, name: str):
    return services(request).lineage(name)


@router.get("/datasets/{name}/recipe")
@api_errors
def recipe(request: Request, name: str, action: str = "show"):
    return services(request).recipe(name, action)


class TransformBody(BaseModel):
    op: str
    params: dict[str, Any] = Field(default_factory=dict)
    preview: bool = True


@router.post("/datasets/{name}/transform")
@api_errors
def transform(request: Request, name: str, body: TransformBody):
    svc = services(request)
    if body.preview:
        return svc.transform_preview(name, body.op, body.params)
    return svc.transform_apply(name, body.op, body.params)


class UndoBody(BaseModel):
    steps: int = 1


@router.post("/datasets/{name}/undo")
@api_errors
def undo(request: Request, name: str, body: UndoBody):
    return services(request).undo(name, body.steps)


@router.post("/datasets/{name}/redo")
@api_errors
def redo(request: Request, name: str, body: UndoBody):
    return services(request).redo(name, body.steps)


class JoinPreviewBody(BaseModel):
    other_dataset: str
    on: list[dict[str, str]]
    how: str = "left"


@router.post("/datasets/{name}/join-preview")
@api_errors
def join_preview(request: Request, name: str, body: JoinPreviewBody):
    return services(request).join_preview(name, body.other_dataset, body.on, body.how)


# ---- query ---------------------------------------------------------------

@router.get("/transforms")
@api_errors
def transform_operations(request: Request, op: Optional[str] = None, dataset: Optional[str] = None):
    return services(request).transform_operations(op, dataset)


class QueryBody(BaseModel):
    sql: str
    limit: int = 200


@router.post("/query")
@api_errors
def query(request: Request, body: QueryBody):
    return services(request).query(body.sql, body.limit)


# ---- quality ---------------------------------------------------------------

class QualityDefineBody(BaseModel):
    name: str
    kind: str
    params: dict[str, Any] = Field(default_factory=dict)


@router.post("/datasets/{name}/quality")
@api_errors
def quality_define(request: Request, name: str, body: QualityDefineBody):
    return services(request).quality_define(name, body.name, body.kind, body.params)


@router.get("/datasets/{name}/quality")
@api_errors
def quality_report(request: Request, name: str):
    return services(request).quality_report(name)


class QualityRunBody(BaseModel):
    rule_id: Optional[int] = None


@router.post("/datasets/{name}/quality/run")
@api_errors
def quality_run(request: Request, name: str, body: QualityRunBody):
    return services(request).quality_run(name, body.rule_id)


@router.delete("/quality/{rule_id}")
@api_errors
def quality_delete(request: Request, rule_id: int):
    return services(request).quality_delete(rule_id)


# ---- charts / dashboards ---------------------------------------------------

class ChartBody(BaseModel):
    dataset: str
    kind: str
    x: Optional[str] = None
    y: Optional[str] = None
    agg: str = "sum"
    color: Optional[str] = None
    filter: Optional[str] = None
    title: str = ""
    name: Optional[str] = None
    image: bool = False
    lang: str = "en"


@router.post("/charts/preview")
@api_errors
def chart_preview(request: Request, body: ChartBody):
    """The chart as it would be, without saving it. What is wrong with it is part of the answer."""
    from ..workbench.engine import DataError
    try:
        return services(request).chart_preview(body.dataset, body.kind, body.x, body.y, body.agg, body.color, body.filter, body.title)
    except (DataError, ValueError) as error:
        return {"error": str(error)}


@router.post("/charts")
@api_errors
def chart_create(request: Request, body: ChartBody):
    svc = services(request)
    return svc.chart_create(body.dataset, body.kind, body.x, body.y, body.agg, body.color, body.filter,
                             body.title, body.name, body.image, lang=body.lang)


@router.get("/charts")
@api_errors
def chart_list(request: Request):
    return services(request).chart_list()


@router.get("/charts/{chart_id}")
@api_errors
def chart_get(request: Request, chart_id: int, image: bool = False, lang: str = "en"):
    result = services(request).chart_get(chart_id, image, lang=lang)
    if not image:
        from ..figures import earlier_version

        result["saved_version"] = earlier_version(services(request), chart_id)
    return result


@router.post("/charts/{chart_id}/publish")
@api_errors
def chart_publish(request: Request, chart_id: int, as_saved: bool = False):
    from ..figures import publish

    return publish(services(request), chart_id, as_saved)


@router.get("/figures")
@api_errors
def figure_list(request: Request):
    from ..figures import list_figures

    return list_figures(services(request))


@router.get("/figures/{figure_id}")
@api_errors
def figure_get(request: Request, figure_id: str):
    from ..derivatives import figure_status
    from ..figures import present, stored

    figure = stored(services(request), figure_id)
    return {**present(figure), "status": figure_status(services(request), figure)}


@router.post("/figures/{figure_id}/refresh")
@api_errors
def figure_refresh(request: Request, figure_id: str):
    from ..derivatives import refresh

    return refresh(services(request), figure_id)


@router.get("/datasets/{name}/derivatives")
@api_errors
def dataset_derivatives(request: Request, name: str):
    from ..derivatives import derivatives

    return derivatives(services(request), dataset=name)


@router.post("/figures/{figure_id}/chapters")
@api_errors
def figure_chapters(request: Request, figure_id: str):
    return figure_delivery.renew(services(request), figure_id)


@router.get("/family/figure-targets")
@api_errors
def figure_targets(destination: str, q: str = ""):
    return figure_delivery.targets(destination, q)


@router.get("/family/figure-projects")
@api_errors
def figure_projects():
    return figure_delivery.projects()


@router.post("/figures/send")
@api_errors
def figure_send(request: Request, body: figure_delivery.FigureDeliveryRequest):
    return figure_delivery.send(services(request), body)


@router.post("/figures/{figure_id}/memory")
@api_errors
def figure_memory(request: Request, figure_id: str):
    from ..figures import publish_memory

    return publish_memory(services(request), figure_id)


@router.get("/figures/{figure_id}/deliveries")
@api_errors
def figure_deliveries(request: Request, figure_id: str):
    return figure_delivery.history(services(request), figure_id)


@router.get("/figures/{figure_id}/rows")
@api_errors
def figure_rows(request: Request, figure_id: str, offset: int = 0):
    from ..figures import rows

    return rows(services(request), figure_id, offset)


@router.delete("/charts/{chart_id}")
@api_errors
def chart_delete(request: Request, chart_id: int):
    return services(request).chart_delete(chart_id)


class DashboardCreateBody(BaseModel):
    name: str
    items: list[dict[str, Any]] = Field(default_factory=list)
    filter: dict[str, Any] = Field(default_factory=dict)


@router.post("/dashboards")
@api_errors
def dashboard_create(request: Request, body: DashboardCreateBody):
    return services(request).dashboard_create(body.name, body.items, body.filter)


@router.get("/dashboards")
@api_errors
def dashboard_list(request: Request):
    return services(request).dashboard_list()


@router.get("/dashboards/action-schemas")
@api_errors
def dashboard_action_schemas(request: Request):
    return services(request).dashboard_action_schemas()


class DashboardActionBody(BaseModel):
    action: dict[str, Any]


@router.post("/dashboards/{dashboard_id}/actions")
@api_errors
def dashboard_apply_action(request: Request, dashboard_id: int, body: DashboardActionBody):
    return services(request).dashboard_apply(dashboard_id, body.action)


@router.post("/dashboards/{dashboard_id}/undo")
@api_errors
def dashboard_undo(request: Request, dashboard_id: int):
    return services(request).dashboard_undo(dashboard_id)


@router.post("/dashboards/{dashboard_id}/redo")
@api_errors
def dashboard_redo(request: Request, dashboard_id: int):
    return services(request).dashboard_redo(dashboard_id)


@router.get("/dashboards/{dashboard_id}/history")
@api_errors
def dashboard_history(request: Request, dashboard_id: int, limit: int = 100):
    return services(request).dashboard_history(dashboard_id, limit)


@router.get("/dashboards/{dashboard_id}")
@api_errors
def dashboard_get(request: Request, dashboard_id: int):
    return services(request).dashboard_get(dashboard_id)


class DashboardItemBody(BaseModel):
    item: dict[str, Any]


@router.post("/dashboards/{dashboard_id}/items")
@api_errors
def dashboard_add(request: Request, dashboard_id: int, body: DashboardItemBody):
    return services(request).dashboard_add(dashboard_id, body.item)


# ---- models --------------------------------------------------------------

class ModelTrainBody(BaseModel):
    dataset: str
    target: str
    features: Optional[list[str]] = None
    task: Optional[str] = None
    algorithm: Optional[str] = None
    test_size: float = 0.2
    seed: int = 42
    write_to: Literal["new_dataset", "new_version", "none"] = "new_dataset"
    name: Optional[str] = None


@router.post("/models/train")
@api_errors
def model_train(request: Request, body: ModelTrainBody):
    svc = services(request)
    return svc.model_train(body.dataset, body.target, body.features, body.task, body.algorithm,
                            body.test_size, body.seed, body.write_to, body.name)


class ClusterBody(BaseModel):
    dataset: str
    features: list[str]
    k: Optional[int] = None
    seed: int = 42
    write_to: Literal["new_dataset", "new_version", "none"] = "new_dataset"
    name: Optional[str] = None


@router.post("/models/cluster")
@api_errors
def model_cluster(request: Request, body: ClusterBody):
    svc = services(request)
    return svc.model_cluster(body.dataset, body.features, body.k, body.seed, body.write_to, body.name)


class PcaBody(BaseModel):
    dataset: str
    features: list[str]
    n_components: int = 2
    seed: int = 42


@router.post("/models/pca")
@api_errors
def model_pca(request: Request, body: PcaBody):
    return services(request).model_pca(body.dataset, body.features, body.n_components, body.seed)


class AnomalyBody(BaseModel):
    dataset: str
    features: list[str]
    contamination: float = 0.05
    seed: int = 42
    write_to: Literal["new_dataset", "new_version", "none"] = "new_dataset"
    name: Optional[str] = None


@router.post("/models/anomaly")
@api_errors
def model_anomaly(request: Request, body: AnomalyBody):
    svc = services(request)
    return svc.model_anomaly(body.dataset, body.features, body.contamination, body.seed, body.write_to, body.name)


class ForecastBody(BaseModel):
    dataset: str
    date_col: str
    value_col: str
    horizon: int = 12
    seasonal_period: Optional[int] = None
    name: Optional[str] = None
    write_to: Literal["new_dataset", "none"] = "new_dataset"
    freq: str = "auto"


@router.post("/models/forecast")
@api_errors
def model_forecast(request: Request, body: ForecastBody):
    svc = services(request)
    return svc.model_forecast(body.dataset, body.date_col, body.value_col, body.horizon, body.seasonal_period,
                               body.name, body.write_to, freq=body.freq)


@router.get("/models")
@api_errors
def model_list(request: Request, dataset: Optional[str] = None):
    return services(request).model_list(dataset)


# ---- export ----------------------------------------------------------------

class WorkbookUpdateBody(BaseModel):
    dataset: str
    version: Optional[int] = Field(None, ge=0)


class SheetBody(BaseModel):
    dataset: str
    version: Optional[int] = Field(None, ge=0)
    sheet_name: Optional[str] = None
    totals: bool = False


class ExportBody(BaseModel):
    dataset: str
    format: str = "csv"
    path: Optional[str] = None
    mode: str = "flat"
    version: Optional[int] = Field(None, ge=0)
    workbook_updates: Optional[list[WorkbookUpdateBody]] = None
    sheet_name: Optional[str] = None
    totals: bool = False
    extra_sheets: Optional[list[SheetBody]] = None


@router.post("/export")
@api_errors
def export(request: Request, body: ExportBody):
    updates = [item.model_dump(exclude_none=True) for item in body.workbook_updates] if body.workbook_updates is not None else None
    extra = [item.model_dump(exclude_none=True) for item in body.extra_sheets] if body.extra_sheets is not None else None
    return services(request).export(body.dataset, body.format, body.path, mode=body.mode,
                                    version=body.version, workbook_updates=updates, sheet_name=body.sheet_name,
                                    totals=body.totals, extra_sheets=extra)


class ExportDownloadBody(BaseModel):
    dataset: str
    format: Literal["csv", "json", "parquet", "xlsx"] = "csv"
    version: int = Field(..., ge=0)


@router.post("/export/download")
@api_errors
def export_download(request: Request, body: ExportDownloadBody):
    filename = f"{body.dataset}_v{body.version}.{body.format}"
    result = services(request).export(body.dataset, body.format, filename, version=body.version)
    return FileResponse(result["path"], filename=filename)


class WorkbookDownloadBody(BaseModel):
    dataset: str
    version: int = Field(..., ge=0)


@router.post("/export/workbook/download")
@api_errors
def workbook_download(request: Request, body: WorkbookDownloadBody):
    filename = f"{body.dataset}_v{body.version}_workbook.xlsx"
    result = services(request).export(body.dataset, "xlsx", filename,
                                      mode="preserve_workbook", version=body.version)
    return FileResponse(result["path"], filename=filename)


# ---- log ---------------------------------------------------------------

@router.get("/log")
@api_errors
def log_search(request: Request, q: Optional[str] = None, source: Optional[str] = None,
               dataset: Optional[str] = None, limit: int = 50):
    return services(request).log_search(q, source, dataset, limit)


@router.get("/log/{op_id}")
@api_errors
def log_get(request: Request, op_id: str):
    return services(request).log_get(op_id)


# ---- ask your data -------------------------------------------------------

class AskBody(BaseModel):
    question: str
    datasets: Optional[list[str]] = None


@router.post("/ask")
@api_errors
async def ask(request: Request, body: AskBody):
    return await services(request).ask(body.question, body.datasets)


@router.get("/ask/available")
@api_errors
def ask_available(request: Request):
    return services(request).ask_available()
