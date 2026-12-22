"""Tools exposed to the assistant. One list drives /api/agent/* and mcp_server.py.

Descriptions start with a plain-language summary and end with EN/ES keyword
hints, as required by the family contract. Every tool proxies straight to a
`Services` method: this file only validates input and shapes the call.
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from .hoard_link import agentkit
from .hoard_link.agentkit import Empty, Tool, ann as _ann, cap_result
from . import family_delivery, figure_delivery, handoff, open_uri, recipes, tables
from .services import Services
from .texts import use_lang

AGENT_INSTRUCTIONS = (
    "Nightingale's Hoard is the user's own data workbench: ingest files/folders/URLs/pasted text into a local "
    "DuckDB workbench, clean data with versioned steps (undo/redo, lineage, recipe export/replay), define and run "
    "quality rules, build charts and dashboards, train quick models (supervised/clustering/PCA/anomaly/forecast), "
    "and query everything read-only with SQL. Analysis operations are recorded in the log with an id like "
    "'N-000123'; read-only help lookups do not create log entries. Cite an analysis id when reporting its result. Always preview a transform "
    "(data_transform with preview=true) before applying it when the change is not obviously safe. Never assume a "
    "dataset name: call data_list first if unsure. This app never reads files or the database directly outside "
    "these tools. Join coverage (data_join_preview) reads current saved versions without changing versions or creating an analysis record. "
    "data_profile and data_dashboard semantic_suggest carry an `ontology` block: business terms, joins and metrics "
    "that the family's central memory has ratified, as suggestions only (status ok/off/unavailable); data_terms "
    "lists them or finds where a term appears locally."
)


class IngestArgs(BaseModel):
    action: Literal["ingest", "delete"] = Field(
        "ingest", description="'ingest' (default) loads a new dataset. 'delete' permanently removes an existing "
                               "one (its versions, quality rules, charts and models) — pass `name` as the dataset "
                               "to delete; other ingest-only fields are ignored.")
    kind: Literal["file", "folder", "url", "paste", "hoard"] = Field(
        "file", description="What to ingest (action=ingest). 'hoard' = the records another Hoard app returns from one of "
                             "its tools, called through the hub: give `preset` (ledger_transactions, phileas_shipments, "
                             "argus_app_time [tool name unverified]) or `app` + `tool` (+ `args`, `list_path`); "
                             "app='hoardhub' reads a tool of the hub itself (hub_agora_tasks, hub_order_receipts...). "
                             "'folder' stacks every file matching `glob` by column name, so files with different "
                             "columns load together.")
    path: Optional[str] = Field(None, description="Absolute path to a file or folder (kind=file/folder).")
    url: Optional[str] = Field(None, description="http(s) URL to a CSV/JSON resource (kind=url).")
    text: Optional[str] = Field(None, description="Pasted CSV/JSON text (kind=paste).")
    name: Optional[str] = Field(None, max_length=200, description=(
        "Dataset name. For action=ingest, derived from the source if omitted; for action=delete, the dataset to "
        "delete (required)."))
    fmt: Literal["csv", "json"] = Field("csv", description="Format for kind=url/paste.")
    glob: str = Field("*.csv", description="File pattern for kind=folder, e.g. '*.csv' or '*.parquet'.")
    app: Optional[str] = Field(None, max_length=60, description="kind=hoard: the app id, e.g. 'ledger', 'phileas'.")
    tool: Optional[str] = Field(None, max_length=100, description="kind=hoard: the tool of that app, e.g. 'list_entries'.")
    args: Optional[dict[str, Any]] = Field(None, description="kind=hoard: arguments for that tool (a preset brings its own).")
    list_path: Optional[str] = Field(None, max_length=200, description=(
        "kind=hoard: where the list of records is in the answer, e.g. 'items' or 'data.rows'. Omitted: it is found "
        "by itself. A path to an object of objects gives one row per key."))
    preset: Optional[str] = Field(None, max_length=60, description=(
        "kind=hoard: ledger_transactions (every entry, amounts in cents), phileas_shipments (delivered parcels with "
        "transit_days), argus_app_time (screen time per app; unverified tool name). Re-running a hoard ingest of the "
        "same dataset adds a new version (undo goes back); data_refresh rebuilds it and replays the recipe."))
    options: dict[str, Any] = Field(default_factory=dict, description=(
        "delimiter, header, encoding (utf-8/utf-16/latin-1), date_format, decimal_separator, thousands_separator, "
        "sheet/sheets/skip_rows (Excel), tables (SQLite), flatten (JSON); kind=hoard: paginate {size, max_rows}, "
        "max_rows, epoch_columns (suffix of columns holding epoch seconds), derive [{name, from, to}] (days between two epoch columns)."))
    force: bool = Field(False, description="action=delete only: delete even if charts/dashboards/models depend on "
                                             "this dataset (otherwise the call fails and lists them).")


class RefreshArgs(BaseModel):
    dataset: str = Field(..., description="Dataset name.")
    check_quality: bool = Field(True, description="Run saved quality rules after refresh and include any failures. Set false to skip.")


class DatasetArgs(BaseModel):
    dataset: str


class ProfileArgs(BaseModel):
    dataset: str
    version: Optional[int] = None
    mode: Literal["profile", "eda", "quality_score", "drift", "frequencies"] = Field(
        "profile", description="'profile' (default): the original per-column profile. 'eda': correlation "
                                 "(Pearson+Spearman), null co-occurrence, outliers (IQR+z-score), and encoding "
                                 "suggestions, plus the quality score. 'quality_score': just the 0-100 score and its "
                                 "components. 'drift': compare numeric-column distributions against `other_dataset` "
                                 "(KS test, PSI, Wasserstein distance, mean/sd shift). 'frequencies': exact counts "
                                 "for column in the selected saved version, including NULL, paged by offset/limit. "
                                 "Values are full DuckDB VARCHAR strings, not original binary values; percent uses all rows.")
    column: Optional[str] = Field(None, description="mode='frequencies': exact column name.")
    offset: int = Field(0, ge=0, description="mode='frequencies': group offset in count-descending, value-ascending order.")
    limit: int = Field(50, ge=1, le=1000, description="mode='frequencies': groups per page, using the existing preview page range.")
    other_dataset: Optional[str] = Field(None, description="mode='drift' only: the dataset (or slice, as its own "
                                          "dataset) to compare distributions against.")
    columns: Optional[list[str]] = Field(None, description="mode='drift' only: restrict to these shared columns.")


class TermsArgs(BaseModel):
    action: Literal["terms", "catalog"] = Field("terms", description=(
        "terms (default): the ratified terms that apply. catalog: the datasets as a catalog source for the central "
        "memory (one table per dataset, columns and inferred types, never values) with the declaration its catalog "
        "accepts; nothing is sent to the central memory."))
    export: bool = Field(False, description="action='catalog' only: (re)write the schema-only SQLite file and the "
                                            "declaration under <data-dir>/knowledge/ so the catalog can read them.")
    dataset: Optional[str] = Field(None, description="Dataset whose columns are matched against the ratified terms "
                                                       "(with the joins and metrics that apply). Not together with term.")
    term: Optional[str] = Field(None, min_length=1, max_length=200, description=(
        "A business term or word (any language the terms carry): the matching ratified terms and the local datasets "
        "and columns where each appears. Looked up by meaning when no name matches."))
    limit: int = Field(50, ge=1, le=200, description="Terms returned, at most.")


class PreviewArgs(BaseModel):
    dataset: str
    version: Optional[int] = None
    limit: int = Field(50, ge=1, le=1000)


class CompareVersionsArgs(BaseModel):
    dataset: str
    version_a: int = Field(0, ge=0, description="Version A, default original import (0).")
    version_b: Optional[int] = Field(None, ge=0, description="Version B, default current version.")


class CompareRowsArgs(CompareVersionsArgs):
    columns: Optional[list[str]] = Field(None, description="Same-name, same-type columns to compare; omitted means all eligible columns. An empty list compares none.")
    offset_a: int = Field(0, ge=0, description="Page offset for rows only in A.")
    offset_b: int = Field(0, ge=0, description="Page offset for rows only in B.")
    limit: int = Field(50, ge=1, le=1000, description="Rows per page, using the existing dataset preview range.")


class TransformArgs(BaseModel):
    dataset: Optional[str] = Field(None, description="Required for a transform. With op='help', optionally name a dataset to include its current column names/types, version, and row count (no cell values).")
    op: str = Field(..., description="filter/select/drop/rename/cast/fill_null/drop_duplicates/derive/split_column/"
                                        "text/replace/bin/date_parts/group/pivot/unpivot/join/union/sort/sample/window/sql. "
                                        "Use op='help' with help_for='<operation>' for its exact read-only contract, or omit help_for for the full catalog.")
    help_for: Optional[str] = Field(None, description="With op='help', filter the read-only contract lookup to one transform operation. Add dataset when choosing fields so its current schema is included.")
    params: dict[str, Any] = Field(default_factory=dict, description="Operation-specific JSON object; use op='help' to look up its exact fields and nested shapes.")
    preview: bool = Field(True, description="true: show the effect without applying; false: apply and create a new version.")


class JoinKeyPair(BaseModel):
    left: str = Field(..., min_length=1, description="Exact column name in the left dataset.")
    right: str = Field(..., min_length=1, description="Exact column name in the right dataset.")


class JoinPreviewArgs(BaseModel):
    dataset: str = Field(..., min_length=1, description="Existing left dataset name; reads its current saved version.")
    other_dataset: str = Field(..., min_length=1, description="Existing right dataset name; reads its current saved version.")
    on: list[JoinKeyPair] = Field(..., min_length=1, description="Equality key pairs combined with AND, preserving exact names. NULL does not match NULL.")


class UndoArgs(BaseModel):
    dataset: str
    direction: Literal["undo", "redo"] = "undo"
    steps: int = Field(1, ge=1, le=100)


class RecipeArgs(BaseModel):
    dataset: str
    action: Literal["show", "export", "replay", "edit", "remove", "move"] = Field(
        "show", description="show (each step has its step_id), export as SQL, replay on the refreshed source; or change one step of the "
                            "history, wherever it is: edit (params), remove, or move it (after). The later steps are built again; if one no "
                            "longer works, nothing changes.")
    step: Optional[str] = Field(None, description="edit/remove/move: the step_id, or the step's number.")
    params: Optional[dict[str, Any]] = Field(None, description="action=edit: the parameters to change, e.g. {\"expr\": \"amount * 1.21\"}; null takes one out.")
    after: Optional[str] = Field(None, description="action=move: the step it goes behind; omit for the first place.")


class CellsArgs(BaseModel):
    dataset: str
    cells: list[dict[str, Any]] = Field(default_factory=list, max_length=5000, description=(
        "{row, column, value, reason?}. row: the value of the id column when the table has one, else the row number from 1. Numbers may use a "
        "decimal comma and dates day/month/year; null or an empty text clears the cell."))
    insert: list[dict[str, Any]] = Field(default_factory=list, max_length=5000, description="New rows: {values: {column: value}, after?: row}; without after they go at the end.")
    delete: list[Any] = Field(default_factory=list, max_length=5000, description="Rows to take out.")


class TableOpenArgs(BaseModel):
    uri: Optional[str] = Field(None, max_length=2048, description="The thing that holds the table: hoard://<app>/<type>/<id>.")
    path: Optional[str] = Field(None, max_length=300, description="Which of its tables, when it has several (the answer lists them). Empty: the largest.")
    name: Optional[str] = Field(None, max_length=200, description="Name for the dataset; by default, the thing's title.")
    file: Optional[str] = Field(None, description="The table as a file (CSV, XLSX, JSON, Parquet): used without uri, or when the app cannot be read row by row.")
    title: Optional[str] = Field(None, max_length=200, description="Title of the material, when it comes as a file.")
    origin: Optional[dict[str, Any]] = Field(None, description="{uri, revision} of the thing the file came from; the same as uri.")


class TableReturnArgs(BaseModel):
    dataset: str
    summary: Optional[str] = Field(None, max_length=500, description="What the changes are for, in one sentence.")


class DatasetQuery(BaseModel):
    dataset_id: int = Field(..., strict=True, ge=1)
    name: str
    statement: str


class QueryArgs(BaseModel):
    sql: str | DatasetQuery = Field(
        ..., description="One read-only SQL statement over registered names, or an object with dataset_id, name "
        "and statement to query only that dataset's ingested version as the table 'dataset'.")
    limit: int = Field(200, ge=1, le=5000)


class QualityArgs(BaseModel):
    action: Literal["define", "run", "report", "delete"] = "run"
    dataset: Optional[str] = None
    name: Optional[str] = Field(None, description="Rule name (define).")
    kind: Optional[str] = Field(None, description="not_null/unique/accepted_values/range/regex/row_count/"
                                                     "freshness/referential/custom_sql (define).")
    params: dict[str, Any] = Field(default_factory=dict, description="Every rule kind names the column(s) it "
                                     "checks with 'columns' (canonical: a single name or a list) — 'column' is "
                                     "accepted the same way as an alias, so unique's {\"columns\": [\"a\", \"b\"]} "
                                     "and not_null's {\"column\": \"a\"} both work regardless of which key is used.")
    rule_id: Optional[int] = Field(None, description="Run one rule, or delete it.")


class ChartArgs(BaseModel):
    action: Literal["create", "get"] = Field("create", description="create saves a new chart; get reads an existing chart without creating one.")
    chart_id: Optional[int] = Field(None, description="Saved chart ID for action=get.")
    dataset: Optional[str] = Field(None, description="Required for action=create.")
    kind: Optional[str] = Field(None, description="Required for create: bar/grouped_bar/stacked_bar/line/area/scatter/histogram/box/heatmap/pie/donut")
    x: Optional[str] = None
    y: Optional[str] = None
    agg: str = Field("sum", description="sum/avg/count/min/max/median")
    color: Optional[str] = Field(None, description="series/group column, or the value column for heatmap.")
    filter: Optional[str] = Field(None, description="A SQL WHERE fragment.")
    title: str = ""
    name: Optional[str] = None
    image: bool = Field(False, description="true also returns a base64 PNG; keep false unless an image was asked for.")
    lang: str = Field("en", description="action=get: PNG number locale (es or en). Reads the dataset's current version, not historical pixels.")


class DashboardArgs(BaseModel):
    action: Literal["create", "add", "list", "get",
                     "semantic_get", "semantic_put", "semantic_suggest",
                     "code_list", "code_get", "code_put", "code_validate", "code_render", "code_export",
                     "apply_action", "undo", "redo", "history", "action_schemas"] = Field(
        "list", description="Item-based dashboards (original): create/add/list/get. Typed reversible edits: "
                              "'apply_action' (one `change` object: add_item/remove_item/move_item/update_item/set_name/"
                              "set_filter/set_layout; see 'action_schemas' for the JSON schemas), 'undo'/'redo' (step "
                              "through the dashboard's action log), 'history' (the log, its initial state, can_undo/can_redo). "
                              "Dashboards as code: "
                              "'semantic_get'/'semantic_put' (read/write the semantic layer YAML; put also "
                              "validates), 'semantic_suggest' (propose a semantic model from a dataset's columns), "
                              "'code_list'/'code_get' (list/read a code dashboard YAML), 'code_put' (save one, "
                              "returns validation issues with a hint per issue — fix and retry), 'code_validate' "
                              "(check a dashboard's YAML, or `text` before saving it, without saving), "
                              "'code_render' (run it and return each widget's data/SQL/errors), 'code_export' "
                              "(best-effort copy into an item-based dashboard so the plain Dashboards page can "
                              "show it too).")
    dashboard_id: Optional[int] = None
    name: Optional[str] = None
    item: Optional[dict[str, Any]] = Field(None, description='{"type":"chart","chart_id":N} or {"type":"kpi","dataset":...,"expr":"AVG(x)","label":...}')
    items: Optional[list[dict[str, Any]]] = None
    filter: Optional[dict[str, Any]] = None
    change: Optional[dict[str, Any]] = Field(None, description='apply_action: the typed action, e.g. {"type":"move_item",'
                                              '"item_id":"i2","to_index":0} or {"type":"update_item","item_id":"i1",'
                                              '"set":{"expr":"AVG(x)"}} (ids come from get/history; schemas from action_schemas).')
    limit: Optional[int] = Field(None, ge=1, le=500, description="history: how many of the latest actions to return.")
    slug: Optional[str] = Field(None, description="code_get/code_put/code_validate/code_render/code_export: the "
                                  "code dashboard's slug (from code_list). Omit on code_put to create a new one "
                                  "from `name`.")
    text: Optional[str] = Field(None, description="semantic_put: the semantic layer YAML. code_put/code_validate: "
                                  "the dashboard YAML.")
    dataset: Optional[str] = Field(None, description="semantic_suggest: the dataset to propose a semantic model for.")
    filters: Optional[dict[str, Any]] = Field(None, description="code_render/code_export: filter values keyed by "
                                                "the dashboard's declared filter names (defaults are used for the rest).")


class ModelTrainArgs(BaseModel):
    action: Literal["train", "list", "backends", "registry", "evaluate", "tune", "explain", "optimize",
                     "pareto", "compare", "report"] = Field(
        "train", description="'train': fit a model. 'list': the original quick-model list. 'backends': list Lab "
                               "registry backends (and whether optional ones like xgboost/lightgbm are installed). "
                               "'registry': list/get/delete a saved Lab model (see registry_action). 'evaluate': "
                               "diagnostics for a saved model on an eval dataset (or in-sample). 'tune': "
                               "hyperparameter search, saves the tuned model. 'explain': global + per-row feature "
                               "importance. 'optimize': suggest input values that maximize/minimize the target. "
                               "'pareto': non-dominated front across 2-3 models' predictions. 'compare': curve/series "
                               "comparison (with x/y/group), or model_ids to compare saved models' metrics side by "
                               "side. 'report': render a PDF report (profile + quality + model + diagnostics); "
                               "with only model_id it covers the dataset the model was trained on.")
    dataset: Optional[str] = None
    target: Optional[str] = None
    features: Optional[list[str]] = None
    task: Optional[Literal["regression", "classification"]] = None
    algorithm: Optional[str] = Field(None, description="train (lab=false): linear/logistic/random_forest/"
                                       "gradient_boosting. train (lab=true) / tune: any Lab registry backend — see "
                                       "action='backends' (ridge/random_forest/gradient_boosting/extra_trees/knn/"
                                       "mlp/gaussian_process/linear/logistic, plus xgboost/lightgbm if installed).")
    lab: bool = Field(False, description="action='train' only: true trains through the Lab registry (more "
                                           "backends, and — unlike the original path — saves the model artifact so "
                                           "it can later be evaluate/tune/explain/optimize'd); false (default) keeps "
                                           "the original data_model behaviour completely unchanged.")
    test_size: float = Field(0.2, gt=0, lt=0.9)
    seed: int = 42
    write_to: Literal["new_dataset", "new_version", "none"] = Field(
        "new_dataset", description="'new_dataset' (default) puts predictions in their own new dataset "
                                     "(source untouched); 'new_version' adds a predicted_<target> column to a new "
                                     "version of the source itself (never changes an existing column's type); "
                                     "'none' skips writing them anywhere. optimize/pareto also accept 'new_dataset'/"
                                     "'none' for their suggested points / Pareto front.")
    name: Optional[str] = None
    model_id: Optional[int] = Field(None, description="registry get/delete, evaluate, explain, optimize, report: "
                                      "the saved Lab model to act on.")
    model_ids: Optional[list[int]] = Field(None, description="compare (registry side-by-side) / pareto: several "
                                             "saved Lab models at once.")
    eval_dataset: Optional[str] = Field(None, description="evaluate/report: dataset to score against; default is "
                                          "the model's own training dataset (an in-sample check, clearly labeled).")
    date_col: Optional[str] = Field(None, description="evaluate: rolling-mean bias-over-time by this date column.")
    group_col: Optional[str] = Field(None, description="evaluate: error broken down by this categorical column.")
    x: Optional[str] = Field(None, description="compare (curve comparison): the series' x column.")
    y: Optional[str] = Field(None, description="compare (curve comparison): the series' y column.")
    group: Optional[str] = Field(None, description="compare (curve comparison): optional grouping column.")
    row_index: Optional[int] = Field(None, description="explain: also explain this one row individually.")
    registry_action: Optional[Literal["list", "get", "delete"]] = Field(
        None, description="action='registry': which operation; default 'list'.")
    params: dict[str, Any] = Field(default_factory=dict, description=(
        "Action-specific extras. tune: backend goes in `algorithm`; params={param_space, n_trials, timeout, cv}. "
        "explain: {sample_size, seed}. optimize: {direction, bounds, fixed, integer_features, categorical_features, "
        "constraints, acquisition, n_candidates, batch_size}. pareto: {directions (required, one per model_id), "
        "bounds, fixed, n_candidates}. report: {optimize: true/false, optimize_params}."))


class ClusterArgs(BaseModel):
    dataset: str
    features: list[str] = Field(..., min_length=1)
    k: Optional[int] = Field(None, ge=2, le=20)
    seed: int = 42
    write_to: Literal["new_dataset", "new_version", "none"] = Field(
        "new_dataset", description="'new_dataset' (default) puts cluster labels in their own new dataset (source "
                                     "untouched); 'new_version' adds a cluster column to a new version of the "
                                     "source itself; 'none' skips writing them anywhere.")
    name: Optional[str] = None


class ForecastArgs(BaseModel):
    dataset: str
    date_col: str
    value_col: str
    horizon: int = Field(12, ge=1, le=365)
    seasonal_period: Optional[int] = Field(None, ge=2, le=366)
    name: Optional[str] = None
    write_to: Literal["new_dataset", "none"] = Field(
        "new_dataset", description="'new_dataset' (default) puts the forecast in its own new dataset; 'none' "
                                     "skips writing it anywhere. The forecast has different rows than the source, "
                                     "so there's no 'new_version' option.")
    freq: Literal["auto", "day", "week", "month", "quarter"] = Field(
        "auto", description="Calendar grain to resample the series onto before forecasting. 'auto' (default) "
                              "picks by how far the dates span and how densely they fill that span, so irregular "
                              "daily transactions with gaps aggregate to a coarser, fully-regular series (summing "
                              "values per period, 0 for an empty one) instead of tripping up Holt-Winters.")


class WorkbookUpdateArgs(BaseModel):
    dataset: str
    version: Optional[int] = Field(None, ge=0)


class SheetArgs(BaseModel):
    dataset: str
    version: Optional[int] = Field(None, ge=0, description="Dataset version for this sheet; defaults to its current version.")
    sheet_name: Optional[str] = Field(None, description="Sheet name, up to 31 characters without [ ] : * ? / and backslash; defaults to the dataset name.")
    totals: bool = Field(False, description="Add a last row marked 'Totals' with the sum of every numeric column.")


class ExportArgs(BaseModel):
    dataset: str
    format: Literal["csv", "xlsx", "parquet", "json"] = "csv"
    path: Optional[str] = Field(None, description="Absolute output file or existing directory, or a filename relative to exports.")
    mode: Literal["flat", "preserve_workbook", "inventory", "sheets"] = Field(
        "flat", description="'flat' makes the usual single-table export. 'inventory' reads the linked workbook snapshot. 'preserve_workbook' is .xlsx-only: patch the selected imported sheet's tabular cells in a copy of its original workbook, preserving untouched package parts. 'sheets' is .xlsx-only: write a new workbook with one sheet per dataset (this one first, then extra_sheets).")
    version: Optional[int] = Field(None, ge=0, description="Dataset version to export; defaults to the current version.")
    workbook_updates: Optional[list[WorkbookUpdateArgs]] = Field(None, description="Additional dataset/version pairs from the same source workbook; all selected sheets are preflighted and written into the same .xlsx copy.")
    sheet_name: Optional[str] = Field(None, description="mode='sheets': name of this dataset's sheet; defaults to the dataset name.")
    totals: bool = Field(False, description="mode='sheets': add a last row marked 'Totals' with the sum of every numeric column of this dataset's sheet.")
    extra_sheets: Optional[list[SheetArgs]] = Field(None, description="mode='sheets': more datasets (and versions), one sheet each, after this dataset's sheet.")
    lang: Optional[str] = Field(None, description="es or en: language of the totals row label and of the error messages. Omitted: the totals label follows the app language and messages are in English.")


class ExportUndoArgs(BaseModel):
    token: str = Field(..., description="Token returned by data_export.")


class HandoffArgs(BaseModel):
    chart_id: Optional[int] = Field(None, description="A saved chart (data_chart): its figures, as the chart shows them.")
    dataset: Optional[str] = Field(None, description="A dataset: a table of its current version (instead of chart_id).")
    columns: Optional[list[str]] = Field(None, description="Columns of the table, in order; all when omitted.")
    filter: Optional[str] = Field(None, description="A SQL WHERE fragment for the table rows.")
    limit: int = Field(500, ge=1, le=handoff.MAX_ROWS)
    title: str = ""


class LogArgs(BaseModel):
    q: Optional[str] = Field(None, description="Free text, or an id like 'N-000123'.")
    source: Optional[Literal["ui", "agent"]] = None
    dataset: Optional[str] = None
    limit: int = Field(50, ge=1, le=200)


class AskArgs(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    datasets: Optional[list[str]] = Field(None, description="Restrict to these datasets; default is every registered one.")


def _run_ingest(s: Services, a: IngestArgs) -> dict:
    if a.action == "delete":
        if not a.name:
            raise ValueError("name is required for action=delete")
        return s.dataset_delete(a.name, a.force, source="agent")
    if a.kind == "hoard":
        return s.ingest_hoard(a.app, a.tool, a.args, a.list_path, a.name, a.preset, a.options, source="agent")
    if a.kind == "file":
        if not a.path:
            raise ValueError("path is required for kind=file")
        return s.ingest_file(a.path, a.name, a.options, source="agent")
    if a.kind == "folder":
        if not a.path:
            raise ValueError("path is required for kind=folder")
        return s.ingest_folder(a.path, a.name, a.glob, source="agent")
    if a.kind == "url":
        if not a.url:
            raise ValueError("url is required for kind=url")
        return s.ingest_url(a.url, a.name, a.fmt, a.options, source="agent")
    if not a.text:
        raise ValueError("text is required for kind=paste")
    if not a.name:
        raise ValueError("name is required for kind=paste")
    return s.ingest_text(a.text, a.name, a.fmt, a.options, source="agent")


def _run_refresh(s: Services, a: RefreshArgs) -> dict:
    return s.refresh(a.dataset, source="agent", check_quality=a.check_quality)


def _run_list(s: Services, _: Empty) -> dict:
    return s.list_datasets()


def _run_profile(s: Services, a: ProfileArgs) -> dict:
    if a.mode == "frequencies":
        if a.column is None:
            raise ValueError("mode='frequencies' needs column")
        return s.column_frequencies(a.dataset, a.column, a.version, a.offset, a.limit)
    if a.mode == "profile":
        return {**s.profile(a.dataset, a.version), "ontology": s.ontology_for(a.dataset, a.version)}
    if a.mode == "eda":
        return {**s.lab_eda_profile(a.dataset, source="agent"), "ontology": s.ontology_for(a.dataset)}
    if a.mode == "quality_score":
        return s.lab_quality_score(a.dataset, source="agent")
    if a.mode == "drift":
        if not a.other_dataset:
            raise ValueError("mode='drift' needs other_dataset")
        return s.lab_drift(a.dataset, a.other_dataset, a.columns, source="agent")
    raise ValueError(f"unknown mode: {a.mode}")


class RevisionChangesArgs(BaseModel):
    dataset: str
    revision_id: int
    offset: int = 0


def _run_revision_changes(s: Services, a: RevisionChangesArgs) -> dict:
    from .revision_changes import changes

    return changes(s, a.dataset, a.revision_id, a.offset)


class DeliveryReceiptArgs(BaseModel):
    request_id: str


class DerivativesArgs(BaseModel):
    dataset: Optional[str] = Field(None, description="dataset name")
    sources: list[str] = Field(default_factory=list, description="or family addresses: hoard://nightingale/dataset/ID, "
                                                                 "or the registered file the dataset was received from")


def _run_derivatives(s: Services, a: DerivativesArgs) -> dict:
    from .derivatives import derivatives

    return derivatives(s, a.sources, a.dataset)


class FigureArgs(BaseModel):
    action: Literal["publish", "list", "get", "rows", "publish_memory", "refresh"] = "list"
    chart_id: Optional[int] = None
    figure_id: Optional[str] = None
    offset: int = 0
    as_saved: bool = Field(False, description="publish: use the rows the dataset had when the chart was saved, for older charts")
    update_chapters: bool = Field(False, description="refresh: also put the new figure in the Writer chapters that hold the earlier one, keeping what the author changed there")


def _run_figure(s: Services, a: FigureArgs) -> dict:
    from . import figures

    if a.action == "publish":
        return figures.publish(s, a.chart_id, a.as_saved)
    if a.action == "publish_memory":
        return figures.publish_memory(s, a.figure_id)
    if a.action == "list":
        return figures.list_figures(s)
    if a.action == "rows":
        return figures.rows(s, a.figure_id, a.offset)
    from . import derivatives

    if a.action == "refresh":
        fresh = derivatives.refresh(s, a.figure_id)
        return {**fresh, "chapters": figure_delivery.renew(s, fresh["id"])["chapters"]} if a.update_chapters else fresh
    figure = figures.stored(s, a.figure_id)
    return {**figures.present(figure), "status": derivatives.figure_status(s, figure)}


class PublishDatasetArgs(BaseModel):
    dataset: str
    version: Optional[int] = Field(None, description="Saved dataset version. Defaults to the current version.")


class OpenArgs(BaseModel):
    uri: str = Field(..., min_length=1, max_length=2048, description="A hoard://nightingale/ family address.")
    locator: Optional[str] = Field(None, max_length=512, description="Optional item locator.")


def _run_open(s: Services, a: OpenArgs) -> dict:
    try:
        resolved = open_uri.resolve(s, a.uri, a.locator)
    except open_uri.OpenError as error:
        return error.to_dict()
    return {**resolved, "address": "/data/#/open?" + open_uri.encode_address(a.uri, a.locator)}


def _run_terms(s: Services, a: TermsArgs) -> dict:
    if a.action == "catalog":
        if a.dataset is not None or a.term is not None:
            raise ValueError("action='catalog' covers every dataset: leave dataset and term out")
        return s.knowledge_catalog(a.export)
    if a.export:
        raise ValueError("export applies to action='catalog' only")
    return s.data_terms(a.dataset, a.term, a.limit)


def _run_preview(s: Services, a: PreviewArgs) -> dict:
    return s.preview(a.dataset, a.version, a.limit)


def _run_transform(s: Services, a: TransformArgs) -> dict:
    if a.op == "help":
        if a.params:
            raise ValueError("op='help' uses help_for and does not accept transform params")
        return s.transform_operations(a.help_for, a.dataset)
    if a.help_for is not None:
        raise ValueError("help_for is only valid with op='help'")
    if not a.dataset:
        raise ValueError("dataset is required for a transform; omit it only with op='help'")
    if a.preview:
        return s.transform_preview(a.dataset, a.op, a.params)
    return s.transform_apply(a.dataset, a.op, a.params, source="agent")


def _run_undo(s: Services, a: UndoArgs) -> dict:
    if a.direction == "redo":
        return s.redo(a.dataset, a.steps, source="agent")
    return s.undo(a.dataset, a.steps, source="agent")


def _run_recipe(s: Services, a: RecipeArgs) -> dict:
    if a.action not in ("edit", "remove", "move"):
        return s.recipe(a.dataset, a.action)
    if not a.step:
        raise ValueError("say which step: its step_id or its number (data_recipe action=show)")
    params = None
    if a.action == "edit":
        steps = recipes.steps_of(s, s._dataset_row(a.dataset))
        now = next((x["params"] for x in steps if a.step in (x["id"], str(x["version"]))), {})
        params = {k: v for k, v in {**now, **(a.params or {})}.items() if v is not None}
    out = recipes.change_step(s, a.dataset, a.step, a.action, params=params, after=a.after, source="agent")
    out.pop("previous", None)
    return out


def _run_cells(s: Services, a: CellsArgs) -> dict:
    if not (a.cells or a.insert or a.delete):
        raise ValueError("give cells, insert or delete")
    out = recipes.edit_cells(s, a.dataset, a.cells, a.insert, a.delete, source="agent")
    out.pop("previous", None)
    return out


def _run_table_open(s: Services, a: TableOpenArgs) -> dict:
    uri = a.uri or (a.origin or {}).get("uri") or ""
    return tables.open_table(s, uri, a.path or "", a.name or "", a.file or "", a.title or "", source="agent")


def _run_query(s: Services, a: QueryArgs) -> dict:
    if isinstance(a.sql, DatasetQuery):
        return s.query_ingested(a.sql.dataset_id, a.sql.name, a.sql.statement, a.limit)
    return s.query(a.sql, a.limit, source="agent")


def _run_quality(s: Services, a: QualityArgs) -> dict:
    if a.action == "define":
        if not (a.dataset and a.name and a.kind):
            raise ValueError("define needs dataset, name and kind")
        result = s.quality_define(a.dataset, a.name, a.kind, a.params, source="agent")
        return {**result, "undo": {"tool": "data_quality", "arguments": {"action": "delete", "rule_id": result["rule_id"]}}}
    if a.action == "run":
        if not a.dataset:
            raise ValueError("run needs dataset")
        return s.quality_run(a.dataset, a.rule_id, source="agent")
    if a.action == "report":
        if not a.dataset:
            raise ValueError("report needs dataset")
        return s.quality_report(a.dataset)
    if a.action == "delete":
        if not a.rule_id:
            raise ValueError("delete needs rule_id")
        return s.quality_delete(a.rule_id, source="agent")
    raise ValueError(f"unknown action: {a.action}")


def _run_chart(s: Services, a: ChartArgs) -> dict:
    if a.action == "get":
        if a.chart_id is None:
            raise ValueError("get needs chart_id")
        return s.chart_get(a.chart_id, a.image, lang=a.lang)
    if not a.dataset or not a.kind:
        raise ValueError("create needs dataset and kind")
    return s.chart_create(a.dataset, a.kind, a.x, a.y, a.agg, a.color, a.filter, a.title, a.name, a.image, source="agent")


def _run_dashboard(s: Services, a: DashboardArgs) -> dict:  # noqa: C901 - one dispatcher keeps the 18-tool cap
    if a.action == "create":
        if not a.name:
            raise ValueError("create needs name")
        return s.dashboard_create(a.name, a.items, a.filter, source="agent")
    if a.action == "add":
        if not (a.dashboard_id and a.item):
            raise ValueError("add needs dashboard_id and item")
        return s.dashboard_add(a.dashboard_id, a.item, source="agent")
    if a.action == "get":
        if not a.dashboard_id:
            raise ValueError("get needs dashboard_id")
        return s.dashboard_get(a.dashboard_id)
    if a.action in ("apply_action", "undo", "redo", "history"):
        if not a.dashboard_id:
            raise ValueError(f"{a.action} needs dashboard_id")
        if a.action == "apply_action":
            if not a.change:
                raise ValueError("apply_action needs `change` (call action_schemas for the shapes)")
            return s.dashboard_apply(a.dashboard_id, a.change, source="agent")
        if a.action == "undo":
            return s.dashboard_undo(a.dashboard_id, source="agent")
        if a.action == "redo":
            return s.dashboard_redo(a.dashboard_id, source="agent")
        return s.dashboard_history(a.dashboard_id, a.limit or 100)
    if a.action == "action_schemas":
        return s.dashboard_action_schemas()
    if a.action == "semantic_get":
        return s.dac_semantic_get()
    if a.action == "semantic_put":
        if not a.text:
            raise ValueError("semantic_put needs text")
        return s.dac_semantic_put(a.text, source="agent")
    if a.action == "semantic_suggest":
        if not a.dataset:
            raise ValueError("semantic_suggest needs dataset")
        return s.dac_semantic_suggest(a.dataset, source="agent")
    if a.action == "code_list":
        return s.dac_list()
    if a.action == "code_get":
        if not a.slug:
            raise ValueError("code_get needs slug")
        return s.dac_get(a.slug)
    if a.action == "code_put":
        if not a.text:
            raise ValueError("code_put needs text")
        return s.dac_put(a.text, a.slug, source="agent")
    if a.action == "code_validate":
        return s.dac_validate(a.slug, a.text)
    if a.action == "code_render":
        if not a.slug:
            raise ValueError("code_render needs slug")
        return s.dac_render(a.slug, a.filters)
    if a.action == "code_export":
        if not a.slug:
            raise ValueError("code_export needs slug")
        return s.dac_export(a.slug, a.filters, source="agent")
    return s.dashboard_list()


def _run_model(s: Services, a: ModelTrainArgs) -> dict:  # noqa: C901 - one dispatcher keeps the 18-tool cap
    if a.action == "list":
        return s.model_list(a.dataset)
    if a.action == "backends":
        return s.lab_backends(a.task)
    if a.action == "registry":
        sub = a.registry_action or "list"
        if sub == "list":
            return s.lab_registry_list(a.dataset)
        if sub == "get":
            if not a.model_id:
                raise ValueError("registry_action='get' needs model_id")
            return s.lab_registry_get(a.model_id)
        if sub == "delete":
            if not a.model_id:
                raise ValueError("registry_action='delete' needs model_id")
            return s.lab_registry_delete(a.model_id, source="agent")
        raise ValueError(f"unknown registry_action: {sub}")
    if a.action == "compare":
        if a.model_ids:
            return s.lab_registry_compare(a.model_ids)
        if not (a.dataset and a.x and a.y):
            raise ValueError("compare needs either model_ids (registry comparison) or dataset/x/y (curve comparison)")
        return s.lab_compare_curves(a.dataset, a.x, a.y, a.group, source="agent")
    if a.action == "evaluate":
        if not a.model_id:
            raise ValueError("evaluate needs model_id")
        return s.lab_model_evaluate(a.model_id, a.eval_dataset, a.date_col, a.group_col, source="agent")
    if a.action == "tune":
        if not (a.dataset and a.target):
            raise ValueError("tune needs dataset and target")
        p = a.params
        return s.lab_model_tune(a.dataset, a.target, a.features, a.task, a.algorithm or "random_forest",
                                 p.get("param_space"), int(p.get("n_trials", 20)), p.get("timeout"),
                                 int(p.get("cv", 5)), a.seed, a.test_size, a.name, source="agent")
    if a.action == "explain":
        if not a.model_id:
            raise ValueError("explain needs model_id")
        p = a.params
        return s.lab_model_explain(a.model_id, a.dataset, int(p.get("sample_size", 200)), a.row_index,
                                    int(p.get("seed", a.seed)), source="agent")
    if a.action == "optimize":
        if not a.model_id:
            raise ValueError("optimize needs model_id")
        p = a.params
        return s.lab_model_optimize(a.model_id, p.get("direction", "maximize"), p.get("bounds"), p.get("fixed"),
                                     p.get("integer_features"), p.get("categorical_features"), p.get("constraints"),
                                     p.get("acquisition", "ei"), int(p.get("n_candidates", 3000)),
                                     int(p.get("batch_size", 5)), a.seed, p.get("write_to", a.write_to),
                                     source="agent")
    if a.action == "pareto":
        if not a.model_ids:
            raise ValueError("pareto needs model_ids")
        p = a.params
        directions = p.get("directions")
        if not directions:
            raise ValueError("pareto needs params.directions (one 'maximize'/'minimize' per model_id)")
        return s.lab_pareto(a.model_ids, directions, p.get("bounds"), p.get("fixed"),
                             int(p.get("n_candidates", 1000)), a.seed, p.get("write_to", a.write_to), source="agent")
    if a.action == "report":
        dataset = a.dataset
        if not dataset and a.model_id:
            # A report about a model defaults to the dataset it was trained on.
            dataset = str(s.lab_registry_get(a.model_id)["dataset_id"])
        if not dataset:
            raise ValueError("report needs dataset or model_id")
        p = a.params
        return s.lab_report(dataset, a.model_id, a.eval_dataset, bool(p.get("optimize")),
                             p.get("optimize_params"), source="agent")
    # action == "train"
    if not (a.dataset and a.target):
        raise ValueError("train needs dataset and target")
    if a.lab:
        return s.lab_model_train(a.dataset, a.target, a.features, a.task, a.algorithm or "random_forest",
                                  a.test_size, a.seed, a.write_to, a.name, source="agent")
    return s.model_train(a.dataset, a.target, a.features, a.task, a.algorithm, a.test_size, a.seed,
                          a.write_to, a.name, source="agent")


def _run_cluster(s: Services, a: ClusterArgs) -> dict:
    return s.model_cluster(a.dataset, a.features, a.k, a.seed, a.write_to, a.name, source="agent")


def _run_forecast(s: Services, a: ForecastArgs) -> dict:
    return s.model_forecast(a.dataset, a.date_col, a.value_col, a.horizon, a.seasonal_period, a.name,
                             a.write_to, source="agent", freq=a.freq)


def _run_export(s: Services, a: ExportArgs) -> dict:
    updates = [item.model_dump(exclude_none=True) for item in a.workbook_updates] if a.workbook_updates is not None else None
    extra = [item.model_dump(exclude_none=True) for item in a.extra_sheets] if a.extra_sheets is not None else None
    return s.export(a.dataset, a.format, a.path, source="agent", mode=a.mode, version=a.version,
                    workbook_updates=updates, sheet_name=a.sheet_name, totals=a.totals, extra_sheets=extra)


def _run_handoff(s: Services, a: HandoffArgs) -> dict:
    name = a.dataset if a.dataset else None
    return s._log("handoff", "agent", name, a.model_dump(exclude_none=True),
                  lambda: handoff.build(s, a.chart_id, a.dataset, a.columns, a.filter, a.limit, a.title))


def _run_log(s: Services, a: LogArgs) -> dict:
    return s.log_search(a.q, a.source, a.dataset, a.limit)


def _run_ask(s: Services, a: AskArgs):
    return s.ask(a.question, a.datasets, source="agent")


class WorkbookArgs(BaseModel):
    action: Literal["compile", "list", "get", "evaluate", "check", "verify", "trace", "export", "delete",
                    "sensitivity", "scenarios", "units"] = Field(
        "list", description="compile a .xlsx/.xlsm (path); list/get compiled workbooks; evaluate with new parameter "
        "values (inputs); check = recompute and compare every formula with the value Excel saved; verify = new seeded "
        "cases recalculated by Excel (COM) or LibreOffice and compared result by result; trace a result back to its "
        "parameters (cell); export a standalone Python module; delete; sensitivity = rank the numeric parameters by how much "
        "they move an output (tornado); scenarios = named sets of parameter values saved with the workbook (op); "
        "units = declare units of input cells and get the inferred unit of every formula plus unit errors.")
    path: Optional[str] = Field(None, description="compile: workbook path (absolute, or relative to the data folder)")
    name: Optional[str] = Field(None, description="compile: display name")
    workbook_id: Optional[str] = Field(None, description="id returned by compile/list")
    inputs: Optional[dict[str, Any]] = Field(None, description="evaluate: {cell address like 'Hoja!B3', label or defined name: value}. "
                                             "Errors as {\"error\": \"#N/A\"}; dates as Excel serial numbers.")
    as_of: Optional[str] = Field(None, description="evaluate: ISO date-time used by TODAY()/NOW()")
    cell: Optional[str] = Field(None, description="trace: cell address or label")
    engine: Optional[Literal["excel", "libreoffice"]] = Field(None, description="verify: reference engine (default: Excel if installed)")
    cases: Optional[list[dict[str, Any]]] = Field(None, description="verify: explicit cases ({address: value}); default seeded random cases")
    n: int = Field(12, ge=1, le=200, description="verify: number of generated cases")
    seed: int = Field(7, description="verify: seed of the generated cases")
    output: Optional[str] = Field(None, description="sensitivity: result cell address or label (default: every labelled result)")
    delta: float = Field(0.1, gt=0, description="sensitivity: relative change applied to each parameter, 0.1 = ±10%")
    steps: Optional[dict[str, float]] = Field(None, description="sensitivity: absolute step per parameter {cell or label: step}; "
                                              "overrides delta for that parameter")
    op: Literal["list", "save", "delete", "compare"] = Field("list", description="scenarios: list, save (scenario + inputs), "
                                                             "delete (scenario), compare (scenario_names, default all)")
    scenario: Optional[str] = Field(None, description="scenarios save/delete: scenario name (inputs = its parameter values)")
    scenario_names: Optional[list[str]] = Field(None, description="scenarios compare: which scenarios (default all)")
    note: Optional[str] = Field(None, description="scenarios save: free text")
    units: Optional[dict[str, Optional[str]]] = Field(None, description="units: {input cell or label: unit, e.g. 'EUR/h', 'h', 'm', '%'}; "
                                                      "null removes. Omit to only report. Currency symbols €/$ are read from number formats.")
    format: Literal["python", "app"] = Field("python", description="export: python is the existing calculation module; app is one self-contained Python web calculator with forms, fonts and results, standard library only")


def _run_workbook(s: Services, a: WorkbookArgs) -> dict:
    from .sheets.store import WorkbookStore
    st = WorkbookStore(s.config.data_dir)

    def need() -> str:
        if not a.workbook_id:
            raise ValueError("workbook_id is required")
        return a.workbook_id

    if a.action == "compile":
        if not a.path:
            raise ValueError("path is required to compile")
        path = st.user_path(s.config.data_dir, a.path)
        r = st.compile(path, a.name, original=str(path))
        r.pop("cached_check", None)
        return r
    if a.action == "list":
        from .sheets.reference import engines
        return {"workbooks": st.list(), "engines": engines()}
    if a.action == "get":
        return st.get(need())
    if a.action == "evaluate":
        return st.evaluate(need(), a.inputs, a.as_of)
    if a.action == "check":
        return st.check(need())
    if a.action == "verify":
        return st.verify(need(), engine=a.engine, cases=a.cases, n=a.n, seed=a.seed)
    if a.action == "trace":
        if not a.cell:
            raise ValueError("cell is required to trace")
        return st.trace(need(), a.cell)
    if a.action == "export":
        return st.export(need(), format=a.format)
    if a.action in ("sensitivity", "scenarios", "units"):
        from .sheets import explain_ops
        return explain_ops.run(s, st, need(), a, source="agent")
    return st.delete(need())


class ReconcilePair(BaseModel):
    left: str
    right: str


class ReconcileArgs(BaseModel):
    action: Literal["suggest", "run"] = Field(
        "suggest", description="suggest = profile both datasets and propose column correspondences and key candidates "
        "with their evidence (nothing applied); run = reconcile on the keys you choose.")
    left: str = Field(..., description="left dataset name")
    right: str = Field(..., description="right dataset name")
    keys: Optional[list[ReconcilePair]] = Field(None, description="run: key column pairs; keys are never guessed")
    compare: Optional[list[ReconcilePair]] = Field(None, description="run: column pairs to compare cell by cell "
                                                   "(default: same-named non-key columns)")
    options: Optional[dict[str, Any]] = Field(None, description="run: trim, case_insensitive, numeric, empty_as_missing "
                                              "(key normalisation, all off by default) and tolerance (numbers)")
    sample: int = Field(10, ge=0, le=200, description="run: example rows per bucket")
    save_as: Optional[str] = Field(None, description="run: save every row with its bucket as a new dataset")


def _run_reconcile(s: Services, a: ReconcileArgs) -> dict:
    from . import reconcile as rec
    if a.action == "suggest":
        return rec.suggest_datasets(s, a.left, a.right, source="agent")
    if not a.keys:
        raise ValueError("keys are required to reconcile; use action='suggest' to see candidates")
    compare = [p.model_dump() for p in a.compare] if a.compare is not None else None
    return rec.reconcile_datasets(s, a.left, a.right, [p.model_dump() for p in a.keys], compare, a.options,
                                  a.sample, a.save_as, source="agent")


class ScenarioArgs(BaseModel):
    action: Literal["save", "list", "get", "delete", "run", "compare", "sweep", "calibrate"] = Field(
        "list", description="save/list/get/delete = stored models by name; run = simulate; compare = named variants "
        "against the base with common random numbers; sweep = one parameter over a list of values; calibrate = "
        "fit a distribution from a dataset column.")
    name: Optional[str] = Field(None, description="saved model name (save/get/delete; run/compare/sweep may use it "
                                "instead of an inline model)")
    model: Optional[dict[str, Any]] = Field(None, description="model JSON: horizon_hours, warmup_hours, replications, "
                                            "seed, arrivals {type: poisson|schedule|empirical, rate|rates|values}, "
                                            "job_types [{name, mix, service_scale}], stations [{name, servers, "
                                            "service {dist: fixed|exponential|uniform|triangular|lognormal|empirical}, "
                                            "shifts, buffer, on_full: lose|block}], costs {server_hour, waiting_hour, "
                                            "lost_job, holding_unit_hour, order, stockout_event}, inventory {station, "
                                            "initial, reorder_point, order_quantity, per_job, lead_time}. Times in "
                                            "hours. An empirical distribution may be {dist:'empirical', dataset, "
                                            "column, unit}.")
    variants: Optional[list[dict[str, Any]]] = Field(None, description="compare: [{name, overrides: {path: value}}], "
                                                     "paths like stations.Packing.servers or arrivals.rate")
    param: Optional[str] = Field(None, description="sweep: override path to vary")
    values: Optional[list[Any]] = Field(None, description="sweep: values for param (max 40)")
    replications: Optional[int] = Field(None, ge=1, le=200)
    seed: Optional[int] = None
    horizon_hours: Optional[float] = Field(None, gt=0, description="run: override the model horizon")
    dataset: Optional[str] = Field(None, description="calibrate: dataset name")
    column: Optional[str] = Field(None, description="calibrate: column")
    kind: Literal["service", "interarrival", "timestamps"] = Field("service", description="calibrate: column holds "
                                                                  "service durations, inter-arrival durations or "
                                                                  "arrival timestamps")
    unit: str = Field("hours", description="calibrate: unit of duration columns (hours, minutes, seconds, days)")
    save_as: Optional[str] = Field(None, description="run/compare/sweep: also save the results as a dataset")


def _run_scenario(s: Services, a: ScenarioArgs) -> dict:
    from . import scenarios as sc
    need = lambda v, what: v if v else (_ for _ in ()).throw(ValueError(f"{what} is required for {a.action}"))  # noqa: E731
    if a.action == "list":
        return sc.list_models(s)
    if a.action == "get":
        return sc.get_model(s, need(a.name, "name"))
    if a.action == "save":
        return sc.save_model(s, need(a.name, "name"), need(a.model, "model"), source="agent")
    if a.action == "delete":
        return sc.delete_model(s, need(a.name, "name"), source="agent")
    if a.action == "run":
        return sc.run_scenario(s, a.name, a.model, a.replications, a.seed, a.horizon_hours, a.save_as, source="agent")
    if a.action == "compare":
        return sc.compare_scenarios(s, a.name, a.model, need(a.variants, "variants"), a.replications, a.seed,
                                    a.save_as, source="agent")
    if a.action == "sweep":
        return sc.sweep_scenario(s, a.name, a.model, need(a.param, "param"), need(a.values, "values"),
                                 a.replications, a.seed, a.save_as, source="agent")
    return sc.calibrate_scenario(s, need(a.dataset, "dataset"), need(a.column, "column"), a.kind, a.unit, source="agent")
class FabQuoteArgs(BaseModel):
    action: Literal["templates", "vulcan", "create", "list", "get", "delete", "set", "options", "scenario_save",
                    "scenario_delete", "compare", "sensitivity", "actual", "actuals", "actual_delete", "export",
                    "calibrate", "toolpath", "inspect"] = Field(
        "list", description="templates = processes with their parameters; vulcan = fetch measurements of a library model "
        "(preview, nothing saved); create = new quote (process + measurements/parameters/rate_card/vulcan_model_id); "
        "list/get/delete = stored quotes by name; set = change base parameters (reports the items that changed and why); "
        "options = volume_only policy; scenario_save/scenario_delete = named assumption variations; compare = scenarios "
        "against the base with diffs; sensitivity = one-at-a-time +-pct on parameters; actual = record what a line item "
        "really cost or took; actuals = actual versus quote per item; actual_delete; export = json, csv or markdown; "
        "calibrate = least-squares fit of rates and yields to several real jobs (jobs, fit, apply), with standard errors, "
        "confidence intervals, error before/after and a leave-one-job-out check; toolpath = read a slicer G-code or a "
        "trajectory file (content, kind, unit; apply=false only previews); inspect = Vulcan's inspection of a model "
        "(vulcan_model_id, target) as structured warnings kept on the quote.")
    name: Optional[str] = Field(None, description="quote name")
    process: Optional[Literal["fdm", "cnc_laser", "concrete"]] = Field(None, description="create: manufacturing process template")
    measurements: Optional[dict[str, Any]] = Field(None, description="create: measured values {parameter: number | "
                                                   "{value, unit}}, e.g. volume_cm3, surface_cm2, part_height_mm, cut_length_mm. "
                                                   "Missing ones stay missing and block the items that need them")
    parameters: Optional[dict[str, Any]] = Field(None, description="create/set: {parameter: number | {value, unit, source, note}}; "
                                                 "source is user, assumed, measured or rate card")
    rate_card: Optional[dict[str, Any]] = Field(None, description="create: rates and prices {parameter: value}; source = rate card")
    vulcan_model_id: Optional[str] = Field(None, description="create/vulcan: id of a Vulcan library model whose measurements "
                                           "are fetched (optional; provenance recorded)")
    vulcan_url: Optional[str] = Field(None, description="Vulcan base URL (default http://127.0.0.1:5186)")
    target: Optional[str] = Field(None, description="vulcan: destination of the inspection report (default fdm-print)")
    volume_only: Optional[Literal["coarse", "block"]] = Field(None, description="create/options: what to do when FDM time can "
                                                              "only be estimated from volume: coarse (labelled estimate) or block")
    currency: Literal["EUR", "USD"] = "EUR"
    spec: Optional[dict[str, Any]] = Field(None, description="create: a complete custom definition instead of a template")
    replace: bool = Field(False, description="create: overwrite an existing quote")
    scenario: Optional[str] = Field(None, description="scenario name (scenario_save/scenario_delete; sensitivity, actuals, export on it)")
    overrides: Optional[dict[str, Any]] = Field(None, description="scenario_save: {parameter: number | {value, unit, source}}")
    description: str = Field("", description="scenario_save: free text")
    scenario_names: Optional[list[str]] = Field(None, description="compare: which scenarios (default all)")
    params: Optional[list[str]] = Field(None, description="sensitivity: parameters to vary (default every numeric one in use)")
    pct: float = Field(10.0, gt=0, lt=100, description="sensitivity: variation in percent")
    item: Optional[str] = Field(None, description="actual: line item or derived quantity id")
    value: Optional[float] = Field(None, description="actual: what it really cost or took")
    unit: Optional[str] = Field(None, description="actual: unit of value (default the item's own)")
    ledger_ref: Optional[str] = Field(None, description="actual: id of the related movement in the books (reference only)")
    note: str = ""
    actual_id: Optional[int] = Field(None, description="actual_delete: record id")
    format: Literal["json", "csv", "markdown"] = "json"
    jobs: Optional[list[dict[str, Any]]] = Field(None, description="calibrate: real jobs, each {label, parameters: {measurement: "
                                                 "value}, actuals: {line item or derived id: real value}}, e.g. "
                                                 "{\"parameters\": {\"volume_cm3\": 40, \"surface_cm2\": 90, \"part_height_mm\": 30}, "
                                                 "\"actuals\": {\"print_time_h\": 2.4, \"machine_time\": 3.1}}")
    fit: Optional[list[str]] = Field(None, description="calibrate: parameters to fit (default the usual rates of the process: "
                                     "speed, machine rate, material price, labour rate)")
    apply: bool = Field(False, description="calibrate: write the fitted values into the quote (source calibrated); toolpath: "
                        "set apply=false to preview only (default true there)")
    level: float = Field(0.95, ge=0.5, le=0.999, description="calibrate: confidence level of the intervals")
    content: Optional[str] = Field(None, description="toolpath: text of a slicer G-code, or a trajectory (CSV x,y[,z] / JSON points)")
    kind: Literal["auto", "gcode", "trajectory"] = Field("auto", description="toolpath: how to read content")
    path_unit: Literal["mm", "cm", "m", "in"] = Field("mm", description="toolpath: unit of a trajectory's coordinates")
    label: str = Field("", description="toolpath: file name or note kept in the provenance")


def _run_fabquote(s: Services, a: FabQuoteArgs) -> dict:
    from . import fabquote as fq
    need = lambda v, what: v if v not in (None, "") else (_ for _ in ()).throw(ValueError(f"{what} is required for {a.action}"))  # noqa: E731
    if a.action == "templates":
        return fq.templates()
    if a.action == "list":
        return fq.list_quotes(s)
    if a.action == "vulcan":
        return fq.fetch_vulcan(need(a.vulcan_model_id, "vulcan_model_id"), a.vulcan_url, a.target or "fdm-print")
    n = lambda: need(a.name, "name")  # noqa: E731
    if a.action == "create":
        vul = {"model_id": a.vulcan_model_id, "base_url": a.vulcan_url, "target": a.target} if a.vulcan_model_id else None
        return fq.create_quote(s, n(), a.process, a.measurements, a.parameters, a.rate_card, vul, a.volume_only,
                               a.currency, a.spec, a.replace, source="agent")
    if a.action == "get":
        return fq.get_quote(s, n())
    if a.action == "delete":
        return fq.delete_quote(s, n(), source="agent")
    if a.action == "set":
        return fq.set_parameters(s, n(), need(a.parameters, "parameters"), source="agent")
    if a.action == "options":
        return fq.set_options(s, n(), need(a.volume_only, "volume_only"), source="agent")
    if a.action == "scenario_save":
        return fq.save_scenario(s, n(), need(a.scenario, "scenario"), need(a.overrides, "overrides"), a.description, source="agent")
    if a.action == "scenario_delete":
        return fq.delete_scenario(s, n(), need(a.scenario, "scenario"), source="agent")
    if a.action == "compare":
        return fq.compare_scenarios(s, n(), a.scenario_names, source="agent")
    if a.action == "sensitivity":
        return fq.run_sensitivity(s, n(), a.params, a.pct, a.scenario, source="agent")
    if a.action == "actual":
        return fq.record_actual(s, n(), need(a.item, "item"), need(a.value, "value"), a.unit, a.ledger_ref, a.note, source="agent")
    if a.action == "actuals":
        return fq.compare_actuals(s, n(), a.scenario)
    if a.action == "actual_delete":
        return fq.delete_actual(s, n(), need(a.actual_id, "actual_id"), source="agent")
    if a.action == "calibrate":
        from . import fabquote_calib as fqc
        return fqc.calibrate_quote(s, n(), need(a.jobs, "jobs"), a.fit, a.apply, a.level, source="agent")
    if a.action == "toolpath":
        from . import fabquote_import as fqi
        return fqi.import_toolpath(s, n(), need(a.content, "content"), a.kind, a.path_unit, a.label,
                                   apply=a.apply if "apply" in a.model_fields_set else True, source="agent")
    if a.action == "inspect":
        from . import fabquote_import as fqi
        return fqi.inspect_quote(s, n(), need(a.vulcan_model_id, "vulcan_model_id"), a.target or "fdm-print", source="agent")
    return fq.export_quote(s, n(), a.format, a.scenario)


class MigrateArgs(BaseModel):
    action: Literal["suggest", "save", "list", "get", "delete", "rehearse", "ddl"] = Field(
        "list", description="suggest = draft a target table from a dataset (a labelled suggestion, not applied); "
        "save/get/delete/list = persisted specs by name; rehearse = dress-rehearsal load into a fresh SQLite file with a full "
        "report; ddl = the target schema as SQL.")
    name: Optional[str] = Field(None, description="spec / migration name (letters, digits, _ and -)")
    spec: Optional[dict[str, Any]] = Field(None, description="inline spec: {name, tables:[{name, source|source_sql, columns:"
                                           "[{name,type,required,expr,kind,source_column}], primary_key, unique, foreign_keys:"
                                           "[{columns,ref_table,ref_columns}]}], checks:{totals:[{table,source_expr,target_column,"
                                           "tolerance}], queries:[{name,source_sql,target_sql}]}}")
    dataset: Optional[str] = Field(None, description="suggest: dataset to draft from")
    table: Optional[str] = Field(None, description="suggest: target table name")
    save_rejected: Optional[str] = Field(None, description="rehearse: save every rejected row with its reason as this dataset")
    sample: int = Field(10, ge=0, le=200, description="rehearse: examples per reason")


def _run_migrate(s: Services, a: MigrateArgs) -> dict:
    from . import migrate as mg
    if a.action == "suggest":
        if not a.dataset:
            raise ValueError("suggest needs a dataset")
        return mg.suggest_spec(s, a.dataset, a.table, a.name, source="agent")
    if a.action == "list":
        return mg.list_specs(s)
    if a.action == "get":
        return mg.get_spec(s, a.name or "")
    if a.action == "delete":
        return mg.delete_spec(s, a.name or "", source="agent")
    if a.action == "save":
        if not a.name or not a.spec:
            raise ValueError("save needs name and spec")
        return mg.save_spec(s, a.name, a.spec, source="agent")
    if a.action == "ddl":
        return mg.ddl(s, a.spec, a.name)
    return mg.rehearse_spec(s, a.spec, a.name, a.save_rejected, a.sample, source="agent")


class ProcessArgs(BaseModel):
    action: Literal["suggest", "discover", "conform", "rehearse", "profile", "calibrate", "export"] = Field(
        "discover", description="suggest = propose the column mapping; discover = process map, variants, rework, "
        "throughput times, bottlenecks, resources; conform = check cases against a reference process; rehearse = "
        "simulate the discovered process and compare changes with the baseline; profile = checked event log "
        "(duplicates, ties, invalid timestamps, zones, open cases, missing steps) with variants, graph coverage, "
        "times with n and percentiles, service vs waiting, concurrency, bottlenecks and deviations; calibrate = "
        "fit a scenario model on the cases before a temporal split, check it against the held-out cases "
        "(pass/fail) and compare variants with the same seeds; export = the profile and recipe as JSON with a "
        "reference to the dataset (no rows).")
    dataset: Optional[str] = Field(None, description="event-log dataset: one row per event (or per start/complete "
                                   "event with a lifecycle column); optional when a recipe names it")
    mapping: Optional[dict[str, Optional[str]]] = Field(
        None, description="columns: {case, activity, timestamp (end of the step, or of the event), start?, "
        "lifecycle? (start/complete values; not together with start), resource?, cost?}. Required except for "
        "suggest; start times enable waiting vs working time and capacity.")
    log_options: Optional[dict[str, Any]] = Field(
        None, description="profile/calibrate/export: {timezone (IANA name or +01:00, for timestamps without an "
        "offset; default UTC), timestamp_format? (strptime), end_activities? [..] (cases not ending in one are open), "
        "expected? [ordered steps] (missing steps; its last step also closes a case), lifecycle_values? {start: [..], "
        "complete: [..]}}")
    holdout: float = Field(0.3, ge=0.05, le=0.8, description="calibrate/export: share of the latest cases (by start) "
                           "held out to check the model")
    split_at: Optional[str] = Field(None, description="calibrate/export: split instant instead of holdout (ISO)")
    tolerances: Optional[dict[str, float]] = Field(
        None, description="calibrate: relative tolerances {cycle_time_mean_hours, cycle_time_p50_hours, "
        "cycle_time_p90_hours, cases_per_hour, bottleneck_wait_mean_hours}")
    model_edits: Optional[dict[str, Any]] = Field(
        None, description="calibrate/export: edits of the fitted model, validated: {arrival_rate: per hour, "
        "stations: {activity: {service: {dist: fixed|exponential|uniform|triangular|lognormal, ...params in hours}, "
        "servers: int>=1}}, routing: {start: {activity: share}, next: {activity: {activity|END: share}}}}. Edited "
        "parameters are marked as edited by the user with their original value; validation and alternatives are "
        "re-run with the edited model (same seeds) and the diff against the fitted model is returned. Empirical "
        "samples are edited value by value: stations.<activity>.service_values {set: {index: hours}, remove: [index], "
        "add: [hours]} (indices of model.stations[].service.values) or service {dist: empirical, values: [..]}; "
        "arrival_gaps with the same operations (or a full list) when the arrivals are empirical")
    seasonal_arrivals: Optional[Literal["off", "auto", "on"]] = Field(
        None, description="calibrate/export: arrivals by hour of day and weekday. auto (default) = test the hourly and "
        "weekly pattern against a constant rate (chi-square, alpha 0.01) and use a schedule only when significant; "
        "off = never; on = hourly schedule even if not significant. Model time 0 is local midnight (24 h cycle) or "
        "Monday 00:00 (168 h cycle) of log_options.timezone. profile reports the test as arrival_seasonality")
    with_calibration: bool = Field(False, description="export: include the holdout calibration")
    recipe: Optional[dict[str, Any]] = Field(None, description="profile/calibrate: an exported recipe to re-run "
                                             "(mapping, options and settings; warns if the data changed)")
    threshold: float = Field(0.5, ge=0, le=1, description="discover: heuristic-miner dependency threshold for kept edges")
    min_count: int = Field(1, ge=1, description="discover: minimum count of an edge to keep it")
    max_variants: int = Field(20, ge=1, le=500, description="discover: variants to list")
    reference: Optional[dict[str, Any]] = Field(
        None, description="conform: {steps: [\"A\", {activity: \"B\", optional: true}, {parallel: [\"C\", \"D\"]}]} "
        "or {transitions: [[from, to], ...], start?: [...], end?: [...]}")
    max_examples: int = Field(5, ge=1, le=50, description="conform: example case ids per deviation")
    variants: Optional[list[dict[str, Any]]] = Field(
        None, description="rehearse: [{name, changes: [{type: add_resource, activity, count} | {type: remove_step, "
        "activity} | {type: set_routing, from, to, share} | {type: scale_duration, activity, factor}]}]; empty = "
        "validate the baseline only")
    replications: int = Field(20, ge=1, le=100, description="rehearse/calibrate: simulation replications")
    seed: int = Field(1, description="rehearse/calibrate: random seed (shared by baseline and variants)")
    tolerance: float = Field(0.15, gt=0, lt=1, description="rehearse: relative tolerance of the baseline validation")
    model_name: Optional[str] = Field(None, description="rehearse/calibrate: also store the model in the scenario lab")
    save_as: Optional[str] = Field(None, description="discover: prefix for the edges/variants/cases datasets; "
                                   "conform/rehearse: dataset name for the result")


def _run_process(s: Services, a: ProcessArgs) -> dict:
    from . import process_mining as pm
    from . import event_log as el
    if a.action == "profile":
        return el.profile_process(s, a.dataset, a.mapping, a.log_options, a.threshold, a.min_count, a.max_variants,
                                  a.recipe, source="agent")
    if a.action == "calibrate":
        return el.calibrate_process(s, a.dataset, a.mapping, a.log_options, a.holdout, a.split_at, a.replications,
                                    a.seed, a.tolerances, a.variants, a.model_name, a.recipe, source="agent",
                                    model_edits=a.model_edits, seasonal_arrivals=a.seasonal_arrivals)
    if a.action == "export":
        return el.export_process(s, a.dataset, a.mapping, a.log_options, a.with_calibration, a.holdout, a.split_at,
                                 a.replications, a.seed, a.tolerances, a.variants, source="agent",
                                 model_edits=a.model_edits, seasonal_arrivals=a.seasonal_arrivals or "auto")
    if not a.dataset:
        raise ValueError(f"dataset is required for {a.action}")
    if a.action == "suggest":
        return pm.suggest_mapping(s, a.dataset)
    if not a.mapping:
        raise ValueError(f"mapping is required for {a.action} (run action='suggest' to get one)")
    if a.action == "discover":
        return pm.discover_process(s, a.dataset, a.mapping, a.threshold, a.min_count, a.max_variants, a.save_as,
                                   source="agent")
    if a.action == "conform":
        if not a.reference:
            raise ValueError("reference is required for conform")
        return pm.conform_process(s, a.dataset, a.mapping, a.reference, a.max_examples, a.save_as, source="agent")
    return pm.rehearse_process(s, a.dataset, a.mapping, a.variants, a.replications, a.seed, a.tolerance, a.save_as,
                               a.model_name, source="agent")
class TwinArgs(BaseModel):
    action: Literal["fit", "simulate", "list", "get", "delete"] = Field(
        "list", description="fit = learn a dynamic model from a time series (saved when name is given); simulate = what-if "
        "with an input profile on a saved twin; list/get/delete = stored twins.")
    name: Optional[str] = Field(None, description="twin name (fit saves under it; simulate/get/delete need it)")
    dataset: Optional[str] = Field(None, description="fit: dataset name")
    time: Optional[str] = Field(None, description="fit: time column (numeric or date); rows must be regularly spaced")
    outputs: Optional[list[str]] = Field(None, description="fit: output (measured response) columns")
    inputs: Optional[list[str]] = Field(None, description="fit: input (control) columns")
    model: Literal["arx", "fopdt", "auto"] = Field("arx", description="fit: arx = multi-output linear ARX with lag chosen on a "
                                                   "selection block; fopdt = first order plus dead time (one input, one output); "
                                                   "auto = pick the better on the held-out block")
    max_lag: Optional[int] = Field(None, ge=1, le=12, description="fit: largest lag order tried (default 8)")
    validation_fraction: float = Field(0.25, description="fit: share of the record held out at the end (0.1 to 0.5)")
    input_lag_start: int = Field(1, description="fit: first input lag in samples (0 allows an instantaneous effect)")
    n_boot: int = Field(200, ge=20, le=500, description="fit: bootstrap refits for parameter uncertainty")
    seed: int = 0
    profile: Optional[dict[str, Any]] = Field(None, description="simulate: per input a number (held), a list of values per step, "
                                              "{step:{at,from,to}} or {ramp:{from,to}}; inputs not listed hold their last value")
    steps: Optional[int] = Field(None, ge=1, le=5000, description="simulate: number of steps ahead")
    initial: Optional[dict[str, Any]] = Field(None, description="simulate: {outputs:{name:value}, inputs:{name:value}} to start "
                                              "from a steady state instead of the end of the record")
    level: Optional[float] = Field(None, gt=0.5, lt=1, description="simulate: interval level (default 0.95)")
    allow_extrapolation: bool = Field(False, description="simulate: run even when an input lies far outside the training range")
    max_extrapolation: float = Field(0.25, ge=0, le=5, description="simulate: refuse beyond this excess, as a fraction of the training range")
    save_as: Optional[str] = Field(None, description="simulate: also save the simulated series as a dataset")


def _run_twin(s: Services, a: TwinArgs) -> dict:
    from . import twin as tw
    need = lambda v, what: v if v else (_ for _ in ()).throw(ValueError(f"{what} is required for {a.action}"))  # noqa: E731
    if a.action == "list":
        return tw.list_twins(s)
    if a.action == "get":
        return tw.get_twin(s, need(a.name, "name"))
    if a.action == "delete":
        return tw.delete_twin(s, need(a.name, "name"), source="agent")
    if a.action == "simulate":
        return tw.simulate_twin(s, need(a.name, "name"), a.profile, a.steps, a.initial, a.level, 300, a.seed,
                                a.allow_extrapolation, a.max_extrapolation, a.save_as, source="agent")
    return tw.fit_twin(s, need(a.dataset, "dataset"), a.time, need(a.outputs, "outputs"), need(a.inputs, "inputs"), a.model,
                       a.max_lag, a.validation_fraction, a.input_lag_start, a.n_boot, a.seed, a.name, source="agent")


class ExperimentArgs(BaseModel):
    action: Literal["design", "analyze", "next", "choose_test"] = Field(
        "design", description="design = plan runs; analyze = effects and response surface from results; next = the run(s) to "
        "measure next; choose_test = cheapest informative test among discrete hypotheses.")
    factors: Optional[list[dict[str, Any]]] = Field(None, description="design/analyze/next: [{name, low, high, integer?}]; "
                                                    "for analyze/next low/high may be omitted (taken from the data)")
    kind: Literal["full", "fractional", "ccd", "lhs"] = Field("fractional", description="design: 2-level full or fractional "
                                                              "factorial, central composite, or Latin hypercube")
    fraction: Optional[int] = Field(None, description="design: fractional p in 2^(k-p) (default: largest meeting min_resolution)")
    min_resolution: int = Field(4, description="design: minimum resolution for an automatic fraction (3 to 5)")
    max_runs: Optional[int] = Field(None, description="design: prefer designs with at most this many runs")
    center_points: Optional[int] = Field(None, description="design: centre replicates (default 3 factorial, 4 ccd)")
    variant: Literal["face", "inscribed", "circumscribed"] = Field("face", description="design ccd: axial placement")
    runs: Optional[int] = Field(None, description="design lhs: number of runs")
    seed: int = 0
    randomize: bool = True
    forbidden: Optional[list[Any]] = Field(None, description="forbidden combinations: expression strings like 'A + B > 15 and C < 2' "
                                           "or boxes {factor:[low,high]}")
    save_as: Optional[str] = Field(None, description="design: also save the plan as a dataset")
    dataset: Optional[str] = Field(None, description="analyze/next: dataset with factor columns and the response")
    response: Optional[str] = Field(None, description="analyze/next: response column")
    model: Literal["auto", "main", "interactions", "quadratic"] = "auto"
    level: float = Field(0.95, gt=0.5, lt=1)
    objective: Literal["explore", "maximize", "minimize"] = Field("explore", description="next: explore = largest prediction "
                                                                  "variance; maximize/minimize = expected improvement")
    n: int = Field(1, ge=1, le=20, description="next: how many runs to recommend")
    candidates: Optional[list[dict[str, Any]]] = Field(None, description="next: restrict to these settings (default: sampled feasible points)")
    hypotheses: Optional[list[Any]] = Field(None, description="choose_test: names or [{name, prior}]")
    tests: Optional[list[dict[str, Any]]] = Field(None, description="choose_test: [{name, cost, outcomes:{hypothesis: label or "
                                                  "{label: probability}}}]")
    threshold: float = Field(0.95, gt=0.5, le=1, description="choose_test: stop planning when one hypothesis reaches this posterior")


def _run_experiment(s: Services, a: ExperimentArgs) -> dict:
    from . import experiments as ex
    need = lambda v, what: v if v else (_ for _ in ()).throw(ValueError(f"{what} is required for {a.action}"))  # noqa: E731
    if a.action == "design":
        return ex.design(s, need(a.factors, "factors"), a.kind, a.save_as, "agent", fraction=a.fraction, min_resolution=a.min_resolution,
                         max_runs=a.max_runs, center_points=a.center_points, variant=a.variant, runs=a.runs, seed=a.seed,
                         randomize=a.randomize, forbidden=a.forbidden)
    if a.action == "analyze":
        return ex.analyze(s, need(a.dataset, "dataset"), need(a.factors, "factors"), need(a.response, "response"), a.model, a.level, source="agent")
    if a.action == "next":
        return ex.next_run(s, need(a.dataset, "dataset"), need(a.factors, "factors"), need(a.response, "response"), a.objective, a.n,
                           a.model, a.forbidden, a.candidates, a.seed, source="agent")
    return ex.choose(s, need(a.hypotheses, "hypotheses"), need(a.tests, "tests"), a.threshold, source="agent")


class EffectArgs(BaseModel):
    method: Literal["did", "its", "adjust"] = Field(
        description="did = difference-in-differences with a control group; its = interrupted time series (level and slope "
        "change); adjust = regression adjustment for listed confounders.")
    dataset: str
    outcome: str = Field(description="outcome column")
    time: Optional[str] = Field(None, description="did/its: time column (numeric or date)")
    intervention: Optional[Any] = Field(None, description="did/its: the time the change happened (number or date, e.g. 2026-03-01)")
    group: Optional[str] = Field(None, description="did: group column")
    treated_value: Optional[Any] = Field(None, description="did/adjust: the value marking the treated group (default 1/true)")
    unit: Optional[str] = Field(None, description="did: unit id column for cluster-robust errors")
    confounders: Optional[list[str]] = Field(None, description="did/adjust: covariate columns to adjust for (text columns become dummies)")
    treatment: Optional[str] = Field(None, description="adjust: treatment column (binary or numeric dose)")
    placebo_time: Optional[Any] = Field(None, description="did: fake change time inside the pre-period (default: its middle)")
    placebo_outcome: Optional[str] = Field(None, description="adjust: an outcome the change cannot affect, to test for hidden bias")
    season_period: Optional[int] = Field(None, ge=2, le=366, description="its: seasonal period in steps (adds seasonal dummies)")
    level: float = Field(0.95, gt=0.5, lt=1)
    graph: Optional[Any] = Field(None, description="adjust: causal hypothesis as edges 'a -> b' (lines, commas or a list of "
                                 "pairs); nodes that are not columns are unobserved. Finds the back-door adjustment set "
                                 "(used when confounders is empty), names variables that must not be adjusted for, and "
                                 "says what is missing when the effect is not identified.")
    refute: bool = Field(False, description="adjust: re-estimate with a placebo (shuffled) treatment, a random common cause "
                         "and random 80% subsets")


def _run_effect(s: Services, a: EffectArgs) -> dict:
    from . import effects as ef
    return ef.estimate(s, a.method, a.dataset, a.outcome, a.time, a.intervention, a.group, a.treated_value, a.unit, a.confounders,
                       a.treatment, a.placebo_time, a.placebo_outcome, a.season_period, a.level, source="agent",
                       graph=a.graph, refute=a.refute)


class StoryBuildArgs(BaseModel):
    dataset: str = Field(..., description="The dataset to read (its current version).")
    rewrite: bool = Field(False, description="Ask the family's model to reword each sentence. A sentence whose numbers "
                         "are not the finding's own is discarded and the template stays.")


class StoryGetArgs(BaseModel):
    story_id: int = Field(..., ge=1, description="The story (from story_build or story_list).")


class StoryListArgs(BaseModel):
    dataset: Optional[str] = Field(None, description="Only the stories of this dataset.")


class StoryUpdateArgs(BaseModel):
    story_id: int = Field(..., ge=1)
    order: Optional[list[str]] = Field(None, description="Every finding id, in the new order.")
    remove: Optional[list[str]] = Field(None, description="Finding ids to drop.")
    statements: Optional[dict[str, str]] = Field(None, description="{finding id: sentence}; an empty sentence restores "
                                                    "the template. A sentence with a number that is not one of the "
                                                    "finding's figures is rejected and the template stays.")
    title: Optional[str] = Field(None, max_length=200, description="New story title.")


class StoryExportArgs(BaseModel):
    story_id: int = Field(..., ge=1)
    format: Literal["html", "presentation"] = Field("html", description="html is one self-contained file; presentation "
                                                    "builds one slide per finding in Cicero's Hoard through the Hub, and "
                                                    "says so when Cicero is not available.")


def _run_story_build(s: Services, a: StoryBuildArgs) -> dict:
    return s.story_build(a.dataset, rewrite=a.rewrite, source="agent")


def _run_story_get(s: Services, a: StoryGetArgs) -> dict:
    return s.story_get(a.story_id)


def _run_story_refresh(s: Services, a: StoryGetArgs) -> dict:
    return s.story_refresh(a.story_id, source="agent")


def _run_story_list(s: Services, a: StoryListArgs) -> dict:
    return s.story_list(a.dataset)


def _run_story_update(s: Services, a: StoryUpdateArgs) -> dict:
    return s.story_update(a.story_id, a.order, a.remove, a.statements, a.title, source="agent")


def _run_story_export(s: Services, a: StoryExportArgs) -> dict:
    return s.story_export(a.story_id, a.format, source="agent")


TOOLS: list[Tool] = [
    Tool("data_ingest", "Load a file, folder, URL, text or another app's data as a dataset; or delete one. Cargar/borrar datos.\n"
         "Writes a new dataset; action='delete' permanently removes a dataset and everything derived from it "
         "(destructive; force=true skips the dependency warning).\nSinónimos: importar datos, cargar archivo, cargar csv, cargar datos, carga el csv, "
         "ingerir csv, subir excel, cargar excel, leer carpeta, importar url, load csv, import data, "
         "datos de otra app, movimientos de Ledger, envíos de Phileas, tiempo de pantalla, desde la familia, "
         "borrar dataset, eliminar tabla.",
         IngestArgs, _ann(False, True, False), _run_ingest),
    Tool("data_refresh", "Re-ingest a source, replay its recipe, and check saved quality rules (write).\n"
         "Sinónimos: actualizar datos, releer archivo, refrescar fuente.",
         RefreshArgs, _ann(False, False, False), _run_refresh),
    Tool("data_list", "List every registered dataset with row/column counts and last update time.\n"
         "Sinónimos: listar datasets, qué datos hay, ver tablas.",
         Empty, _ann(True), _run_list),
    Tool("data_profile", "Column profile, exact paged value frequencies, deep EDA, quality score or drift.\n"
         "mode='frequencies' reads column in a saved version without changing data or creating an analysis record. "
         "Includes NULL groups, full VARCHAR value text and percentages over all rows; use next_offset for more. "
         "mode=profile/eda add an `ontology` block: columns matched to ratified business terms of the central "
         "memory, suggested joins and applicable metrics (suggestions; see data_terms).\n"
         "Sinónimos: perfil de datos, describir columnas, estadísticas de columna, análisis exploratorio, eda, "
         "puntuación de calidad, calidad de datos, deriva de datos, drift, correlación, valores atípicos, outliers.",
         ProfileArgs, _ann(True), _run_profile),
    Tool("data_open", "Resolve a saved item's family address, returning its title and exact path. "
         "Read only; does not open a window.\nSinónimos: resolver dirección, enlace a un elemento, dirección de familia.",
         OpenArgs, _ann(True), _run_open),
    Tool("dataset_revision_changes", "Compare a received table with its preceding revision by row key.\n"
         "Sinónimos: cambios por clave, diferencias de revisión, rows added or changed.",
         RevisionChangesArgs, _ann(True), _run_revision_changes, capped=False),
    Tool("dataset_from_revision", "Import a registered table revision as a dataset.\n"
         "Sinónimos: recibir revisión, importar tabla con clave, dataset from revision.",
         family_delivery.RevisionRequest, _ann(False, False, True), family_delivery.receive_revision),
    Tool("family_delivery_get", "Read the confirmed result of a family delivery request.\n"
         "Sinónimos: consultar recibo, referencia recibida, delivery receipt.",
         DeliveryReceiptArgs, _ann(True), lambda s, a: family_delivery.get_receipt(s, a.request_id)),
    Tool("data_figure_send", "Send a published figure and its references to another app in the family.\n"
         "Sinónimos: enviar figura, adjuntar hallazgo, share a figure.",
         figure_delivery.FigureDeliveryRequest, _ann(False, False, True), figure_delivery.send),
    Tool("data_figure", "Publish a reproducible chart or open its saved query and input selection.\n"
         "publish_memory publishes the figure card and links it to the exact source revision. get adds status: whether the "
         "current data still gives the same numbers, with the rows added and removed. refresh publishes the same figure on "
         "the current version and leaves the earlier one as it was.\n"
         "Sinónimos: publicar figura, ver consulta, filas de una figura, actualizar figura, figura desfasada.",
         FigureArgs, _ann(False, False, False), _run_figure, capped=False),
    Tool("data_derivatives", "What was made from a table and which of it is out of date. Derivados desfasados.\n"
         "Lists the published figures, stories and models of a dataset, with the version each used. A figure is outdated only "
         "when its own numbers change; unaffected means the table changed but the figure would come out the same. Includes "
         "where each figure was sent and the figure that replaced it. Read-only.\n"
         "Sinónimos: qué depende de esta tabla, figuras desfasadas, impacto de un cambio, dependents, stale figures.",
         DerivativesArgs, _ann(True), _run_derivatives, capped=False),
    Tool("data_publish", "Publish a saved dataset card to the central memory. Publicar la ficha del conjunto.\n"
         "Sends the stable address, name, version and schema. Returns whether the write succeeded or was queued.\n"
         "Sinónimos: publicar conjunto, compartir esquema, publish dataset card.",
         PublishDatasetArgs, _ann(False, False, True), lambda s, a: s.publish_dataset(a.dataset, a.version)),
    Tool("data_terms", "Business terms of the family's central memory that apply to a dataset, or where a term appears.\n"
         "Read-only. Uses only what a person ratified in the central memory's ontology: columns matched by name, "
         "alias or meaning with the term's definition (and unit when stated), joins to other tables with the local "
         "datasets that could sit on the other side, and reviewed SQL that applies (adapted to local names when every "
         "table has a local counterpart, never run). With term: the matching terms and the local datasets and "
         "columns where each appears; with nothing: every ratified term. status is ok, off (setting "
         "knowledge.ontology) or unavailable with the reason; nothing is ever written to the central memory.\n"
         "action='catalog' describes the datasets as a source for the central memory's catalog (schema only: "
         "columns and inferred types, never rows or values) with the declaration to register as source "
         "nightingale-datasets; export=true (re)writes that schema-only SQLite file in the app's own data folder.\n"
         "Sinónimos: términos de negocio, glosario, ontología, qué significa esta columna, dónde aparece el cliente, "
         "métricas acordadas, uniones sugeridas, catálogo de datasets, declarar datasets, business terms, glossary, "
         "ontology, dataset catalog.",
         TermsArgs, _ann(True), _run_terms),
    Tool("data_versions_compare", "Compare row counts, schema and column profiles of two saved dataset versions.\n"
         "Reports added/removed/type-changed columns, null counts and approximate distinct counts with B minus A deltas. "
         "Does not align rows or identify individual changed cells. Reads saved versions without changing the current one.\n"
         "Sinónimos: comparar versiones, antes y después, efecto de la limpieza, diferencias de columnas.",
         CompareVersionsArgs, _ann(True), lambda s, a: s.compare_versions(a.dataset, a.version_a, a.version_b), capped=False),
    Tool("data_rows_compare", "Compare saved-version rows and duplicate counts. Comparar filas añadidas y retiradas.\n"
         "Uses EXCEPT ALL on chosen same-name/same-type columns. Reports omitted columns, complete counts and paged text previews. "
         "No guessed keys or paired edits; a changed row is one removal plus one addition. Preview cells use the existing 500-character display limit.\n"
         "Sinónimos: comparar filas, filas añadidas, filas retiradas, duplicados entre versiones, row difference.",
         CompareRowsArgs, _ann(True), lambda s, a: s.compare_rows(a.dataset, a.version_a, a.version_b, a.columns, a.offset_a, a.offset_b, a.limit), capped=False),
    Tool("data_preview", "First rows of a dataset version, with total row count.\n"
         "Sinónimos: ver datos, muestra de filas, primeras filas.",
         PreviewArgs, _ann(True), _run_preview),
    Tool("data_transform", "Preview/apply dataset transformations, or inspect operation parameters (op='help').\n"
         "For MCP-only clients, use op='help'; add dataset to include current column names/types, version, and row count without values.\n"
         "Sinónimos: transformar datos, limpiar columna, filtrar filas, renombrar columna, agrupar datos.",
         TransformArgs, _ann(False, False, False), _run_transform),
    Tool("data_join_preview", "Inspect left-row match coverage without applying a join. Cobertura de unión.\n"
         "Reads both current saved dataset versions. Counts left rows with at least one matching right row, "
         "not matching pairs or final joined rows; duplicates on the right count only once per left row. "
         "Independent of INNER/LEFT/RIGHT/FULL choice. Equality does not match NULLs. "
         "Returns left_rows, matched, unmatched and match_rate (0–1; zero for an empty left side). "
         "No new version, pending pipeline evaluation or analysis record.\n"
         "Sinónimos: cobertura de unión, filas con coincidencia, claves de tablas, join coverage.",
         JoinPreviewArgs, _ann(True), lambda s, a: s.join_preview(a.dataset, a.other_dataset, [pair.model_dump() for pair in a.on])),
    Tool("data_undo", "Move a dataset to an earlier (undo) or later (redo) version (write, non-destructive).\n"
         "Sinónimos: deshacer, rehacer, volver a la versión anterior.",
         UndoArgs, _ann(False, False, True), _run_undo),
    Tool("data_recipe", "Show, export or replay a dataset's steps, or change, remove or move one (a formula, a filter).\n"
         "Sinónimos: receta de limpieza, cambiar una fórmula, quitar un paso, exportar sql, volver a ejecutar el pipeline, linaje.",
         RecipeArgs, _ann(False, False, False), _run_recipe),
    Tool("data_cells", "Write values straight into cells, add rows or take rows out (write; one undoable step).\n"
         "For a rule that applies to many rows use data_transform (derive, replace, cast).\n"
         "Sinónimos: editar celdas, corregir un valor, añadir filas, borrar filas, rellenar a mano.",
         CellsArgs, _ann(False, False, False), _run_cells),
    Tool("table_open", "Open the table inside a thing of any app of the family as a dataset that remembers where it lives.\n"
         "Work on it with the data_* tools and send it back with table_return. Opening it again brings the new rows if nothing was changed here.\n"
         "Sinónimos: abrir la tabla de otra app, traer movimientos, catálogo o lista como hoja.",
         TableOpenArgs, _ann(False, False, False), _run_table_open),
    Tool("table_changes", "What a dataset changes in the table it came from: cells, new rows and rows taken out.\n"
         "Sinónimos: qué ha cambiado en la tabla, diferencias con el origen.",
         DatasetArgs, _ann(True), lambda s, a: tables.changes(s, a.dataset)),
    Tool("table_return", "Send a table back to its app as a proposal: the person keeps or discards each cell there (write).\n"
         "Sinónimos: devolver la tabla a su sitio, proponer los cambios en la app de origen.",
         TableReturnArgs, _ann(False, False, False), lambda s, a: tables.send_back(s, a.dataset, a.summary or "", source="agent")),
    Tool("data_query", "Run one read-only SQL SELECT over registered dataset views (DuckDB dialect).\n"
         "Sinónimos: consulta sql, ejecutar select, preguntar con sql.",
         QueryArgs, _ann(True), _run_query),
    Tool("data_quality", "Define, run or report data-quality rules on a dataset. Reglas de calidad, validar datos.\n"
         "not_null accepts one or more columns and fails each row that has a null in any selected column. "
         "Other kinds: unique/accepted_values/range/regex/row_count/freshness/referential/custom_sql. Define returns undo.\n"
         "Sinónimos: reglas de calidad, validar datos, comprobar datos.",
         QualityArgs, _ann(False, False, False), _run_quality),
    Tool("data_chart", "Create a chart, or read a saved chart by ID; image=true returns its native PNG.\n"
         "action=create (default) saves a new SQL-aggregated chart. action=get needs chart_id, creates nothing and uses the dataset's current version. With get/image=true, MCP returns complete PNG ImageContent and JSON metadata; lang=es/en selects PNG number formatting. The native PNG may differ from the interactive view and is not a historical screenshot or every dataset row.\n"
         "Sinónimos: crear gráfico, descargar PNG, leer gráfico guardado, gráfica de barras, histograma, dispersión, mapa de calor.",
         ChartArgs, _ann(False, False, False), _run_chart),
    Tool("data_dashboard", "Dashboards: create, add charts/KPIs, list; or dashboards as code (YAML + metrics). Panel.\n"
         "Create a dashboard, add a chart/KPI item to it, list/get dashboards (write on "
         "create/add/apply_action/undo/redo) — every edit of a dashboard (add/remove/move/retitle an item, change a KPI "
         "query or chart, rename, filter, layout) is a typed action that is logged per dashboard and reversible: "
         "apply_action + undo/redo/history, action_schemas lists the JSON schemas — or work with dashboards as code: a semantic layer of named metrics/dimensions over a "
         "dataset (semantic_get/semantic_put/semantic_suggest) and a YAML dashboard spec compiled against it "
         "(code_list/code_get/code_put/code_validate/code_render/code_export). A failed code_put/code_validate "
         "comes back with one issue per problem, each carrying a `hint` — fix the YAML and call again; "
         "code_render never fails the whole dashboard, a broken widget just carries its own `error`.\n"
         "Sinónimos: panel de control, cuadro de mando, dashboard, dashboards como código, capa semántica, "
         "métricas y dimensiones, validar dashboard, renderizar dashboard, exportar dashboard, deshacer cambio de panel, rehacer, historial del panel, mover gráfico.",
         DashboardArgs, _ann(False, False, False), _run_dashboard),
    Tool("data_model", "Train/tune/explain/evaluate/optimize a model, or list/compare the Lab registry (write on "
         "most actions).\nSinónimos: entrenar modelo, predecir, clasificación, regresión, importancia de variables, "
         "ajustar hiperparámetros, tuning, explicar modelo, shap, optimizar, optimización bayesiana, frontera de "
         "pareto, comparar curvas, deriva del modelo, informe pdf, reporte lab.",
         ModelTrainArgs, _ann(False, False, False), _run_model),
    Tool("data_cluster", "K-means clustering with an elbow/silhouette scan; writes cluster labels back (write).\n"
         "Sinónimos: agrupar datos, clustering, segmentación, k-means.",
         ClusterArgs, _ann(False, False, False), _run_cluster),
    Tool("data_forecast", "Time-series forecast with a confidence interval. Pronóstico, previsión, serie temporal.\n"
         "Writes the forecast. Resamples onto a regular "
         "calendar grain first (freq: auto/day/week/month/quarter — auto picks by span/density so gappy, "
         "irregular daily data aggregates to a coarser series that Holt-Winters/ETS can actually fit), and "
         "prefers Holt-Winters/ETS whenever statsmodels is available and the resampled series is long enough, "
         "falling back to a seasonal-naive method otherwise — the result always reports resampled_to, method "
         "and why (set on a fallback).\n"
         "Sinónimos: pronóstico, previsión, serie temporal, predecir el futuro.",
         ForecastArgs, _ann(False, False, False), _run_forecast),
    Tool("data_export", "Export a dataset as CSV, XLSX, Parquet or JSON. (write)\n"
         "mode='flat' creates the usual single-sheet export. mode='inventory' reads the linked source workbook snapshot (sheet names, table ranges, package-part hashes). mode='preserve_workbook' patches same-sized data cells in a copy of an imported .xlsx, retains untouched OOXML parts, and writes a lineage receipt. Select version to export a specific dataset version. Optional workbook_updates adds other dataset/version pairs from the same original workbook to this one copy; every sheet is validated before publishing. Overwriting formula cells, changed row/column shapes and .xlsm are refused.\n"
         "Use an absolute path to export elsewhere. Writes return undo.\n"
         "Sinónimos: exportar datos, descargar csv, guardar excel.",
         ExportArgs, _ann(False, False, False), _run_export),
    Tool("data_export_undo", "Undo a file export. Deshace una exportación.\n"
         "Restores replaced files or removes newly created files while their exported revision still matches.\n"
         "Sinónimos: deshacer exportación, restaurar archivo exportado.",
         ExportUndoArgs, _ann(False, False, False), lambda s, a: s.export_undo(a.token)),
    Tool("data_handoff", "Hand a chart's figures or a dataset table to another station, with its provenance.\n"
         "Returns columns, rows, CSV and where they come from (dataset, version, query, source, fingerprint). Cicero "
         "(dataset_connect kind=nightingale) and Writer (wh_import_evidence nightingale) call it through the hub, so no "
         "figure is copied by hand. Read-only.\nSinónimos: pasar tabla, pasar gráfico, relevo de datos, cifras con "
         "procedencia, hand over table, data handoff.",
         HandoffArgs, _ann(True), _run_handoff, capped=False),
    Tool("data_workbook", "Compile an Excel workbook into an executable calculation; run it with new values, verify it and export it.\n"
         "Reads formulas and cached values (.xlsx/.xlsm; macros are never run), separates parameters, lookup tables and "
         "results with their labels, and executes the supported formula subset with Excel's semantics. Anything outside it "
         "is frozen with Excel's saved value and listed with the reason; results that depend on it are flagged uses_frozen. "
         "check compares every formula with Excel's saved value; verify recalculates new seeded cases in Excel (or LibreOffice) "
         "and compares each result; export writes a standalone Python module (standard library only).\n"
         "Sinónimos: compilar excel, convertir hoja de cálculo en aplicación, hoja de cotización, ejecutar fórmulas, "
         "recalcular excel, motor de cálculo del excel, comparar con excel, exportar cálculo a python, trazar fórmula.",
         WorkbookArgs, _ann(False, True, False), _run_workbook, capped=False),
    Tool("data_reconcile", "Reconcile two datasets that should describe the same things, row by row and cell by cell.\n"
         "suggest profiles both and proposes column correspondences and key candidates with evidence (shared values, "
         "name similarity, uniqueness); nothing is applied. run pairs rows only on the keys you choose: every row ends "
         "paired, only on one side, ambiguous (key repeated) or with a missing key, and every compared cell is equal, "
         "within tolerance, different, zero versus missing, empty versus missing, value on one side only or missing on "
         "both. Nothing is dropped or multiplied; save_as keeps every row with its bucket as a new dataset.\n"
         "Sinónimos: conciliar tablas, cuadrar dos excel, comparar clientes de dos sistemas, filas que faltan, "
         "duplicados entre tablas, correspondencia de columnas, reconcile, match records.",
         ReconcileArgs, _ann(False, False, False), _run_reconcile, capped=False),
    Tool("data_scenario", "Simulate an operation (demand, capacity, times, stock, cost) and compare scenarios.\n"
         "Scenario lab: discrete events, seeded, replications with 95% intervals. "
         "Gives scenarios under stated assumptions, not predictions. Results include throughput, lead time "
         "(mean/p50/p90), waiting, utilisation and queue per station, WIP, lost jobs, stockouts and total cost, a "
         "Little's-law check and, for a single M/M/c station, the Erlang-C waiting time. compare runs named "
         "overrides with common random numbers and says which differences are distinguishable; sweep varies one "
         "parameter; calibrate fits arrivals or service times from a dataset column and reports the sample size and "
         "warns when it is small. Models are saved by name.\n"
         "Sinónimos: simulación, escenarios, qué pasaría si, colas, capacidad, cuello de botella, plantilla, turnos, "
         "inventario, punto de pedido, rotura de stock, simulación de eventos discretos, Erlang, what-if.",
         ScenarioArgs, _ann(False, False, False), _run_scenario, capped=False),
    Tool("data_fabquote", "Fabrication quote by scenario: parameters with units and sources, formula line items, actuals.\n"
         "Vulcan measures and prepares, this tool computes with explicit rates, density and settings; the books record "
         "what happened. Line items are split into geometric material, process material, setup, labour, machine, waste "
         "and margin, each a formula over named parameters (Pint units, dependency graph). Templates: fdm, cnc_laser, "
         "concrete. FDM time is never taken from solid volume alone without a labelled coarse-estimate warning (or a "
         "block); concrete printing refuses volume-only time and needs toolpath length, speed and layers. Missing "
         "measurements are never invented: they block the items that need them. scenario_save/compare recompute only the "
         "dependent items and give a before/after diff with formulas and sources; sensitivity varies one parameter at a "
         "time; actual/actuals compare real costs and times with the quote per item (optional reference to a ledger "
         "movement, nothing is written there); export gives json, csv or markdown. Geometry may come from Vulcan "
         "(vulcan_model_id, optional, with provenance). FDM has the solid top and bottom layers as a line item of their "
         "own (top_bottom_area_cm2, or the slicer's volumes). calibrate fits rates and yields (print speed, machine rate, "
         "material price...) to several real jobs by least squares with the quote's own formulas, giving standard errors, "
         "confidence intervals, the error before and after, a leave-one-job-out check and the parameters the data cannot "
         "pin down; toolpath reads a slicer G-code (time, filament by feature, layers) or a trajectory file into the "
         "quote's measurements, with the file hash; inspect reads Vulcan's inspection through the Hub as structured "
         "warnings (severity, parameters in doubt, suggested fix).\n"
         "Sinónimos: presupuesto de fabricación, impresión 3D, FDM, hormigón, corte láser, CNC, coste de pieza, tarifa, "
         "escenarios de coste, sensibilidad, desperdicio, tiempo de máquina, calibración con costes reales, quote.",
         FabQuoteArgs, _ann(False, False, False), _run_fabquote, capped=False),
    Tool("data_migrate", "Rehearse a data migration before the real one: load datasets into a target schema in a fresh SQLite file.\n"
         "The spec names target tables, typed columns (expression over source columns, representation or correction), primary, "
         "unique and foreign keys, total checks and functional query checks. rehearse loads parents first and reports per table "
         "source = loaded + rejected, every rejected row with its reason (cast failure with column and value, missing required, "
         "duplicate key, foreign key not found), a second upsert load proving idempotency, per-column changes, a round-trip test "
         "for representation columns, and the checks evaluated on both sides. Sources are never modified; mappings are never "
         "invented (suggest only drafts, labelled). Also save/list/get/delete specs and export the DDL.\n"
         "Sinónimos: ensayo de migración, simulacro de migración, migrar datos, cargar en SQLite, filas rechazadas, claves "
         "foráneas, idempotencia, cuadre de totales, migration dry run.",
         MigrateArgs, _ann(False, False, False), _run_migrate, capped=False),
    Tool("data_process", "Process mining: discover a process from an event log, check conformance, rehearse changes.\n"
         "From case id, activity and timestamp (optional start, resource, cost): directly-follows graph with "
         "frequencies and waiting times, variants with shares, rework loops, throughput times, bottlenecks and "
         "resource workload. conform checks every case against a reference (ordered steps with optional/parallel "
         "markers, or allowed transitions) and lists skipped, inserted, repeated and reordered steps with counts and "
         "example cases. rehearse builds a simulation model of the process, validates the baseline against the "
         "observed throughput time (and says when it is not representative), then compares changes (add a resource, "
         "remove a step, change a routing share, shorten a duration) with common random numbers and 95% intervals. "
         "profile checks the event log itself (start/complete lifecycle or start column, zone, duplicates, ties, "
         "invalid timestamps, open cases, missing steps) and separates service from waiting where it can; calibrate "
         "fits a model with the provenance of every parameter on the cases before a temporal split and checks it "
         "on the held-out cases (it can fail and says so); export returns the profile and recipe with a dataset "
         "reference. The dataset is never modified. Durations are in hours, instants in UTC. Logged.\n"
         "Sinónimos: minería de procesos, descubrimiento de procesos, registro de eventos, cuello de botella, "
         "variantes, conformidad, desviaciones, retrabajo, tiempo de ciclo, simulación de cambios, process mining, "
         "perfil del registro de eventos, inicio y fin, espera y servicio, calibración con periodo reservado, receta.",
         ProcessArgs, _ann(False, False, False), _run_process, capped=False),
    Tool("data_twin", "Learn a dynamic twin from a time series and simulate what-ifs with prediction intervals.\n"
         "fit: interpretable linear ARX (lag chosen on a selection block) or first-order-plus-dead-time model; the last part of "
         "the record is held out and scored (one-step and free-run NRMSE, residual autocorrelation, interval coverage); parameters, "
         "steady-state gains and poles carry bootstrap uncertainty. simulate: an input profile on a saved twin gives the response "
         "with an interval and a baseline; it refuses to extrapolate far outside the input range seen in training and flags "
         "mild excursions. Twins are saved by name.\n"
         "Sinónimos: gemelo digital, modelo dinámico, identificación de sistemas, respuesta a escalón, ARX, qué pasa si cambio, "
         "simular proceso, predicción con intervalo, system identification, digital twin.",
         TwinArgs, _ann(False, False, False), _run_twin, capped=False),
    Tool("data_experiment", "Design experiments, analyse the results and decide what to measure next.\n"
         "design: 2-level full or fractional factorial (resolution, generators, aliases), central composite or seeded Latin "
         "hypercube, with bounds and forbidden combinations. analyze: main effects, interactions and a response surface with "
         "confidence intervals (Lenth when saturated), curvature and lack-of-fit checks. next: the run(s) with the largest "
         "prediction variance or best expected improvement, with the reason. choose_test: among hypotheses with predicted "
         "outcomes per test, the best information gain per cost.\n"
         "Sinónimos: diseño de experimentos, DOE, factorial fraccionado, superficie de respuesta, hipercubo latino, "
         "próximo experimento, qué medir ahora, ganancia de información, optimización experimental.",
         ExperimentArgs, _ann(False, False, False), _run_experiment, capped=False),
    Tool("data_effect", "Estimate the effect of a change from data: difference-in-differences, interrupted time series, adjustment.\n"
         "Gives the effect with a confidence interval, the assumptions the design needs with their status (parallel pre-trends, "
         "placebo dates, pre-trend linearity, balance and overlap, robustness to an unmeasured confounder) and explicit warnings "
         "when a testable assumption fails. Never claims causation: untestable assumptions are named. With a causal graph "
         "(adjust): identification by the back-door criterion, variables not to adjust for, what is missing when not "
         "identified; refute=true adds placebo-treatment, random-common-cause and subset checks.\n"
         "Sinónimos: efecto de una intervención, diferencias en diferencias, serie temporal interrumpida, antes y después, "
         "grupo de control, ajuste por confusores, causal, impacto de un cambio, did, its, grafo causal, "
         "puerta trasera, identificación, refutar, placebo.",
         EffectArgs, _ann(False, False, False), _run_effect, capped=False),
    Tool("data_log", "Search the analysis log (every operation, with its N-000123 id, input and result).\n"
         "Sinónimos: historial, registro de análisis, qué se ha hecho.",
         LogArgs, _ann(True), _run_log),
    Tool("story_build", "Turn a dataset into a story: ordered findings, each with its chart, figure and query. "
         "Relato con los datos.\n"
         "Only findings that clear a stated minimum of support enter (trend, group difference, outlier, "
         "concentration, change between periods); nothing is invented. rewrite=true asks the model to reword the "
         "sentences, and a sentence whose numbers are not the finding's own is discarded.\n"
         "Sinónimos: relato, historia con los datos, hallazgos, contar lo que dicen los datos, narrativa, "
         "story, findings, narrative.",
         StoryBuildArgs, _ann(False, False, False), _run_story_build, capped=False),
    Tool("story_get", "A saved story: findings, figures, charts, queries, cited rows and source status. Leer un relato.\n"
         "Sinónimos: ver relato, abrir historia, hallazgos guardados, story.",
         StoryGetArgs, _ann(True), _run_story_get, capped=False),
    Tool("story_refresh", "Recalculate a story on current data as a new one. Recalcular un relato.\n"
         "Compare findings with the saved story, "
         "keeping the original edits and row citations in place.\n"
         "Sinónimos: actualizar relato, comparar versiones, recalcular, refresh story.",
         StoryGetArgs, _ann(False, False, False), _run_story_refresh, capped=False),
    Tool("story_list", "List the saved stories with their dataset and number of findings. Listar relatos.\n"
         "Sinónimos: relatos guardados, historias, stories.",
         StoryListArgs, _ann(True), _run_story_list),
    Tool("story_update", "Reorder or drop findings of a story, or edit one sentence. Editar un relato.\n"
         "A sentence with a number that is not one of the finding's figures is rejected and the template stays.\n"
         "Sinónimos: reordenar hallazgos, quitar hallazgo, editar frase, cambiar el texto del relato.",
         StoryUpdateArgs, _ann(False, False, True), _run_story_update, capped=False),
    Tool("story_export", "Export a story as one standalone HTML file, or as a presentation in Cicero's Hoard. "
         "Exportar el relato.\n"
         "The presentation has one finding per slide and is built with Cicero's own tools through the Hub; when "
         "Cicero is not available the HTML is still written and the answer says so.\n"
         "Sinónimos: exportar relato, html, presentación, diapositivas, deck, export story.",
         StoryExportArgs, _ann(False, False, False), _run_story_export, capped=False),
    Tool("data_ask", "Ask your data a question in plain language; one SQL query, shown. Pregunta a mis datos.\n"
         "A shared language model writes one SQL query, shown before running (needs a resolved language model).\nSinónimos: pregunta a mis datos, ask my data, analiza esto por mí.",
         AskArgs, _ann(True), _run_ask),
]

TOOLS_BY_NAME = {tool.name: tool for tool in TOOLS}

#: tools whose handler is a coroutine (they await the language model); every other one is plain blocking code
ASYNC_TOOLS = frozenset({"data_ask"})


def tool_catalog() -> list[dict]:
    return agentkit.tool_catalog(TOOLS)


#: tools whose human-readable messages can be asked for in Spanish with an extra `lang` argument
LANG_TOOLS = frozenset({"data_export", "data_workbook", "data_reconcile", "data_scenario", "data_migrate", "data_process", "data_twin",
                        "data_experiment", "data_effect", "data_fabquote"})


def call_tool_sync(services: Services, name: str, arguments: dict | None) -> Any:
    """Run a blocking tool: validate the arguments, call it and cap the result for the assistant's context
    (the shared kit). Raises ``UnknownTool`` (a ``KeyError``) for an unknown name and pydantic's ``ValidationError``
    for bad arguments."""
    if name in ASYNC_TOOLS:
        raise ValueError(f"{name} is async: use call_tool")
    if name in LANG_TOOLS and arguments and "lang" in arguments:
        # optional message language (en/es, default English) for the analysis tools; not part of their own arguments
        arguments = dict(arguments)
        with use_lang(arguments.pop("lang")):
            return call_tool_sync(services, name, arguments)
    if name == "data_profile" and (arguments or {}).get("mode") == "frequencies":
        # A page must keep its complete values and rows so next_offset does not
        # skip groups. Other profile modes keep their existing preview cap.
        return agentkit.call_tool(TOOLS, services, name, arguments, cap=False)
    if name == "data_chart":
        args = ChartArgs.model_validate(arguments or {})
        if args.action == "get" and args.image:
            # Image bytes are an artifact, not a preview string. Keep the
            # existing metadata cap and leave every other call unchanged.
            with agentkit.uncapped():
                result = agentkit.call_tool(TOOLS, services, name, args.model_dump())
            png = result.pop("image_base64")
            return {**cap_result(result), "image_base64": png}
    return agentkit.call_tool(TOOLS, services, name, arguments)


async def call_tool(services: Services, name: str, arguments: dict | None) -> Any:
    """Run any tool from async code (the blocking ones run in place; use ``call_tool_sync`` in a worker thread)."""
    if name not in ASYNC_TOOLS:
        return call_tool_sync(services, name, arguments)
    if name in LANG_TOOLS and arguments and "lang" in arguments:
        arguments = dict(arguments)
        with use_lang(arguments.pop("lang")):
            return await call_tool(services, name, arguments)
    tool = TOOLS_BY_NAME[name]
    args = tool.input_model.model_validate(arguments or {})
    result = await tool.run(services, args)
    if not isinstance(result, dict):
        result = {"result": result}
    return cap_result(result)
