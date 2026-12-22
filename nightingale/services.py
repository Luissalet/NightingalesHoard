"""Wiring of the metadata database, the DuckDB engine, and every feature
(ingestion, transforms, quality, charts, dashboards, models, the analysis
log, ask-your-data). Every public method here is what both the HTTP API and
the agent tools call through, and every one of them writes an analysis-log
entry — this is the one place that happens, so neither surface can skip it.

Heavy work (big ingests, model training, chart rendering) runs in a small
thread pool so it never blocks the event loop; each call has a timeout.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import logging
import json
import os
import secrets
import sqlite3
import threading
import shutil
import time
from tempfile import TemporaryDirectory
from pathlib import Path
from typing import Any, Callable, Literal, Optional

from . import __version__, backend, db
from . import dashboard_actions as dash_actions
from .hoard_link import fam_web, tokens
from .hoard_link import paths as hl_paths
from .hoard_link.tokens import read_or_create_token
from .config import Config
from .export_files import ExportFiles
from .texts import get_lang, request_lang, t, use_lang
from .dac import render as dac_render
from .dac import semantic as dac_semantic
from .dac import spec as dac_spec
from .dac import store as dac_store
from .lab import LabError
from .lab import diagnostics as lab_diagnostics
from .lab import drift as lab_drift
from .lab import eda as lab_eda
from .lab import explain as lab_explain
from .lab import optimize as lab_optimize
from .lab import pipeline as lab_pipeline
from .lab import registry as lab_registry
from .lab import report as lab_report_mod
from .lab import tuning as lab_tuning
from . import hoard_source, recipes, tables
from .workbench import ask as ask_engine
from .workbench.charts import ChartSpec, render_png, run_chart, to_vega_lite
from .workbench.engine import DataError, Engine, MAX_CELL_CHARS, q, slugify_name
from .workbench import models as model_engine
from .workbench.quality import QualityError, RULE_KINDS, build_check
from .workbench.steps import StepError, STEP_KINDS, step_parameter_catalog
from . import multisheet_export, workbook_export
from . import story as story_mod
from . import applang, story_export
from . import ontology as ontology_mod
from . import knowledge_catalog

log = logging.getLogger("nightingale")

MAX_INGEST_TIMEOUT_S = 300
MAX_MODEL_TIMEOUT_S = 180
MAX_LAB_TIMEOUT_S = 240
MAX_CHART_ROWS_FOR_DF = 1_000_000
#: data folders a user may read from on purpose (the demo files, a file this app exported, a drop folder)
OWN_DATA_FOLDERS = ("files", "exports", "inbox")
MAX_URL_BYTES = 100 * 1024 * 1024  # the largest file a URL ingest or refresh downloads
URL_TIMEOUT_S = 30


def _json_loads(text) -> dict:
    import json

    try:
        value = json.loads(text or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


class NotFoundError(LookupError):
    pass


def _action_summary(action: dict) -> str:
    kind = action.get("type", "?")
    if kind == "add_item":
        item = action["item"]
        what = f"chart {item.get('chart_id')}" if item["type"] == "chart" else f"KPI {item.get('label') or item.get('expr')}"
        return f"add {what} at {action.get('index')}"
    if kind == "remove_item":
        return f"remove item {action['item_id']}"
    if kind == "move_item":
        return f"move item {action['item_id']} to {action['to_index']}"
    if kind == "update_item":
        return f"update item {action['item_id']} ({', '.join(list(action.get('set', {})) + list(action.get('unset', [])))})"
    if kind == "set_name":
        return f"rename to {action['name']!r}"
    if kind == "set_filter":
        return "set filter"
    if kind == "set_layout":
        return f"layout {action['columns']} columns"
    return kind


def write_token(config: Config) -> str:
    """The MCP token is persistent: created once, reused on every later start (the shared token file helper)."""
    config.data_dir.mkdir(parents=True, exist_ok=True)
    return read_or_create_token(config.token_path)


def write_url(config: Config) -> None:
    """Tell the MCP bridge where the app listens (the ``url`` file next to the token)."""
    try:
        tokens.write_url(config.url_path, f"http://127.0.0.1:{config.port}")
    except OSError:
        log.warning("could not write %s", config.url_path)


class Services:
    def __init__(self, config: Config, clock: Optional[Callable[[], float]] = None):
        self.config = config
        self.clock = clock or time.time
        self.started_at = self.clock()
        config.data_dir.mkdir(parents=True, exist_ok=True)
        self.token = write_token(config)
        write_url(config)
        self.meta = db.Meta(db.connect(config.data_dir))
        self._dash_lock = threading.RLock()
        self._export_files = ExportFiles(config.data_dir / "export_undo")
        self._dash_migrate_all()
        self.engine = Engine(config.duckdb_path)
        self.link = backend.load_link(config.data_dir)
        # business terms from the family's central memory, read-only suggestions (knowledge.ontology)
        self.ontology = ontology_mod.OntologyHints(config.data_dir)
        self.web_fetcher = None  # a hoard_link.web.fetch.Fetcher for the local fallback of URL downloads (tests inject one)
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=3, thread_name_prefix="nightingale-work")
        self._dataset_locks: dict[int, threading.Lock] = {}
        self._dataset_locks_guard = threading.Lock()
        config.exports_dir.mkdir(parents=True, exist_ok=True)
        config.charts_dir.mkdir(parents=True, exist_ok=True)
        if config.demo:
            from .demo import seed_demo

            seed_demo(self)

    def now(self) -> float:
        return self.clock()

    def stop(self) -> None:
        self.executor.shutdown(wait=True, cancel_futures=True)
        self.engine.close()
        self.meta.close()

    def status(self) -> dict:
        datasets = self.meta.list_datasets()
        return {
            "service": "nightingale-hoard", "version": __version__, "data_dir": str(self.config.data_dir),
            "datasets": len(datasets), "sources": len(self.meta.list_sources()),
            "models": len(self.meta.list_models()), "started_at": self.started_at,
            "backends": backend.app_backends(),
        }

    # ---- per-dataset write serialization ------------------------------------
    def _dataset_lock(self, dataset_id: int) -> threading.Lock:
        """One lock per dataset id, held across a version-changing operation's
        whole "read current_version -> materialize -> insert version -> update
        current_version" sequence (transform apply, undo/redo, refresh/replay,
        pipeline apply, delete). Two such operations on the *same* dataset used
        to race on `current_version` -- each captured it once before being
        queued onto the worker pool, so two concurrent calls could compute the
        same "next version" and collide (a `versions.dataset_id, version`
        UNIQUE violation), or one could silently discard the other's just-added
        version. This lock makes them queue instead; a different dataset id
        gets its own lock, so it is never blocked, and plain reads (EDA,
        preview, charts, ...) never take this lock at all."""
        with self._dataset_locks_guard:
            lock = self._dataset_locks.get(dataset_id)
            if lock is None:
                lock = threading.RLock()           # an edit holds it from reading the recipe to writing it
                self._dataset_locks[dataset_id] = lock
            return lock

    # ---- run heavy work off the event loop, with a timeout -----------------
    def run_heavy(self, fn: Callable, *args, timeout: float = MAX_INGEST_TIMEOUT_S, **kwargs):
        future = self.executor.submit(fn, *args, **kwargs)
        try:
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError as exc:
            future.cancel()
            raise DataError(f"operation exceeded {timeout:.0f}s and was stopped") from exc

    # ---- logging -------------------------------------------------------
    def _log(self, op: str, source: str, dataset: Optional[str], input_data: Any,
              fn: Callable[[], dict]) -> dict:
        start = time.monotonic()
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001
            elapsed = (time.monotonic() - start) * 1000
            self.meta.log(op, source, dataset, input_data, "", False, str(exc), elapsed)
            raise
        elapsed = (time.monotonic() - start) * 1000
        summary = result.get("_log_summary") if isinstance(result, dict) else None
        summary = summary or (str(result)[:300] if not isinstance(result, dict) else "ok")
        op_id = self.meta.log(op, source, dataset, input_data, summary, True, None, elapsed)
        if isinstance(result, dict):
            result = {**result, "log_id": op_id}
            result.pop("_log_summary", None)
        return result

    # ---- datasets/versions helpers -----------------------------------------
    def _dataset_row(self, name_or_id) -> sqlite3.Row:
        row = self.meta.get_dataset(str(name_or_id))
        if row is None and str(name_or_id).isdigit():
            row = self.meta.get_dataset_by_id(int(name_or_id))
        if row is None:
            # Only the name the caller sent: listing the registered datasets would show a confined worker the host's own.
            raise NotFoundError(t("dataset.unknown", None, name=repr(name_or_id)))
        return row

    def _version_row(self, dataset_row: sqlite3.Row, version: Optional[int] = None) -> sqlite3.Row:
        v = version if version is not None else dataset_row["current_version"]
        row = self.meta.get_version(dataset_row["id"], v)
        if row is None:
            raise NotFoundError(f"dataset {dataset_row['name']!r} has no version {v}")
        return row

    def _refresh_view(self, dataset_row: sqlite3.Row) -> None:
        version = self.meta.get_version(dataset_row["id"], dataset_row["current_version"])
        if version is not None:
            self.engine.set_view(dataset_row["name"], version["table_name"])

    def _resolve_table_by_name(self, name: str) -> str:
        row = self._dataset_row(name)
        return self._version_row(row)["table_name"]

    def dataset_summary(self, dataset_row: sqlite3.Row) -> dict:
        version = self.meta.get_version(dataset_row["id"], dataset_row["current_version"])
        versions = self.meta.list_versions(dataset_row["id"])
        import json as _json

        return {
            "id": dataset_row["id"], "name": dataset_row["name"], "source_id": dataset_row["source_id"],
            "created_at": dataset_row["created_at"], "current_version": dataset_row["current_version"],
            "version_count": len(versions),
            "row_count": version["row_count"] if version else 0,
            "columns": _json.loads(version["columns_json"]) if version else [],
            "updated_at": version["created_at"] if version else dataset_row["created_at"],
        }

    def list_datasets(self) -> dict:
        return {"datasets": [self.dataset_summary(d) for d in self.meta.list_datasets()]}

    def dataset_dependents(self, name: str) -> dict:
        """What would be affected by deleting this dataset: its own charts,
        any dashboard holding one of those charts or a KPI on this dataset,
        and any model trained on it. Used both to show a delete-confirmation
        warning and to block a non-forced delete."""
        import json as _json

        dataset_row = self._dataset_row(name)
        charts = [dict(c) for c in self.meta.list_charts() if c["dataset_id"] == dataset_row["id"]]
        chart_ids = {c["id"] for c in charts}
        dashboards = []
        for d in self.meta.list_dashboards():
            full = self.meta.get_dashboard(d["id"])
            spec = _json.loads(full["spec_json"]) if full else {}
            hits = [item for item in spec.get("items", [])
                    if (item.get("type") == "chart" and item.get("chart_id") in chart_ids)
                    or (item.get("type") == "kpi" and item.get("dataset") == name)]
            if hits:
                dashboards.append({"id": d["id"], "name": d["name"], "items": len(hits)})
        models = [dict(m) for m in self.meta.list_models(dataset_row["id"])]
        return {
            "dataset": name,
            "charts": [{"id": c["id"], "name": c["name"]} for c in charts],
            "dashboards": dashboards,
            "models": [{"id": m["id"], "name": m.get("name") or f"model {m['id']}"} for m in models],
            "has_dependents": bool(charts or dashboards or models),
        }

    def dataset_delete(self, name: str, force: bool = False, source: str = "ui") -> dict:
        """Drop a dataset entirely: every version's DuckDB table, its view,
        and its metadata row (which cascades to versions/quality/charts/models
        via ON DELETE CASCADE). Dashboards aren't touched — dashboard_get()
        already tolerates a missing chart/dataset — but a chart or dashboard
        that depended on this dataset stops working, so unless `force` is
        set, dependents block the delete with a clear list to warn the user."""
        dataset_row = self._dataset_row(name)
        deps = self.dataset_dependents(name)
        if deps["has_dependents"] and not force:
            raise ValueError(
                f"dataset {name!r} has dependents: {len(deps['charts'])} chart(s), "
                f"{len(deps['dashboards'])} dashboard(s), {len(deps['models'])} model(s). "
                "Pass force=true to delete anyway."
            )

        def do():
            with self._dataset_lock(dataset_row["id"]):
                if self.meta.get_dataset_by_id(dataset_row["id"]) is None:
                    return {"ok": True, "deleted": name, "dependents": deps, "_log_summary": f"deleted {name!r}"}
                for v in [*self.meta.list_versions(dataset_row["id"]), *self.meta.list_kept_versions(dataset_row["id"])]:
                    self.engine.drop_table(v["table_name"])
                self.engine.drop_view(name)
                self.meta.delete_dataset(dataset_row["id"])
            return {"ok": True, "deleted": name, "dependents": deps, "_log_summary": f"deleted {name!r}"}

        return self._log("dataset_delete", source, name, {"force": force}, do)

    # ---- ingestion ----------------------------------------------------------
    def _finish_ingest(self, name: str, source_id: Optional[int], select_sql: str, row_count: int,
                        columns: list[dict], op: str, options: dict, extra: dict,
                        probe_table: Optional[str] = None) -> dict:
        dataset_row = self.meta.get_dataset(name)
        if dataset_row is not None:
            # Ingesting under a name that is taken used to rename the new data
            # onto the existing dataset's version-0 table -- dropping it -- and
            # then fail on the version row (HTTP 500), leaving that dataset's
            # original data replaced. Seen live when an assistant retried an
            # ingest. Refuse before touching anything.
            if probe_table:
                self.engine.drop_table(probe_table)
            raise DataError(
                f"a dataset named {name!r} already exists. Use data_refresh to reload its source, "
                "pick another name, or delete it first."
            )
        dataset_id = self.meta.add_dataset(name, source_id)
        table_name = f"ds_{dataset_id}_v0"
        if probe_table:
            # the data is already materialized (ingestion scanned the source once); just rename it
            self.engine.rename_table(probe_table, table_name)
        else:
            row_count, columns = self.engine.materialize(table_name, select_sql)
        self.meta.add_version(dataset_id, 0, None, op, options, select_sql, table_name, row_count, columns)
        self.meta.set_current_version(dataset_id, 0)
        row = self.meta.get_dataset_by_id(dataset_id)
        self.engine.set_view(name, table_name)
        summary = self.dataset_summary(row)
        summary["_log_summary"] = f"ingested {name!r}: {row_count} rows, {len(columns)} columns"
        summary.update(extra)
        return summary

    def ingest_file(self, path: str, name: Optional[str] = None, options: Optional[dict] = None,
                     source: str = "ui") -> dict:
        options = dict(options or {})
        p = Path(hl_paths.clean_user_path(path)).expanduser()  # pasted quotes of any kind ("Copy as path") are removed
        if not p.is_absolute():
            p = (self.config.data_dir / p).resolve()
        if not p.exists():
            raise DataError(f"path does not exist: {p}")
        if p.is_file():
            problem = hl_paths.unsafe_file(p, data_dir=self.config.data_dir, allow_data_subdir=OWN_DATA_FOLDERS, lang="en")
            if problem:
                raise DataError(problem)
        suffix = p.suffix.lower()

        def do():
            dataset_name = slugify_name(name or p.stem)
            workbook_snapshot = workbook_export.inventory(p) if suffix in (".xlsx", ".xlsm") else None
            source_options = {**options, **({"workbook_snapshot": workbook_snapshot} if workbook_snapshot else {})}
            source_id = self.meta.add_source(dataset_name, suffix.lstrip("."), str(p), source_options)
            if suffix in (".csv", ".tsv", ".txt"):
                result = self.engine.ingest_delimited(p, options, source_col=options.get("source_column"))
                return self._finish_ingest(dataset_name, source_id, result.select_sql, result.row_count,
                                            result.columns, "ingest", options, result.extra,
                                            probe_table=result.table_name)
            if suffix == ".parquet":
                result = self.engine.ingest_parquet(p)
                return self._finish_ingest(dataset_name, source_id, result.select_sql, result.row_count,
                                            result.columns, "ingest", options, result.extra,
                                            probe_table=result.table_name)
            if suffix in (".json", ".ndjson", ".jsonl"):
                result = self.engine.ingest_json(p, options)
                return self._finish_ingest(dataset_name, source_id, result.select_sql, result.row_count,
                                            result.columns, "ingest", options, result.extra,
                                            probe_table=result.table_name)
            if suffix in (".xlsx", ".xlsm"):
                sheets = self.engine.ingest_excel(p, options)
                if workbook_snapshot and workbook_export.sha256_file(p) != workbook_snapshot["sha256"]:
                    for _, result in sheets:
                        self.engine.drop_table(result.table_name)
                    raise DataError("source workbook changed while it was being ingested; ingest it again")
                out = []
                for sheet_name, result in sheets:
                    dname = slugify_name(f"{dataset_name}__{sheet_name}") if len(sheets) > 1 else dataset_name
                    sheet_options = {**options, "sheet": sheet_name,
                                     "skip_rows": options.get("skip_rows", result.extra.get("skip_rows_detected", 0))}
                    sheet_extra = dict(result.extra)
                    if workbook_snapshot:
                        sheet_extra["workbook_snapshot"] = {"sha256": workbook_snapshot["sha256"],
                                                             "bytes": workbook_snapshot["bytes"],
                                                             "sheet_count": workbook_snapshot["sheet_count"],
                                                             "package_part_count": workbook_snapshot["package_part_count"]}
                    out.append(self._finish_ingest(dname, source_id, result.select_sql, result.row_count,
                                                     result.columns, "ingest", sheet_options, sheet_extra,
                                                     probe_table=result.table_name))
                return out[0] if len(out) == 1 else {"datasets": out,
                                                        "_log_summary": f"ingested {len(out)} sheet(s) from {p.name}"}
            if suffix in (".sqlite", ".db", ".sqlite3"):
                tables = self.engine.ingest_sqlite(p, options)
                out = []
                for table_name_src, result in tables:
                    dname = slugify_name(f"{dataset_name}__{table_name_src}") if len(tables) > 1 else dataset_name
                    out.append(self._finish_ingest(dname, source_id, result.select_sql, result.row_count,
                                                     result.columns, "ingest", {**options, "table": table_name_src}, result.extra,
                                                     probe_table=result.table_name))
                return out[0] if len(out) == 1 else {"datasets": out,
                                                        "_log_summary": f"ingested {len(out)} table(s) from {p.name}"}
            raise DataError(f"unsupported file type: {suffix or '(none)'}")

        return self._log("ingest", source, name, {"path": str(p), "options": options},
                          lambda: self.run_heavy(do, timeout=MAX_INGEST_TIMEOUT_S))

    def ingest_folder(self, path: str, name: Optional[str] = None, glob: str = "*.csv", source: str = "ui") -> dict:
        p = Path(hl_paths.clean_user_path(path)).expanduser()
        if not p.is_absolute():
            p = (self.config.data_dir / p).resolve()
        if not p.is_dir():
            raise DataError(f"not a folder: {p}")
        problem = hl_paths.unsafe_folder(p, data_dir=self.config.data_dir, allow_data_subdir=OWN_DATA_FOLDERS, lang="en")
        if problem:
            raise DataError(problem)

        def do():
            dataset_name = slugify_name(name or p.name)
            source_id = self.meta.add_source(dataset_name, "folder", str(p), {"glob": glob})
            result = self.engine.ingest_folder(p, glob)
            return self._finish_ingest(dataset_name, source_id, result.select_sql, result.row_count,
                                        result.columns, "ingest", {"glob": glob}, result.extra,
                                        probe_table=result.table_name)

        return self._log("ingest", source, name, {"path": str(p), "glob": glob},
                          lambda: self.run_heavy(do, timeout=MAX_INGEST_TIMEOUT_S))

    def _download(self, url: str, dest: Path) -> None:
        """Save what ``url`` serves at ``dest``: through the hub when it answers, else with the shared polite fetcher. Either way
        private and loopback addresses are refused (also after a redirect), the download is capped at ``MAX_URL_BYTES`` and a
        failure says why."""
        if not url.startswith(("http://", "https://")):
            raise DataError("only http(s) URLs are supported")
        res = fam_web.fetch_or_local(url, local_fetcher=self.web_fetcher, accept="any", max_bytes=MAX_URL_BYTES,
                                     respect_robots=False, timeout=URL_TIMEOUT_S)
        if not res.get("ok"):
            raise DataError(f"could not download {url}: {res.get('error') or 'unknown error'}")
        if res.get("truncated"):
            raise DataError(f"{url} is larger than {MAX_URL_BYTES // (1024 * 1024)} MB; download it and ingest the file instead")
        body = res.get("body")
        if body is None and res.get("body_omitted"):  # a body the hub does not inline: it saves it in a folder we chose
            big = fam_web.fetch_file(url, dest_dir=str(dest.parent), max_bytes=MAX_URL_BYTES, timeout=120)
            if not big.get("ok") or not big.get("path"):
                raise DataError(f"could not download {url}: {big.get('error') or 'unknown error'}")
            shutil.move(str(big["path"]), str(dest))
            return
        if body is None:
            raise DataError(f"{url} returned no content")
        dest.write_bytes(body)

    def ingest_url(self, url: str, name: Optional[str] = None, fmt: str = "csv", options: Optional[dict] = None,
                    source: str = "ui") -> dict:
        options = dict(options or {})
        if not url.startswith(("http://", "https://")):
            raise DataError("only http(s) URLs are supported")

        def do():
            dataset_name = slugify_name(name or url.rsplit("/", 1)[-1].split("?")[0] or "url_dataset")
            suffix = ".json" if fmt == "json" else ".csv"
            tmp_path = self.engine.cache_dir / f"__url_{secrets.token_hex(6)}{suffix}"
            try:
                self._download(url, tmp_path)
                source_id = self.meta.add_source(dataset_name, f"url_{fmt}", url, options)
                if fmt == "json":
                    result = self.engine.ingest_json(tmp_path, options)
                else:
                    result = self.engine.ingest_delimited(tmp_path, options)
                return self._finish_ingest(dataset_name, source_id, result.select_sql, result.row_count,
                                            result.columns, "ingest", {**options, "url": url}, result.extra,
                                            probe_table=result.table_name)
            finally:
                tmp_path.unlink(missing_ok=True)

        return self._log("ingest", source, name, {"url": url, "fmt": fmt},
                          lambda: self.run_heavy(do, timeout=MAX_INGEST_TIMEOUT_S))

    def ingest_text(self, text: str, name: str, fmt: str = "csv", options: Optional[dict] = None,
                     source: str = "ui") -> dict:
        options = dict(options or {})

        def do():
            dataset_name = slugify_name(name)
            source_id = self.meta.add_source(dataset_name, f"paste_{fmt}", "(pasted text)", options)
            result = self.engine.ingest_pasted_text(text, fmt, options)
            return self._finish_ingest(dataset_name, source_id, result.select_sql, result.row_count,
                                        result.columns, "ingest", options, result.extra,
                                        probe_table=result.table_name)

        return self._log("ingest", source, name, {"fmt": fmt, "chars": len(text)}, do)

    def ingest_hoard(self, app: Optional[str] = None, tool: Optional[str] = None, args: Optional[dict] = None,
                      list_path: Optional[str] = None, name: Optional[str] = None, preset: Optional[str] = None,
                      options: Optional[dict] = None, source: str = "ui") -> dict:
        """Ingest the records another app returns from one of its tools (called through the hub).

        A dataset that already came from the same app and tool gets a NEW VERSION (op "ingest") on top of its
        current one, so undo returns to the previous snapshot; any other taken name is refused, as for every ingest."""
        spec = hoard_source.resolve_spec(preset, app, tool, args, list_path, options)
        base = hoard_source.PRESETS.get(preset or "", {})
        dataset_name = slugify_name(name or base.get("name") or f"{spec['app']}_{spec['tool']}")

        def do():
            fetched = hoard_source.fetch(spec)
            rows = fetched["rows"]
            if not rows:
                raise DataError(f"{spec['app']}.{spec['tool']} returned no records")
            tmp_path = self.engine.cache_dir / f"__hoard_{secrets.token_hex(6)}.ndjson"
            import json as _json

            tmp_path.write_text("\n".join(_json.dumps(r, ensure_ascii=False, default=str) for r in rows), encoding="utf-8")
            try:
                result = self.engine.ingest_json(tmp_path, {})
            finally:
                tmp_path.unlink(missing_ok=True)
            used = {**spec, "list_path": fetched["list_path"] or spec["list_path"]}
            extra = {"from": f"hoard://{spec['app']}/{spec['tool']}", "list_path": fetched["list_path"], "pages": fetched["pages"],
                     "truncated": fetched["truncated"], "unverified": bool(base) and not base.get("verified", True)}
            if "provenance" in fetched:
                extra["provenance"] = fetched["provenance"]
            version_options = {**used, **({"provenance": extra["provenance"]} if "provenance" in extra else {})}
            existing = self.meta.get_dataset(dataset_name)
            existing_source = self.meta.get_source(existing["source_id"]) if existing and existing["source_id"] else None
            if existing is not None and existing_source is not None and existing_source["kind"] == "hoard":
                old = _json_loads(existing_source["options_json"])
                if (old.get("app"), old.get("tool")) == (spec["app"], spec["tool"]):
                    return self._add_ingest_version(existing, result, version_options, extra)
            source_id = self.meta.add_source(dataset_name, "hoard", f"hoard://{spec['app']}/{spec['tool']}", used)
            return self._finish_ingest(dataset_name, source_id, result.select_sql, result.row_count, result.columns,
                                        "ingest", version_options, extra, probe_table=result.table_name)

        return self._log("ingest", source, dataset_name, {"hoard": {k: spec[k] for k in ("app", "tool", "args", "list_path")}},
                          lambda: self.run_heavy(do, timeout=MAX_INGEST_TIMEOUT_S))

    def _add_ingest_version(self, dataset_row: sqlite3.Row, result, used: dict, extra: dict) -> dict:
        """A re-run of a hoard ingest: the fresh records become the next version of the same dataset."""
        with self._dataset_lock(dataset_row["id"]):
            fresh = self.meta.get_dataset_by_id(dataset_row["id"])
            if fresh is None:
                self.engine.drop_table(result.table_name)
                raise NotFoundError(f"dataset {dataset_row['name']!r} no longer exists")
            current = self._version_row(fresh)
            self.retire(self.meta.delete_versions_after(fresh["id"], current["version"]))
            new_version = max(r["version"] for r in self.meta.list_versions(fresh["id"])) + 1
            table = f"ds_{fresh['id']}_v{new_version}"
            self.engine.rename_table(result.table_name, table)
            self.meta.add_version(fresh["id"], new_version, current["version"], "ingest", used, result.select_sql, table,
                                   result.row_count, result.columns)
            self.meta.set_current_version(fresh["id"], new_version)
            if fresh["source_id"]:
                self.meta.touch_source(fresh["source_id"])
            row = self.meta.get_dataset_by_id(fresh["id"])
        self._refresh_view(row)
        summary = self.dataset_summary(row)
        summary.update(extra)
        summary["new_version"] = new_version
        summary["_log_summary"] = f"re-ingested {row['name']!r} from {extra['from']}: v{new_version}, {result.row_count} rows"
        return summary

    def retire(self, versions) -> None:
        """Drop the tables of versions that are no longer part of a history. The ones another app holds figures of (handed
        over, or the source of a published figure) are kept aside, so that the rows it cites still open."""
        published = self.meta.published_revisions() if versions else set()
        for v in versions:
            if v["handed_at"] or str(v["id"]) in published:
                kept = f"ds_{v['dataset_id']}_r{v['id']}"
                try:
                    self.engine.materialize(kept, f'SELECT * FROM "{v["table_name"]}"')
                except DataError:           # its table is already gone: nothing to keep
                    log.warning("the table of revision %s could not be kept", v["id"])
                else:
                    for old in self.meta.keep_version(v, kept):
                        self.engine.drop_table(old["table_name"])
            self.engine.drop_table(v["table_name"])

    def revision(self, dataset_name: str, revision_id: int, limit: int = 200) -> dict:
        """The rows of one version by its id, also when the history has been rebuilt since (then ``retired_at`` says when)."""
        dataset_row = self._dataset_row(dataset_name)
        with self._dataset_lock(dataset_row["id"]):
            v = self.meta.get_revision(revision_id, dataset_row["id"])
            if v is None:
                raise NotFoundError("This dataset revision is no longer available")
            result = self.engine.query(f'SELECT * FROM "{v["table_name"]}"', limit=limit)
        retired = {"retired_at": v["retired_at"]} if "retired_at" in v.keys() else {}
        return {**result, "dataset": dataset_row["name"], "version": v["version"], "row_count_total": v["row_count"], **retired}

    def refresh(self, dataset_name: str, source: str = "ui", check_quality: bool = True) -> dict:
        dataset_row = self._dataset_row(dataset_name)
        source_row = self.meta.get_source(dataset_row["source_id"]) if dataset_row["source_id"] else None
        if source_row is None:
            raise DataError(f"dataset {dataset_name!r} has no re-ingestable source")

        def do():
            import json as _json

            with self._dataset_lock(dataset_row["id"]):
                fresh = self.meta.get_dataset_by_id(dataset_row["id"])
                if fresh is None:
                    raise NotFoundError(f"dataset {dataset_row['name']!r} no longer exists")
                options = _json.loads(source_row["options_json"] or "{}")
                kind, path = source_row["kind"], source_row["path"]
                p = Path(path)
                # capture the recorded recipe (every step up to the current tip) before wiping history --
                # `fresh`, re-read under the lock, so a step applied while this call was queued isn't lost
                old_steps = [{"op": v["op"], "params": _json.loads(v["params_json"]), "id": recipes.step_id(v)}
                              for v in self.meta.list_versions(fresh["id"])
                              if v["op"] != "ingest" and v["version"] <= fresh["current_version"]]
                if kind in ("csv", "tsv", "txt"):
                    result = self.engine.ingest_delimited(p, options)
                elif kind == "parquet":
                    result = self.engine.ingest_parquet(p)
                elif kind in ("json", "ndjson", "jsonl"):
                    result = self.engine.ingest_json(p, options)
                elif kind == "table":
                    result, options = tables.read_again(self, options)
                    self.meta.set_source_options(source_row["id"], options)
                elif kind == "hoard":
                    fetched = hoard_source.fetch(hoard_source.resolve_spec(None, options.get("app"), options.get("tool"), options.get("args"),
                                                                            options.get("list_path"), options))
                    if not fetched["rows"]:
                        raise DataError("the source app returned no records")
                    options.pop("provenance", None)
                    if "provenance" in fetched:
                        options["provenance"] = fetched["provenance"]
                    tmp_path = self.engine.cache_dir / f"__refresh_{secrets.token_hex(6)}.ndjson"
                    tmp_path.write_text("\n".join(_json.dumps(r, ensure_ascii=False, default=str) for r in fetched["rows"]), encoding="utf-8")
                    try:
                        result = self.engine.ingest_json(tmp_path, {})
                    finally:
                        tmp_path.unlink(missing_ok=True)
                elif kind.startswith("url_"):
                    fmt = "json" if kind.endswith("json") else "csv"
                    tmp_path = self.engine.cache_dir / f"__refresh_{secrets.token_hex(6)}.{fmt}"
                    try:
                        self._download(path, tmp_path)
                        result = self.engine.ingest_json(tmp_path, options) if fmt == "json" \
                            else self.engine.ingest_delimited(tmp_path, options)
                    finally:
                        tmp_path.unlink(missing_ok=True)
                else:
                    raise DataError(f"source kind {kind!r} cannot be refreshed directly; re-ingest it manually")

                # wipe the old version history (dropping its tables) and rebuild from the fresh raw data
                self.retire(self.meta.delete_all_versions(fresh["id"]))
                new_table = f"ds_{fresh['id']}_v0"
                row_count, columns = result.row_count, result.columns
                self.engine.rename_table(result.table_name, new_table)
                self.meta.add_version(fresh["id"], 0, None, "ingest", options, result.select_sql,
                                       new_table, row_count, columns)
                self.meta.set_current_version(fresh["id"], 0)
                self.meta.touch_source(source_row["id"])
                # replay the recorded recipe (every step after the original ingest) on the fresh raw data
                replayed = 0
                current_version = 0
                for step in old_steps:
                    new_version = current_version + 1
                    prev_table = self.meta.get_version(fresh["id"], current_version)["table_name"]
                    new_table_v = f"ds_{fresh['id']}_v{new_version}"
                    try:
                        select_sql, rc, cols = self.engine.apply_step(prev_table, new_table_v, step["op"], step["params"],
                                                                        self._resolve_table_by_name)
                    except (DataError, StepError):
                        break  # a step no longer applies to the refreshed shape: stop replay here, keep what worked
                    self.meta.add_version(fresh["id"], new_version, current_version, step["op"],
                                            step["params"], select_sql, new_table_v, rc, cols, step_id=step["id"])
                    self.meta.set_current_version(fresh["id"], new_version)
                    current_version = new_version
                    replayed += 1
                row = self.meta.get_dataset_by_id(fresh["id"])
            self._refresh_view(row)
            summary = self.dataset_summary(row)
            summary["_log_summary"] = f"refreshed {dataset_row['name']!r}: {row_count} raw rows, replayed {replayed} step(s)"
            summary["steps_replayed"] = replayed
            if check_quality and self.meta.list_rules(row["id"]):
                try:
                    quality = self.quality_run(row["name"], source=source)
                    failures = [r for r in quality["results"] if not r["passed"]]
                    summary["quality"] = {
                        "version": quality["version"],
                        "checked_rules": len(quality["results"]),
                        "passed_rules": len(quality["results"]) - len(failures),
                        "failed_rules": [{"rule_id": r["rule_id"], "name": r["name"], "kind": r["kind"],
                                          "failed": r["failed"], "sample": r["sample"][:3],
                                          "message": r["message"]} for r in failures],
                    }
                except (DataError, StepError, QualityError) as exc:
                    summary["quality"] = {"error": str(exc), "checked_rules": 0}
            return summary

        return self._log("refresh", source, dataset_row["name"], {"check_quality": check_quality},
                         lambda: self.run_heavy(do, timeout=MAX_INGEST_TIMEOUT_S))

    # ---- profile / preview / query ------------------------------------------
    def profile(self, dataset_name: str, version: Optional[int] = None) -> dict:
        dataset_row = self._dataset_row(dataset_name)
        v = self._version_row(dataset_row, version)
        import json as _json

        columns = _json.loads(v["columns_json"])
        prof = self.engine.profile_table(v["table_name"], columns, v["row_count"])
        return {"dataset": dataset_row["name"], "version": v["version"], "row_count": v["row_count"],
                "columns": columns, "profile": prof}

    # ---- business terms from the central memory (read-only suggestions) ------
    def _local_catalog(self) -> dict[str, list[dict]]:
        """Every dataset's current columns (name, type), for matching terms and finding join partners."""
        import json as _json

        out: dict[str, list[dict]] = {}
        for row in self.meta.list_datasets():
            version = self.meta.get_version(row["id"], row["current_version"])
            if version is not None:
                out[row["name"]] = _json.loads(version["columns_json"])
        return out

    def ontology_for(self, dataset_name: str, version: Optional[int] = None) -> dict:
        """The ``ontology`` block of a dataset: matched columns, the tables it looks like, joins and metrics from
        the central memory's ratified ontology. Never raises for the memory: ``status`` says ok/off/unavailable."""
        import json as _json

        dataset_row = self._dataset_row(dataset_name)
        if self.ontology.setting()["value"] == "off":
            return {"status": "off", "setting": "off"}
        v = self._version_row(dataset_row, version)
        return self.ontology.annotate(dataset_row["name"], _json.loads(v["columns_json"]), self._local_catalog())

    def data_terms(self, dataset: Optional[str] = None, term: Optional[str] = None, limit: int = 50) -> dict:
        """Terms of the central memory's ontology that apply to a dataset, the local datasets where a term
        appears, or every ratified term with where it appears. Read-only, no analysis record."""
        if dataset is not None and term is not None:
            raise DataError("give dataset or term, not both")
        name = self._dataset_row(dataset)["name"] if dataset is not None else None
        if self.ontology.setting()["value"] == "off":
            return {"status": "off", "setting": "off"}
        return self.ontology.terms(self._local_catalog(), dataset=name, term=term, limit=limit)

    def publish_dataset(self, dataset_name: str, version: Optional[int] = None) -> dict:
        from .open_uri import dataset_uri
        from .hoard_link import fam_know

        dataset = self._dataset_row(dataset_name)
        snapshot = self._version_row(dataset, version)
        columns = [{"name": column["name"], "type": column["type"]} for column in json.loads(snapshot["columns_json"])]
        uri = dataset_uri(dataset["id"])
        item = {
            "uri": uri, "kind": "dataset", "title": dataset["name"], "by_app": "nightingale",
            "scope": {"sphere": "personal"},
            "source": {"uri": uri, "record_type": "datasets"},
            "valid_from": snapshot["created_at"],
            "meta": {"dataset_version": snapshot["version"], "columns": columns, "row_count": snapshot["row_count"]},
        }
        from .knowledge_status import record_publication

        digest = hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()
        sent = record_publication(uri, fam_know.remember(item, idempotency_key=f"nightingale:dataset:{digest}", timeout_s=8))
        return {**sent, "uri": uri}

    def knowledge_catalog(self, export: bool = False) -> dict:
        """The datasets as a catalog source for the central memory: one table per dataset with its current columns
        and inferred types, and the declaration its catalog accepts. With ``export`` the schema-only SQLite file
        (no rows, no values) and the declaration are (re)written under ``<data-dir>/knowledge/``. Never contacts the
        central memory."""
        catalog = self._local_catalog()
        if not export:
            info = knowledge_catalog.describe(catalog, self.config.data_dir)
            target = Path(info["path"])
            return {**info, "exported": False, "status": "ok" if info["catalog"] else "empty",
                    "export_exists": target.is_file()}
        try:
            return knowledge_catalog.export(catalog, self.config.data_dir)
        except OSError as exc:
            raise DataError(str(exc)) from exc

    def column_frequencies(self, dataset_name: str, column: str, version: Optional[int] = None,
                           offset: int = 0, limit: int = 50) -> dict:
        import json

        dataset = self._dataset_row(dataset_name)
        with self._dataset_lock(dataset["id"]):
            v = self._version_row(dataset, version)
            columns = json.loads(v["columns_json"])
            selected = next((c for c in columns if c["name"] == column), None)
            if selected is None:
                raise DataError(f"column not found in version {v['version']}: {column}")
            return {"dataset": dataset["name"], "version": v["version"], "column": column,
                    "type": selected["type"], "value_format": "DuckDB VARCHAR; NULL is explicit",
                    **self.engine.column_frequencies(v["table_name"], column, offset, limit)}

    def correlation(self, dataset_name: str) -> dict:
        dataset_row = self._dataset_row(dataset_name)
        v = self._version_row(dataset_row)
        import json as _json

        columns = [c["name"] for c in _json.loads(v["columns_json"])
                   if c["type"].upper().split("(")[0] in
                   ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "DOUBLE", "FLOAT", "DECIMAL", "REAL")]
        if len(columns) < 2:
            raise DataError("need at least 2 numeric columns for a correlation matrix")
        return self.engine.correlation_matrix(v["table_name"], columns)

    def compare_versions(self, dataset_name: str, version_a: int = 0, version_b: Optional[int] = None) -> dict:
        dataset = self._dataset_row(dataset_name)
        with self._dataset_lock(dataset["id"]):
            left = self.profile(dataset_name, version_a)
            right = self.profile(dataset_name, version_b)
        names = list(dict.fromkeys([column["name"] for column in left["columns"] + right["columns"]]))
        metrics = ("type", "nulls", "nulls_pct", "distinct_approx", "min", "max", "mean", "median")
        columns = []
        for name in names:
            before = {key: value for key, value in left["profile"].get(name, {}).items() if key in metrics} or None
            after = {key: value for key, value in right["profile"].get(name, {}).items() if key in metrics} or None
            status = "added" if before is None else "removed" if after is None else "type_changed" if before["type"] != after["type"] else "shared"
            columns.append({"name": name, "status": status, "before": before, "after": after,
                            "profile_changed": before != after,
                            "nulls_delta": after["nulls"] - before["nulls"] if before and after else None,
                            "distinct_approx_delta": after["distinct_approx"] - before["distinct_approx"] if before and after else None})
        return {"dataset": left["dataset"],
                "a": {"version": left["version"], "row_count": left["row_count"], "column_count": len(left["columns"])},
                "b": {"version": right["version"], "row_count": right["row_count"], "column_count": len(right["columns"])},
                "row_delta": right["row_count"] - left["row_count"], "column_delta": len(right["columns"]) - len(left["columns"]),
                "added_columns": [column["name"] for column in columns if column["status"] == "added"],
                "removed_columns": [column["name"] for column in columns if column["status"] == "removed"],
                "type_changed_columns": [column["name"] for column in columns if column["status"] == "type_changed"],
                "columns": columns,
                "comparison_kind": "column_profiles", "distinct_kind": "approximate",
                "row_alignment": False}

    def compare_rows(self, dataset_name: str, version_a: int = 0, version_b: Optional[int] = None,
                     columns: Optional[list[str]] = None, offset_a: int = 0, offset_b: int = 0, limit: int = 50) -> dict:
        """Multiset difference on explicitly comparable columns; never align guessed row identities."""
        import json

        dataset = self._dataset_row(dataset_name)
        with self._dataset_lock(dataset["id"]):
            dataset = self._dataset_row(dataset_name)
            a, b = self._version_row(dataset, version_a), self._version_row(dataset, version_b)
            schema_a, schema_b = json.loads(a["columns_json"]), json.loads(b["columns_json"])
            types_a = {column["name"]: column["type"] for column in schema_a}
            types_b = {column["name"]: column["type"] for column in schema_b}
            eligible = [name for name in types_a if name in types_b and types_a[name] == types_b[name]]
            requested = set(eligible if columns is None else columns)
            if requested - set(eligible):
                raise DataError("Choose columns present with the same type in both versions: " + ", ".join(eligible))
            selected = [name for name in eligible if name in requested]
            if offset_a < 0 or offset_b < 0 or not 1 <= limit <= 1000:
                raise DataError("Offsets must be nonnegative and limit must be 1–1000, as for dataset previews")
            omitted = [{"name": name, "type_a": types_a.get(name), "type_b": types_b.get(name),
                        "reason": "missing_in_a" if name not in types_a else "missing_in_b" if name not in types_b
                        else "type_changed" if types_a[name] != types_b[name] else "not_selected"}
                       for name in dict.fromkeys([*types_a, *types_b]) if name not in selected]
            result = {"dataset": dataset["name"], "a": {"version": a["version"], "row_count": a["row_count"]},
                      "b": {"version": b["version"], "row_count": b["row_count"]},
                      "available_columns": [{"name": name, "type": types_a[name]} for name in eligible],
                      "compared_columns": selected, "omitted_columns": omitted, "comparison_kind": "row_multiset",
                      "row_alignment": False, "value_format": "duckdb_text", "cell_char_limit": MAX_CELL_CHARS,
                      "limit": limit, "status": "compared" if selected else "no_comparable_columns"}
            if not selected:
                return {**result, "common_count": None, "only_a": None, "only_b": None}
            projection = ", ".join(q(name) for name in selected)
            left = f"SELECT {projection} FROM {q(a['table_name'])}"
            right = f"SELECT {projection} FROM {q(b['table_name'])}"
            display = ", ".join(f"CAST({q(name)} AS VARCHAR) AS {q(name)}" for name in selected)

            def difference(first, second, offset):
                sql = f"{first} EXCEPT ALL {second}"
                count = self.engine.query(f"SELECT count(*) AS n FROM ({sql})", limit=1)["rows"][0]["n"]
                # Compare native values first; format previews as text to preserve decimal precision.
                rows = self.engine.query(f"SELECT {display} FROM ({sql} ORDER BY ALL) OFFSET {offset}", limit=limit)["rows"]
                return {"count": count, "rows": rows, "offset": offset,
                        "next_offset": offset + limit if offset + limit < count else None}

            result["only_a"] = difference(left, right, offset_a)
            result["only_b"] = difference(right, left, offset_b)
            result["common_count"] = a["row_count"] - result["only_a"]["count"]
            return result

    def preview(self, dataset_name: str, version: Optional[int] = None, limit: int = 50) -> dict:
        dataset_row = self._dataset_row(dataset_name)
        v = self._version_row(dataset_row, version)
        result = self.engine.query(f'SELECT * FROM "{v["table_name"]}"', limit=limit)
        result.update({"dataset": dataset_row["name"], "version": v["version"], "row_count_total": v["row_count"]})
        return result

    def query(self, sql: str, limit: int = 200, source: str = "ui") -> dict:
        return self._log("query", source, None, {"sql": sql, "limit": limit}, lambda: self._run_query(sql, limit))

    def query_ingested(self, dataset_id: int, name: str, sql: str, limit: int) -> dict:
        from .sqlgate import gate_sql

        def run():
            gate_sql(sql)
            with self._dataset_lock(dataset_id):
                dataset = self.meta.get_dataset_by_id(dataset_id)
                version = self.meta.get_version(dataset_id, 0)
                if dataset is None or dataset["name"] != name or version is None:
                    raise DataError("The ingested dataset is unavailable. / El conjunto ingerido no está disponible.")
                snapshot = self.engine.query_snapshot(version["table_name"])
            try:
                return self.engine.query_snapshot_rows(snapshot, sql, limit)
            except DataError as exc:
                raise DataError("Query only the selected dataset as 'dataset'. "
                                "/ Consulta solo el conjunto seleccionado, con el nombre 'dataset'. "
                                f"{exc}") from exc

        return self._log("query", "agent", name, {"sql": sql[:500], "version": 0}, run)

    def _run_query(self, sql: str, limit: int) -> dict:
        from .sqlgate import gate_sql

        gate_sql(sql)
        result = self.engine.query(sql, limit=limit)
        result["_log_summary"] = f"{result['row_count']} row(s)"
        return result

    # ---- transforms ----------------------------------------------------------
    def transform_operations(self, op: Optional[str] = None, dataset_name: Optional[str] = None) -> dict:
        catalog = step_parameter_catalog()
        if op is not None and op not in catalog:
            raise DataError(f"unknown transform operation {op!r}; choose from {STEP_KINDS}")
        selected = [op] if op is not None else list(STEP_KINDS)
        result = {"read_only": True,
                  "operations": [{"op": name, **catalog[name]} for name in selected],
                  "notes": ["Parameters are JSON fields inside data_transform.params.",
                            "Every transform should be previewed before applying when the effect is uncertain.",
                            "The SQL step accepts one read-only query and uses __prev__ for the current dataset version."]}
        if dataset_name is not None:
            dataset = self._dataset_row(dataset_name)
            version = self._version_row(dataset)
            import json as _json

            result["dataset_schema"] = {
                "name": dataset["name"],
                "version": version["version"],
                "row_count": version["row_count"],
                "columns": _json.loads(version["columns_json"] or "[]"),
            }
        return result

    def transform_preview(self, dataset_name: str, op: str, params: dict, n: int = 20) -> dict:
        dataset_row = self._dataset_row(dataset_name)
        v = self._version_row(dataset_row)
        return self.engine.preview_step(v["table_name"], op, params, self._resolve_table_by_name, n=n)

    def transform_apply(self, dataset_name: str, op: str, params: dict, source: str = "ui") -> dict:
        dataset_row = self._dataset_row(dataset_name)

        def do():
            with self._dataset_lock(dataset_row["id"]):
                fresh = self.meta.get_dataset_by_id(dataset_row["id"])
                if fresh is None:
                    raise NotFoundError(f"dataset {dataset_row['name']!r} no longer exists")
                v = self._version_row(fresh)
                new_version = max(r["version"] for r in self.meta.list_versions(fresh["id"])) + 1
                new_table = f"ds_{fresh['id']}_v{new_version}"
                # a new step branching off a version that is not the tip discards the redo stack it replaces
                self.retire(self.meta.delete_versions_after(fresh["id"], v["version"]))
                select_sql, row_count, columns = self.engine.apply_step(
                    v["table_name"], new_table, op, params, self._resolve_table_by_name
                )
                self.meta.add_version(fresh["id"], new_version, v["version"], op, params, select_sql,
                                        new_table, row_count, columns)
                self.meta.set_current_version(fresh["id"], new_version)
                row = self.meta.get_dataset_by_id(fresh["id"])
            self._refresh_view(row)
            summary = self.dataset_summary(row)
            summary["_log_summary"] = f"{op} on {dataset_row['name']!r} -> v{new_version} ({row_count} rows)"
            return summary

        return self._log("transform", source, dataset_row["name"], {"op": op, "params": params}, do)

    def undo(self, dataset_name: str, steps: int = 1, source: str = "ui") -> dict:
        dataset_row = self._dataset_row(dataset_name)

        def do():
            with self._dataset_lock(dataset_row["id"]):
                fresh = self.meta.get_dataset_by_id(dataset_row["id"])
                if fresh is None:
                    raise NotFoundError(f"dataset {dataset_row['name']!r} no longer exists")
                target = max(0, fresh["current_version"] - steps)
                if self.meta.get_version(fresh["id"], target) is None:
                    raise DataError(f"no version {target} to undo to")
                self.meta.set_current_version(fresh["id"], target)
                row = self.meta.get_dataset_by_id(fresh["id"])
            self._refresh_view(row)
            summary = self.dataset_summary(row)
            summary["_log_summary"] = f"undo {dataset_row['name']!r} to v{target}"
            return summary

        return self._log("undo", source, dataset_row["name"], {"steps": steps}, do)

    def redo(self, dataset_name: str, steps: int = 1, source: str = "ui") -> dict:
        dataset_row = self._dataset_row(dataset_name)

        def do():
            with self._dataset_lock(dataset_row["id"]):
                fresh = self.meta.get_dataset_by_id(dataset_row["id"])
                if fresh is None:
                    raise NotFoundError(f"dataset {dataset_row['name']!r} no longer exists")
                versions = [v["version"] for v in self.meta.list_versions(fresh["id"])]
                target = fresh["current_version"] + steps
                if target not in versions:
                    raise DataError(f"no version {target} to redo to (latest is v{max(versions)})")
                self.meta.set_current_version(fresh["id"], target)
                row = self.meta.get_dataset_by_id(fresh["id"])
            self._refresh_view(row)
            summary = self.dataset_summary(row)
            summary["_log_summary"] = f"redo {dataset_row['name']!r} to v{target}"
            return summary

        return self._log("redo", source, dataset_row["name"], {"steps": steps}, do)

    def recipe(self, dataset_name: str, action: str = "show") -> dict:
        dataset_row = self._dataset_row(dataset_name)
        versions = self.meta.list_versions(dataset_row["id"])
        import json as _json

        steps = [{"version": v["version"], "op": v["op"], "params": _json.loads(v["params_json"]),
                   "row_count": v["row_count"], "created_at": v["created_at"], "step_id": recipes.step_id(v)}
                  for v in versions if v["version"] <= dataset_row["current_version"]]
        if action == "show":
            return {"dataset": dataset_row["name"], "current_version": dataset_row["current_version"], "steps": steps,
                    "recipe": recipes.token_of(recipes.steps_of(self, dataset_row))}
        if action == "export":
            lines = [f"-- Recipe for dataset '{dataset_row['name']}' (v0..v{dataset_row['current_version']})",
                      f"-- Exported {db.now_iso()}"]
            for v in versions:
                if v["version"] > dataset_row["current_version"]:
                    continue
                lines.append(f"\n-- step {v['version']}: {v['op']}")
                lines.append(f"CREATE OR REPLACE VIEW nightingale_v{v['version']} AS {v['sql']};")
            return {"dataset": dataset_row["name"], "sql_script": "\n".join(lines)}
        if action == "replay":
            return self.refresh(dataset_row["name"])
        raise DataError(f"unknown recipe action: {action}; choose show/export/replay")

    def lineage(self, dataset_name: str) -> dict:
        dataset_row = self._dataset_row(dataset_name)
        source_row = self.meta.get_source(dataset_row["source_id"]) if dataset_row["source_id"] else None
        return {
            "dataset": dataset_row["name"],
            "source": dict(source_row) if source_row else None,
            **self.recipe(dataset_row["name"], "show"),
        }

    def join_preview(self, dataset_name: str, other_dataset: str, on: list[dict], how: str = "left") -> dict:
        left_table = self._resolve_table_by_name(dataset_name)
        right_table = self._resolve_table_by_name(other_dataset)
        return self.engine.join_match_rate(left_table, right_table, on)

    # ---- quality ---------------------------------------------------------
    def quality_define(self, dataset_name: str, name: str, kind: str, params: dict, source: str = "ui") -> dict:
        if kind not in RULE_KINDS:
            raise QualityError(f"unknown rule kind: {kind}; choose from {RULE_KINDS}")
        dataset_row = self._dataset_row(dataset_name)

        def do():
            table = self._version_row(dataset_row)["table_name"]
            build_check(kind, table, params)  # validate params eagerly
            rule_id = self.meta.add_rule(dataset_row["id"], name, kind, params)
            return {"rule_id": rule_id, "dataset": dataset_row["name"], "name": name, "kind": kind, "params": params,
                    "_log_summary": f"defined rule {name!r} ({kind}) on {dataset_row['name']!r}"}

        return self._log("quality_define", source, dataset_row["name"], {"name": name, "kind": kind, "params": params}, do)

    def quality_run(self, dataset_name: str, rule_id: Optional[int] = None, source: str = "ui") -> dict:
        dataset_row = self._dataset_row(dataset_name)

        def do():
            import json as _json

            v = self._version_row(dataset_row)
            rules = [self.meta.get_rule(rule_id)] if rule_id else list(self.meta.list_rules(dataset_row["id"]))
            rules = [r for r in rules if r is not None]
            if not rules:
                raise QualityError("no quality rules defined for this dataset")
            results = []
            for rule in rules:
                params = _json.loads(rule["params_json"])
                check = build_check(rule["kind"], v["table_name"], params)
                if check.scalar_sql is not None:
                    value = self.engine.query(check.scalar_sql, limit=1, cell_cap=None)["rows"][0]
                    value = list(value.values())[0]
                    passed = bool(check.scalar_ok(value))
                    checked, failed, sample = 1, 0 if passed else 1, [{"value": value}]
                else:
                    failing = self.engine.query(check.failing_sql, limit=20, cell_cap=200)
                    checked = v["row_count"]
                    failed = failing["row_count"] if failing["row_count"] < 20 else \
                        self.engine.query(f"SELECT COUNT(*) AS n FROM ({check.failing_sql}) __f", limit=1)["rows"][0]["n"]
                    passed = failed == 0
                    sample = failing["rows"][:10]
                message = "passed" if passed else f"{failed} failing row(s)"
                extra: dict = {}
                if rule["kind"] == "unique" and not passed:
                    # `failed` counts every row of a duplicated group, both
                    # copies of a pair included. Asked "how many duplicate
                    # rows?", an assistant read 12 failing rows as 12
                    # duplicates (and 1,494 left) when 6 extra copies make
                    # 1,500: say both numbers so nobody has to infer them.
                    from .workbench.quality import _col_list, q as _q
                    part = ", ".join(_q(c) for c in _col_list(params))
                    agg = self.engine.query(
                        f"SELECT COUNT(*) AS g, COALESCE(SUM(n), 0) AS r FROM (SELECT COUNT(*) AS n FROM "
                        f"{_q(v['table_name'])} GROUP BY {part} HAVING COUNT(*) > 1) __d", limit=1)["rows"][0]
                    groups, in_groups = int(agg["g"]), int(agg["r"])
                    extra = {"duplicate_groups": groups, "extra_copies": in_groups - groups,
                             "rows_if_deduplicated": checked - (in_groups - groups)}
                    message = (f"{failed} rows share their values with another row: {groups} duplicate group(s), "
                               f"{in_groups - groups} extra cop(ies); {checked - (in_groups - groups)} rows after "
                               f"keeping one of each")
                self.meta.add_result(rule["id"], dataset_row["id"], v["version"], passed, checked, failed, sample, message)
                results.append({"rule_id": rule["id"], "name": rule["name"], "kind": rule["kind"], "passed": passed,
                                  "checked": checked, "failed": failed, **extra, "sample": sample, "message": message})
            n_failed = sum(1 for r in results if not r["passed"])
            return {"dataset": dataset_row["name"], "version": v["version"], "results": results,
                     "_log_summary": f"{len(results) - n_failed}/{len(results)} rule(s) passed"}

        return self._log("quality_run", source, dataset_row["name"], {"rule_id": rule_id}, do)

    def quality_report(self, dataset_name: str) -> dict:
        dataset_row = self._dataset_row(dataset_name)
        import json as _json

        rules = self.meta.list_rules(dataset_row["id"])
        out = []
        for rule in rules:
            latest = self.meta.list_results(dataset_row["id"], rule["id"], limit=1)
            out.append({"rule_id": rule["id"], "name": rule["name"], "kind": rule["kind"],
                          "params": _json.loads(rule["params_json"]),
                          "last_result": dict(latest[0]) if latest else None})
        return {"dataset": dataset_row["name"], "rules": out}

    def quality_delete(self, rule_id: int, source: str = "ui") -> dict:
        rule = self.meta.get_rule(rule_id)
        if rule is None:
            raise NotFoundError(f"unknown rule: {rule_id}")
        self.meta.delete_rule(rule_id)
        return {"ok": True, "rule_id": rule_id}

    # ---- charts / dashboards ------------------------------------------------
    def chart_create(self, dataset_name: str, kind: str, x: Optional[str] = None, y: Optional[str] = None,
                      agg: str = "sum", color: Optional[str] = None, filter: Optional[str] = None,
                      title: str = "", name: Optional[str] = None, image: bool = False,
                      source: str = "ui", lang: str = "en") -> dict:
        dataset_row = self._dataset_row(dataset_name)

        def do():
            table = self._version_row(dataset_row)["table_name"]
            spec = ChartSpec(kind=kind, dataset=dataset_row["name"], x=x, y=y, agg=agg, color=color,
                              filter=filter, title=title or f"{dataset_row['name']}: {kind}")
            data = run_chart(self.engine, table, spec)
            chart_id = self.meta.add_chart(name or spec.title, dataset_row["id"], spec.to_dict())
            out = {"chart_id": chart_id, "name": name or spec.title, "spec": spec.to_dict(),
                    "vega_lite": to_vega_lite(spec, data), "row_count": data["row_count"],
                    "_log_summary": f"chart {kind} on {dataset_row['name']!r} ({data['row_count']} rows)"}
            if image:
                png_path = self.config.charts_dir / f"chart_{chart_id}.png"
                png_bytes = render_png(spec, data, lang=lang, out_path=png_path)
                out["image_path"] = str(png_path)
                out["image_base64"] = __import__("base64").b64encode(png_bytes).decode("ascii")
            return out

        return self._log("chart", source, dataset_row["name"],
                          {"kind": kind, "x": x, "y": y, "agg": agg, "color": color}, do)

    def chart_preview(self, dataset_name: str, kind: str, x: Optional[str] = None, y: Optional[str] = None, agg: str = "sum",
                      color: Optional[str] = None, filter: Optional[str] = None, title: str = "") -> dict:
        dataset_row = self._dataset_row(dataset_name)
        spec = ChartSpec(kind=kind, dataset=dataset_row["name"], x=x, y=y, agg=agg, color=color, filter=filter, title=title or f"{dataset_row['name']}: {kind}")
        data = run_chart(self.engine, self._version_row(dataset_row)["table_name"], spec)
        return {"spec": spec.to_dict(), "vega_lite": to_vega_lite(spec, data), "row_count": data["row_count"]}

    def chart_get(self, chart_id: int, image: bool = False, lang: str = "en") -> dict:
        row = self.meta.get_chart(chart_id)
        if row is None:
            raise NotFoundError(f"unknown chart: {chart_id}")
        import json as _json

        spec = ChartSpec.from_dict(_json.loads(row["spec_json"]))
        dataset_row = self.meta.get_dataset_by_id(row["dataset_id"])
        table = self._version_row(dataset_row)["table_name"]
        data = run_chart(self.engine, table, spec)
        out = {"chart_id": chart_id, "name": row["name"], "spec": spec.to_dict(),
               "vega_lite": to_vega_lite(spec, data), "row_count": data["row_count"]}
        if image:
            png_bytes = render_png(spec, data, lang=lang)
            out["image_base64"] = __import__("base64").b64encode(png_bytes).decode("ascii")
        return out

    def chart_list(self) -> dict:
        return {"charts": [dict(c) for c in self.meta.list_charts()]}

    def chart_delete(self, chart_id: int) -> dict:
        if self.meta.get_chart(chart_id) is None:
            raise NotFoundError(f"unknown chart: {chart_id}")
        self.meta.delete_chart(chart_id)
        return {"ok": True}

    def dashboard_create(self, name: str, items: Optional[list] = None, filter: Optional[dict] = None,
                          source: str = "ui") -> dict:
        state, _ = dash_actions.normalize_state(name, {"items": items or [], "filter": filter or {}})
        spec = dash_actions.state_to_spec(state)
        dashboard_id = self.meta.add_dashboard(name, spec)
        self.meta.set_dashboard_initial(dashboard_id, state)
        return self._log("dashboard", source, None, {"action": "create", "name": name},
                          lambda: {"dashboard_id": dashboard_id, "name": name, "spec": spec, "_log_summary": f"created {name!r}"})

    def dashboard_add(self, dashboard_id: int, item: dict, source: str = "ui") -> dict:
        """Append an item: a shortcut for the ``add_item`` action (so it is logged and can be undone)."""
        result = self.dashboard_apply(dashboard_id, {"type": "add_item", "item": item}, source=source)
        return {**result, "spec": dash_actions.state_to_spec(result["state"])}

    # ---- dashboard actions (typed, logged, reversible) --------------------------------------------------
    def _dash_load(self, dashboard_id: int) -> tuple[Any, dict]:
        """The dashboard's current state. Dashboards saved before actions existed get item ids and an
        initial-state snapshot here (their migration), the first time they are touched."""
        row = self.meta.get_dashboard(dashboard_id)
        if row is None:
            raise NotFoundError(f"unknown dashboard: {dashboard_id}")
        import json as _json

        state, changed = dash_actions.normalize_state(row["name"], _json.loads(row["spec_json"]))
        if self.meta.get_dashboard_initial(dashboard_id) is None:
            self.meta.set_dashboard_initial(dashboard_id, state)
        if changed:
            self.meta.update_dashboard(dashboard_id, dash_actions.state_to_spec(state))
        return row, state

    def _dash_migrate_all(self) -> None:
        for r in self.meta.list_dashboards():
            try:
                self._dash_load(r["id"])
            except Exception:  # noqa: BLE001 - a broken old row must not stop the app from starting
                log.warning("could not migrate dashboard %s", r["id"], exc_info=True)

    def _dash_check_refs(self, item: dict) -> None:
        if item["type"] == "chart" and self.meta.get_chart(item["chart_id"]) is None:
            raise dash_actions.ActionError("unknown_chart", f"chart {item['chart_id']} does not exist "
                                           f"(saved charts: {[c['id'] for c in self.meta.list_charts()]})", "chart_id")
        if item["type"] == "kpi" and self.meta.get_dataset(item["dataset"]) is None:
            raise dash_actions.ActionError("unknown_dataset", f"dataset {item['dataset']!r} does not exist", "dataset")

    def _dash_flags(self, dashboard_id: int) -> dict:
        rows = self.meta.list_dashboard_actions(dashboard_id)
        return {"can_undo": any(not r["undone"] for r in rows), "can_redo": any(r["undone"] for r in rows)}

    def _dash_persist(self, dashboard_id: int, old_state: dict, new_state: dict) -> None:
        self.meta.update_dashboard(dashboard_id, dash_actions.state_to_spec(new_state))
        if new_state["name"] != old_state["name"]:
            self.meta.rename_dashboard(dashboard_id, new_state["name"])

    def dashboard_apply(self, dashboard_id: int, action: dict, source: str = "ui") -> dict:
        """Apply one typed action (see ``dashboard_action_schemas``), record it and return the new state. A new
        action discards the redo branch. Raises ``ActionError`` (a ``ValueError``) when it is invalid."""
        def do():
            with self._dash_lock:
                _, state = self._dash_load(dashboard_id)
                new, normalized, inverse = dash_actions.apply_action(state, action)
                touched = normalized["item"] if normalized["type"] == "add_item" else None
                if normalized["type"] == "update_item":
                    touched = next(i for i in new["items"] if i["id"] == normalized["item_id"])
                if touched is not None:
                    self._dash_check_refs(touched)
                with self.meta.db.tx():
                    self.meta.drop_undone_dashboard_actions(dashboard_id)
                    self._dash_persist(dashboard_id, state, new)
                    action_id = self.meta.add_dashboard_action(dashboard_id, normalized, inverse, source)
                return {"dashboard_id": dashboard_id, "action_id": action_id, "action": normalized, "inverse": inverse,
                        "state": new, **self._dash_flags(dashboard_id),
                        "_log_summary": _action_summary(normalized)}

        return self._log("dashboard_action", source, None, {"dashboard_id": dashboard_id, "action": action}, do)

    def _dash_step(self, dashboard_id: int, undo: bool, source: str) -> dict:
        def do():
            with self._dash_lock:
                _, state = self._dash_load(dashboard_id)
                rows = self.meta.list_dashboard_actions(dashboard_id)
                if undo:
                    todo = [r for r in rows if not r["undone"]]
                    if not todo:
                        raise dash_actions.ActionError("nothing_to_undo", "this dashboard has no action to undo")
                    row = todo[-1]
                    raw = _json_loads(row["inverse_json"])
                else:
                    todo = [r for r in rows if r["undone"]]
                    if not todo:
                        raise dash_actions.ActionError("nothing_to_redo", "this dashboard has no undone action to redo")
                    row = todo[0]
                    raw = _json_loads(row["action_json"])
                try:
                    new, _, _ = dash_actions.apply_action(state, raw)
                except dash_actions.ActionError as exc:
                    raise dash_actions.ActionError("history_conflict", f"the dashboard no longer matches its history: {exc.message}") from None
                with self.meta.db.tx():
                    self._dash_persist(dashboard_id, state, new)
                    self.meta.set_dashboard_action_undone(row["id"], undo)
                applied = _json_loads(row["inverse_json"] if undo else row["action_json"])
                return {"dashboard_id": dashboard_id, "action_id": row["id"], "applied": applied, "state": new,
                        **self._dash_flags(dashboard_id),
                        "_log_summary": ("undo: " if undo else "redo: ") + _action_summary(_json_loads(row["action_json"]))}

        return self._log("dashboard_action", source, None, {"dashboard_id": dashboard_id, "step": "undo" if undo else "redo"}, do)

    def dashboard_undo(self, dashboard_id: int, source: str = "ui") -> dict:
        return self._dash_step(dashboard_id, True, source)

    def dashboard_redo(self, dashboard_id: int, source: str = "ui") -> dict:
        return self._dash_step(dashboard_id, False, source)

    def dashboard_history(self, dashboard_id: int, limit: int = 100) -> dict:
        """The dashboard's action log, oldest first, with the undone (redo-able) tail flagged, and the state it started from."""
        with self._dash_lock:
            _, state = self._dash_load(dashboard_id)
        initial = self.meta.get_dashboard_initial(dashboard_id)
        rows = self.meta.list_dashboard_actions(dashboard_id)
        entries = [{"seq": n, "action_id": r["id"], "action": _json_loads(r["action_json"]), "inverse": _json_loads(r["inverse_json"]),
                    "summary": _action_summary(_json_loads(r["action_json"])), "source": r["source"],
                    "undone": bool(r["undone"]), "created_at": r["created_at"]} for n, r in enumerate(rows, 1)]
        return {"dashboard_id": dashboard_id, "initial_state": _json_loads(initial["state_json"]) if initial else None,
                "total": len(entries), "actions": entries[-max(1, limit):], "state": state, **self._dash_flags(dashboard_id)}

    def dashboard_action_schemas(self) -> dict:
        return dash_actions.action_schemas()

    def dashboard_get(self, dashboard_id: int) -> dict:
        row, state = self._dash_load(dashboard_id)
        spec = dash_actions.state_to_spec(state)
        rendered_items = []
        for item in spec.get("items", []):
            if item.get("type") == "chart":
                try:
                    rendered_items.append({**item, "chart": self.chart_get(item["chart_id"])})
                except NotFoundError:
                    rendered_items.append({**item, "chart": None})
            elif item.get("type") == "kpi":
                try:
                    table = self._resolve_table_by_name(item["dataset"])
                    val = self.engine.query(f"SELECT {item['expr']} AS v FROM \"{table}\"", limit=1, cell_cap=None)
                    rendered_items.append({**item, "value": val["rows"][0]["v"] if val["rows"] else None})
                except Exception as exc:  # noqa: BLE001
                    rendered_items.append({**item, "value": None, "error": str(exc)})
        return {"dashboard_id": dashboard_id, "name": row["name"], "items": rendered_items, "filter": spec.get("filter"),
                "layout": spec.get("layout"), **self._dash_flags(dashboard_id)}

    def dashboard_list(self) -> dict:
        return {"dashboards": [{"id": r["id"], "name": r["name"], "updated_at": r["updated_at"]}
                                 for r in self.meta.list_dashboards()]}

    # ---- dashboards as code ----------------------------------------------------
    def dac_semantic_get(self) -> dict:
        doc = dac_semantic.load(self.config)
        path = self.config.data_dir / "semantic.yaml"
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        return {"doc": doc, "text": text}

    def dac_semantic_put(self, text: str, source: str = "ui") -> dict:
        def do():
            doc = dac_semantic.save(self.config, text)
            issues = dac_semantic.validate(doc, self.engine)
            n_err = sum(1 for i in issues if i["level"] == "error")
            return {"doc": doc, "issues": issues, "_log_summary": f"semantic layer saved ({n_err} error(s))"}

        return self._log("dac_semantic", source, None, {"chars": len(text or "")}, do)

    def dac_semantic_validate(self, text: Optional[str] = None) -> dict:
        doc = dac_semantic.parse(text) if text is not None else dac_semantic.load(self.config)
        return {"issues": dac_semantic.validate(doc, self.engine)}

    def dac_semantic_suggest(self, dataset_name: str, source: str = "ui") -> dict:
        dataset_row = self._dataset_row(dataset_name)
        prof = self.profile(dataset_row["name"])
        doc = dac_semantic.suggest(dataset_row["name"], prof["columns"], prof["profile"], prof["row_count"])
        hints = self.ontology_for(dataset_row["name"])
        return self._log("dac_semantic_suggest", source, dataset_row["name"], {},
                          lambda: {"doc": doc, "ontology": hints,
                                   "_log_summary": f"suggested a semantic model for {dataset_row['name']!r}"})

    def dac_list(self) -> dict:
        return {"dashboards": dac_store.list_dashboards(self.config)}

    def dac_get(self, slug: str) -> dict:
        return dac_store.get(self.config, slug)

    def dac_put(self, text: str, slug: Optional[str] = None, source: str = "ui") -> dict:
        def do():
            result = dac_store.put(self.config, text, slug)
            issues = dac_spec.validate(result["doc"], dac_semantic.load(self.config))
            n_err = sum(1 for i in issues if i["level"] == "error")
            return {**result, "issues": issues, "_log_summary": f"dashboard {result['slug']!r} saved ({n_err} error(s))"}

        return self._log("dac_dashboard", source, None, {"slug": slug}, do)

    def dac_delete(self, slug: str, source: str = "ui") -> dict:
        def do():
            dac_store.delete(self.config, slug)
            return {"ok": True, "_log_summary": f"deleted code dashboard {slug!r}"}

        return self._log("dac_dashboard", source, None, {"slug": slug, "action": "delete"}, do)

    def dac_rename(self, slug: str, name: str, source: str = "ui") -> dict:
        return self._log("dac_dashboard", source, None, {"slug": slug, "action": "rename", "name": name},
                          lambda: {**dac_store.rename(self.config, slug, name), "_log_summary": f"renamed to {name!r}"})

    def dac_validate(self, slug: Optional[str] = None, text: Optional[str] = None) -> dict:
        doc = dac_spec.parse(text) if text is not None else dac_store.get(self.config, slug)["doc"]
        return {"issues": dac_spec.validate(doc, dac_semantic.load(self.config))}

    def dac_render(self, slug: str, filters: Optional[dict] = None) -> dict:
        doc = dac_store.get(self.config, slug)["doc"]
        return dac_render.render(self, doc, filters or {})

    def dac_history(self, slug: str) -> dict:
        return {"slug": slug, "history": dac_store.history(self.config, slug)}

    def dac_diff(self, slug: str, a: str, b: str) -> dict:
        return dac_store.diff(self.config, slug, a, b)

    def dac_export(self, slug: str, filters: Optional[dict] = None, source: str = "ui") -> dict:
        doc = dac_store.get(self.config, slug)["doc"]
        return self._log("dac_export", source, None, {"slug": slug},
                          lambda: {**dac_store.export_to_items(self, doc, filters or {})})

    def dac_import(self, dashboard_id: int, source: str = "ui") -> dict:
        return self._log("dac_import", source, None, {"dashboard_id": dashboard_id},
                          lambda: {**dac_store.import_from_items(self, dashboard_id), "_log_summary": "imported (best effort)"})

    # ---- models --------------------------------------------------------------
    WRITE_TO_CHOICES = ("new_dataset", "new_version", "none")

    def _model_key_columns(self, df, used: list[str]) -> list[str]:
        """Best-effort natural key column(s) for a side output dataset — a
        near-unique id-like column not already used as a model input, so a
        row in the output can still be matched back to the source. See
        `models.is_id_like`."""
        return [c for c in df.columns if c not in used and model_engine.is_id_like(df[c], len(df))]

    def _write_model_output(self, dataset_row: sqlite3.Row, v: sqlite3.Row, df, model_id: int, suffix: str,
                              op: str, key_cols: list[str], inputs: list[str], extra: dict[str, list],
                              write_to: str) -> dict:
        """Write a model's per-row output (predictions/cluster labels/anomaly
        flags). Default (`write_to="new_dataset"`) puts it in its own new
        dataset named `<source>__<suffix>_<model_id>`, holding the key/id
        columns plus the inputs plus the output — the source dataset is never
        touched. `write_to="new_version"` is the old behaviour (a new version
        of the source itself) kept as an explicit opt-in, and even then only
        ever *adds* the new column(s): it can't change an existing column's
        type, unlike the old round-trip-through-pandas implementation (a real
        bug: a DATE column came back as TIMESTAMP, a DECIMAL as DOUBLE).
        `write_to="none"` skips writing anything."""
        import pandas as pd

        if write_to not in self.WRITE_TO_CHOICES:
            raise ValueError(f"unknown write_to: {write_to!r}; choose from {self.WRITE_TO_CHOICES}")
        if write_to == "none":
            return {"write_to": "none"}
        if write_to == "new_version":
            if len(df) < v["row_count"]:
                raise model_engine.ModelError(
                    f"dataset has {v['row_count']} rows, more than fit in the {len(df)}-row training limit; "
                    "write_to='new_version' can't safely align columns back onto the source — "
                    "use the default write_to='new_dataset' instead"
                )
            extra_df = pd.DataFrame(extra)
            new_version = max(r["version"] for r in self.meta.list_versions(dataset_row["id"])) + 1
            new_table = f"ds_{dataset_row['id']}_v{new_version}"
            row_count, columns = self.engine.append_columns(v["table_name"], new_table, extra_df)
            self.meta.add_version(dataset_row["id"], new_version, v["version"], op,
                                    {"model_id": model_id}, f"({op})", new_table, row_count, columns)
            self.meta.set_current_version(dataset_row["id"], new_version)
            self._refresh_view(self.meta.get_dataset_by_id(dataset_row["id"]))
            return {"write_to": "new_version", "dataset": dataset_row["name"], "version": new_version}
        # default: a separate dataset, source untouched. The carried source
        # columns are selected straight from the source table in DuckDB (not
        # from the in-memory `df`), so they keep their exact type (a DATE
        # stays a DATE, a DECIMAL stays a DECIMAL) instead of being re-typed
        # by a round trip through pandas -- only the new columns in `extra`
        # (the model's own output) come from pandas.
        carried = [c for c in dict.fromkeys([*key_cols, *inputs]) if c in df.columns]
        extra_df = pd.DataFrame(extra)
        out_name = slugify_name(f"{dataset_row['name']}__{suffix}_{model_id}")
        out_id = self.meta.add_dataset(out_name, None)
        out_table = f"ds_{out_id}_v0"
        row_count, columns = self.engine.select_columns_with_extra(v["table_name"], out_table, carried, extra_df)
        self.meta.add_version(out_id, 0, None, op, {"model_id": model_id, "source_dataset": dataset_row["name"]},
                                f"({op})", out_table, row_count, columns)
        self.meta.set_current_version(out_id, 0)
        self.engine.set_view(out_name, out_table)
        return {"write_to": "new_dataset", "dataset": out_name}

    def model_train(self, dataset_name: str, target: str, features: Optional[list[str]] = None,
                     task: Optional[str] = None, algorithm: Optional[str] = None, test_size: float = 0.2,
                     seed: int = 42, write_to: str = "new_dataset", name: Optional[str] = None,
                     source: str = "ui") -> dict:
        dataset_row = self._dataset_row(dataset_name)

        def do():
            v = self._version_row(dataset_row)
            df = self.engine.to_dataframe(v["table_name"], limit=MAX_CHART_ROWS_FOR_DF)
            result = model_engine.train_supervised(df, target, features, task, algorithm, test_size, seed)
            model_id = self.meta.add_model(name or f"{dataset_row['name']}_{result['algorithm']}", dataset_row["id"],
                                             v["version"], result["task"], target, result["features"],
                                             {"algorithm": result["algorithm"], "test_size": test_size},
                                             result["metrics"], seed, None)
            out = {"model_id": model_id, **{k: v2 for k, v2 in result.items() if k != "predictions"},
                    "_log_summary": f"trained {result['task']} ({result['algorithm']}) on {dataset_row['name']!r}"}
            pred_col = f"predicted_{target}"
            write_result = self._write_model_output(
                dataset_row, v, df, model_id, "model", "model_predict",
                key_cols=self._model_key_columns(df, [*result["features"], target]),
                inputs=[*result["features"], target],
                extra={pred_col: result["predictions"]}, write_to=write_to,
            )
            out.update(write_result)
            out["prediction_column"] = pred_col
            return out

        return self._log("model", source, dataset_row["name"], {"target": target, "algorithm": algorithm},
                          lambda: self.run_heavy(do, timeout=MAX_MODEL_TIMEOUT_S))

    def model_cluster(self, dataset_name: str, features: list[str], k: Optional[int] = None, seed: int = 42,
                       write_to: str = "new_dataset", name: Optional[str] = None, source: str = "ui") -> dict:
        dataset_row = self._dataset_row(dataset_name)

        def do():
            v = self._version_row(dataset_row)
            df = self.engine.to_dataframe(v["table_name"], limit=MAX_CHART_ROWS_FOR_DF)
            result = model_engine.run_kmeans(df, features, k=k, seed=seed)
            model_id = self.meta.add_model(name or f"{dataset_row['name']}_kmeans", dataset_row["id"], v["version"],
                                             "clustering", None, features, {"k": result["k"]},
                                             {"elbow": result["elbow"], "silhouette": result["silhouette"]}, seed, None)
            out = {"model_id": model_id, **{k2: v2 for k2, v2 in result.items() if k2 != "labels"},
                    "_log_summary": f"kmeans k={result['k']} on {dataset_row['name']!r}"}
            write_result = self._write_model_output(
                dataset_row, v, df, model_id, "clusters", "model_cluster",
                key_cols=self._model_key_columns(df, features), inputs=features,
                extra={"cluster": result["labels"]}, write_to=write_to,
            )
            out.update(write_result)
            return out

        return self._log("cluster", source, dataset_row["name"], {"features": features, "k": k},
                          lambda: self.run_heavy(do, timeout=MAX_MODEL_TIMEOUT_S))

    def model_pca(self, dataset_name: str, features: list[str], n_components: int = 2, seed: int = 42,
                   source: str = "ui") -> dict:
        dataset_row = self._dataset_row(dataset_name)

        def do():
            v = self._version_row(dataset_row)
            df = self.engine.to_dataframe(v["table_name"], limit=MAX_CHART_ROWS_FOR_DF)
            result = model_engine.run_pca(df, features, n_components=n_components, seed=seed)
            result["_log_summary"] = f"PCA {n_components}D on {dataset_row['name']!r}"
            return result

        return self._log("model", source, dataset_row["name"], {"kind": "pca", "features": features},
                          lambda: self.run_heavy(do, timeout=MAX_MODEL_TIMEOUT_S))

    def model_anomaly(self, dataset_name: str, features: list[str], contamination: float = 0.05, seed: int = 42,
                       write_to: str = "new_dataset", name: Optional[str] = None, source: str = "ui") -> dict:
        dataset_row = self._dataset_row(dataset_name)

        def do():
            v = self._version_row(dataset_row)
            df = self.engine.to_dataframe(v["table_name"], limit=MAX_CHART_ROWS_FOR_DF)
            result = model_engine.run_anomaly(df, features, contamination=contamination, seed=seed)
            model_id = self.meta.add_model(name or f"{dataset_row['name']}_isolation_forest", dataset_row["id"],
                                             v["version"], "anomaly", None, features, {"contamination": contamination},
                                             {"n_anomalies": result["n_anomalies"]}, seed, None)
            out = {"model_id": model_id, **{k: v2 for k, v2 in result.items() if k not in ("is_anomaly", "anomaly_score")},
                    "_log_summary": f"{result['n_anomalies']} anomalies found in {dataset_row['name']!r}"}
            write_result = self._write_model_output(
                dataset_row, v, df, model_id, "anomalies", "model_anomaly",
                key_cols=self._model_key_columns(df, features), inputs=features,
                extra={"is_anomaly": result["is_anomaly"], "anomaly_score": result["anomaly_score"]},
                write_to=write_to,
            )
            out.update(write_result)
            return out

        return self._log("model", source, dataset_row["name"], {"kind": "anomaly", "features": features},
                          lambda: self.run_heavy(do, timeout=MAX_MODEL_TIMEOUT_S))

    def model_forecast(self, dataset_name: str, date_col: str, value_col: str, horizon: int = 12,
                        seasonal_period: Optional[int] = None, name: Optional[str] = None,
                        write_to: str = "new_dataset", source: str = "ui", freq: str = "auto") -> dict:
        dataset_row = self._dataset_row(dataset_name)
        if write_to not in ("new_dataset", "none"):
            raise ValueError(f"unknown write_to: {write_to!r}; forecast supports 'new_dataset' or 'none' "
                              "(its output has different rows than the source, so 'new_version' doesn't apply)")

        def do():
            v = self._version_row(dataset_row)
            df = self.engine.to_dataframe(v["table_name"], limit=MAX_CHART_ROWS_FOR_DF)
            result = model_engine.run_forecast(df, date_col, value_col, horizon=horizon,
                                                seasonal_period=seasonal_period, freq=freq)
            model_id = self.meta.add_model(name or f"{dataset_row['name']}_forecast", dataset_row["id"], v["version"],
                                             "forecast", value_col, [date_col],
                                             {"horizon": horizon, "method": result["method"], "freq": freq,
                                              "resampled_to": result["resampled_to"]},
                                             {"seasonal_period": result["seasonal_period"]}, 42, None)
            _freq_adverb = {"day": "daily", "week": "weekly", "month": "monthly", "quarter": "quarterly"}
            out = {"model_id": model_id, **result,
                    "_log_summary": f"forecast {horizon} steps ({result['method']}, "
                                     f"{_freq_adverb.get(result['resampled_to'], result['resampled_to'])}) "
                                     f"for {dataset_row['name']!r}"}
            if write_to == "new_dataset":
                import pandas as pd

                fc_df = pd.DataFrame(result["forecast"])
                fc_name = slugify_name(f"{dataset_row['name']}__forecast_{model_id}")
                fc_id = self.meta.add_dataset(fc_name, None)
                fc_table = f"ds_{fc_id}_v0"
                row_count, columns = self.engine.materialize_from_dataframe(fc_table, fc_df)
                self.meta.add_version(fc_id, 0, None, "forecast_output",
                                        {"model_id": model_id, "source_dataset": dataset_row["name"]},
                                        "(forecast)", fc_table, row_count, columns)
                self.meta.set_current_version(fc_id, 0)
                self.engine.set_view(fc_name, fc_table)
                out["write_to"] = "new_dataset"
                out["forecast_dataset"] = fc_name
            else:
                out["write_to"] = "none"
            return out

        return self._log("forecast", source, dataset_row["name"],
                          {"date_col": date_col, "value_col": value_col, "horizon": horizon},
                          lambda: self.run_heavy(do, timeout=MAX_MODEL_TIMEOUT_S))

    def model_list(self, dataset_name: Optional[str] = None) -> dict:
        dataset_id = self._dataset_row(dataset_name)["id"] if dataset_name else None
        import json as _json

        out = []
        for m in self.meta.list_models(dataset_id):
            out.append({"id": m["id"], "name": m["name"], "kind": m["kind"], "target": m["target"],
                         "features": _json.loads(m["features_json"]), "metrics": _json.loads(m["metrics_json"]),
                         "created_at": m["created_at"], "dataset_id": m["dataset_id"]})
        return {"models": out}

    # ---- export --------------------------------------------------------------
    def workbook_inventory(self, dataset_name: str, source: str = "ui") -> dict:
        dataset_row = self._dataset_row(dataset_name)

        def do():
            import json as _json

            if not dataset_row["source_id"]:
                raise DataError("dataset has no linked source workbook")
            source_row = self.meta.get_source(dataset_row["source_id"])
            if source_row is None:
                raise DataError("dataset's source workbook record no longer exists")
            source_options = _json.loads(source_row["options_json"] or "{}") if source_row else {}
            snapshot = source_options.get("workbook_snapshot")
            if not snapshot:
                raise DataError("dataset has no recorded workbook inventory; re-ingest its .xlsx source")
            source_path = Path(source_row["path"])
            current_sha = workbook_export.sha256_file(source_path) if source_path.exists() else None
            initial = self.meta.get_version(dataset_row["id"], 0)
            ingest = _json.loads(initial["params_json"] or "{}") if initial else {}
            return {"dataset": dataset_row["name"], "dataset_version": dataset_row["current_version"],
                    "source_id": dataset_row["source_id"], "source_path": str(source_path),
                    "source_sha256": snapshot["sha256"], "current_source_sha256": current_sha,
                    "source_matches_snapshot": current_sha == snapshot["sha256"],
                    "format": snapshot["format"], "bytes": snapshot["bytes"],
                    "package_part_count": snapshot["package_part_count"], "package_parts": snapshot["package_parts"],
                    "sheets": snapshot["sheets"], "selected_sheet": ingest.get("sheet"),
                    "selected_import_options": {"header_row": int(ingest.get("skip_rows", 0) or 0) + 1,
                                                "initial_data_rows": initial["row_count"] if initial else None,
                                                "columns": [c["name"] for c in _json.loads(initial["columns_json"] or "[]")] if initial else []}}

        return self._log("workbook_inventory", source, dataset_row["name"], {}, do)

    def export(self, dataset_name: str, fmt: str = "csv", path: Optional[str] = None, source: str = "ui",
               mode: str = "flat", version: Optional[int] = None,
               workbook_updates: Optional[list[dict[str, Any]]] = None, sheet_name: Optional[str] = None,
               totals: bool = False, extra_sheets: Optional[list[dict[str, Any]]] = None) -> dict:
        if mode == "inventory":
            if workbook_updates is not None:
                raise DataError("workbook_updates cannot be used with mode='inventory'")
            return self.workbook_inventory(dataset_name, source=source)
        dataset_row = self._dataset_row(dataset_name)
        first_sheet_name = sheet_name  # `do` assigns its own `sheet_name` in the preserve branch
        asked_lang = request_lang()  # read here: `do` runs in a worker thread, which does not inherit the request's language
        totals_label = t("export.totals", asked_lang or applang.current())

        def do(v, fmt_l, out_path, staged):
            if mode == "sheets":
                return self._export_sheets(dataset_row, v, first_sheet_name, totals, extra_sheets, totals_label, out_path, staged, asked_lang)
            if mode == "preserve_workbook":
                import json as _json

                if not dataset_row["source_id"]:
                    raise DataError("dataset has no original workbook source")
                source_row = self.meta.get_source(dataset_row["source_id"])
                source_options = _json.loads(source_row["options_json"] or "{}") if source_row else {}
                snapshot = source_options.get("workbook_snapshot")
                if not snapshot:
                    raise DataError("dataset has no recorded workbook snapshot; re-ingest its .xlsx source")
                original = self.meta.get_version(dataset_row["id"], 0)
                original_params = _json.loads(original["params_json"] or "{}") if original else {}
                sheet_name = original_params.get("sheet")
                if not sheet_name:
                    raise DataError("dataset is not linked to an imported workbook sheet")
                original_columns = [column["name"] for column in _json.loads(original["columns_json"] or "[]")]
                current_columns = [column["name"] for column in _json.loads(v["columns_json"] or "[]")]
                if current_columns != original_columns:
                    raise DataError("preserving export requires the original columns in the original order; rename/drop/derive is unsupported")
                selected = [(dataset_row, v, original, original_params, current_columns)]
                for requested in workbook_updates or []:
                    update_row = self._dataset_row(requested["dataset"])
                    update_version = self._version_row(update_row, requested.get("version"))
                    update_original = self.meta.get_version(update_row["id"], 0)
                    if not update_row["source_id"] or update_original is None:
                        raise DataError(f"dataset {update_row['name']!r} has no imported workbook baseline")
                    update_source = self.meta.get_source(update_row["source_id"])
                    if update_source is None:
                        raise DataError(f"dataset {update_row['name']!r} source workbook is missing")
                    source_path = Path(source_row["path"])
                    candidate_path = Path(update_source["path"])
                    if os.path.normcase(os.path.abspath(source_path)) != os.path.normcase(os.path.abspath(candidate_path)):
                        raise DataError("all workbook_updates must come from the same original workbook path")
                    update_options = _json_loads(update_source["options_json"] or "{}")
                    update_snapshot = update_options.get("workbook_snapshot")
                    if not update_snapshot or update_snapshot.get("sha256") != snapshot.get("sha256"):
                        raise DataError("all workbook_updates must share the same original workbook snapshot")
                    params = _json_loads(update_original["params_json"] or "{}")
                    base_cols = [c["name"] for c in _json_loads(update_original["columns_json"] or "[]")]
                    current_meta_cols = [c["name"] for c in _json_loads(update_version["columns_json"] or "[]")]
                    if current_meta_cols and current_meta_cols != base_cols:
                        raise DataError(f"dataset {update_row['name']!r} changed columns; preserving export requires the original column order")
                    selected.append((update_row, update_version, update_original, params, base_cols))
                update_sheets = []
                seen_sheets = set()
                with self.engine.lock() as conn:
                    for row, selected_version, baseline, params, cols in selected:
                        selected_sheet = params.get("sheet")
                        if not selected_sheet:
                            raise DataError(f"dataset {row['name']!r} is not linked to an imported workbook sheet")
                        if selected_sheet in seen_sheets:
                            raise DataError(f"workbook_updates contains duplicate sheet {selected_sheet!r}")
                        seen_sheets.add(selected_sheet)
                        current_cursor = conn.execute(f'SELECT * FROM "{selected_version["table_name"]}"')
                        rows = current_cursor.fetchall()
                        cols = [item[0] for item in current_cursor.description]
                        original_cursor = conn.execute(f'SELECT * FROM "{baseline["table_name"]}"')
                        original_rows = original_cursor.fetchall()
                        base_cols = [item[0] for item in original_cursor.description]
                        if cols != base_cols:
                            raise DataError(f"dataset {row['name']!r} changed columns; preserving export requires the original column order")
                        update_sheets.append({"sheet_name": selected_sheet,
                            "header_row": int(params.get("skip_rows", 0) or 0) + 1,
                            "row_count": baseline["row_count"], "columns": cols,
                            "rows": rows, "original_rows": original_rows,
                            "dataset": row["name"], "version": selected_version["version"],
                            "source_id": row["source_id"]})
                original_path = Path(source_row["path"])
                if original_path.resolve() == out_path:
                    raise DataError("output must be a copy, not the original workbook")
                receipt = workbook_export.export_many_copy(original_path, staged, snapshot, update_sheets)
                receipt_path = out_path.with_suffix(".workbook-export.json")
                receipt["path"] = str(out_path)
                receipt["receipt_path"] = str(receipt_path)
                tabs = ", ".join(f"{item['sheet']} v{item['dataset_version']}" for item in receipt["sheets"])
                return {**receipt, "_log_summary": f"exported workbook tabs {tabs} into {out_path.name}"}
            with self.engine.lock() as conn:
                if fmt_l == "csv":
                    conn.execute(f'COPY (SELECT * FROM "{v["table_name"]}") TO ? (FORMAT CSV, HEADER)', [str(staged)])
                elif fmt_l == "parquet":
                    conn.execute(f'COPY (SELECT * FROM "{v["table_name"]}") TO ? (FORMAT PARQUET)', [str(staged)])
                elif fmt_l == "json":
                    conn.execute(f'COPY (SELECT * FROM "{v["table_name"]}") TO ? (FORMAT JSON, ARRAY true)', [str(staged)])
                else:  # xlsx: DuckDB has no native writer; build with openpyxl from the query result
                    self._write_xlsx(v["table_name"], staged)
            return {"path": str(out_path), "format": fmt_l, "row_count": v["row_count"], "dataset": dataset_row["name"],
                     "dataset_version": v["version"], "mode": "flat", "columns": json.loads(v["columns_json"]),
                     "sha256": workbook_export.sha256_file(staged),
                     "_log_summary": f"exported {dataset_row['name']!r} to {out_path.name}"}

        log_input = {"format": fmt, "mode": mode, "version": version, "workbook_updates": workbook_updates or []}
        if mode == "sheets":
            log_input.update({"sheet_name": sheet_name, "totals": totals, "extra_sheets": extra_sheets or []})

        def write(started):
            v = self._version_row(dataset_row, version)
            fmt_l = fmt.lower()
            preserve = mode == "preserve_workbook"
            if fmt_l not in ("csv", "xlsx", "parquet", "json"):
                raise DataError(f"unsupported export format: {fmt}; choose csv/xlsx/parquet/json")
            if mode not in ("flat", "preserve_workbook", "sheets"):
                raise DataError("export mode must be 'flat', 'preserve_workbook' or 'sheets'")
            if mode != "sheets" and (sheet_name is not None or totals or extra_sheets is not None):
                raise DataError("sheet_name, totals and extra_sheets require mode='sheets'")
            if mode == "sheets" and fmt_l != "xlsx":
                raise DataError("sheets mode requires format='xlsx'")
            if workbook_updates is not None and not preserve:
                raise DataError("workbook_updates requires mode='preserve_workbook' and format='xlsx'")
            if workbook_updates == []:
                raise DataError("workbook_updates must contain at least one dataset update when supplied")
            if preserve and fmt_l != "xlsx":
                raise DataError("preserve_workbook mode requires format='xlsx'")
            default_name = f"{dataset_row['name']}_v{v['version']}_workbook.xlsx" if preserve else f"{dataset_row['name']}.{fmt_l}"
            if mode == "sheets":
                default_name = f"{dataset_row['name']}_sheets.xlsx"
            destination = Path(hl_paths.clean_user_path(path)).expanduser() if path else Path(default_name)
            out_path = (self.config.exports_dir / destination).resolve()
            if not hl_paths.is_inside(out_path, self.config.exports_dir):
                if source != "agent":
                    raise DataError("export path must stay inside the app's exports folder")
                if not destination.is_absolute():
                    raise DataError("Use an absolute path outside exports / Usa una ruta absoluta fuera de exportaciones")
            if out_path.is_dir():
                out_path = out_path / default_name
            if (preserve or mode == "sheets") and out_path.suffix.lower() != ".xlsx":
                raise DataError("workbook output path must end in .xlsx")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix=".export-", dir=out_path.parent) as tmp:
                stage = Path(tmp)
                result = do(v, fmt_l, out_path, stage / out_path.name)
                names = [out_path.name]
                with self.meta.db.tx():
                    result["log_id"] = self.meta.log(
                        "export", source, dataset_row["name"], log_input, result.pop("_log_summary"),
                        True, None, (time.monotonic() - started) * 1000,
                    )
                    if preserve:
                        result["analysis_log_id"] = result["log_id"]
                        receipt = {key: value for key, value in result.items() if key != "log_id"}
                        staged_receipt = stage / Path(result["receipt_path"]).name
                        staged_receipt.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
                        result["receipt_sha256"] = workbook_export.sha256_file(staged_receipt)
                        names.append(staged_receipt.name)
                    token = self._export_files.publish(stage, out_path.parent, names, reversible=source == "agent")
                if token:
                    result["undo"] = {"tool": "data_export_undo", "arguments": {"token": token}}
                return result

        def logged_write():
            started = time.monotonic()
            try:
                return write(started)
            except Exception as exc:  # noqa: BLE001 - record the failed operation
                self.meta.log("export", source, dataset_row["name"], log_input, "", False,
                              str(exc), (time.monotonic() - started) * 1000)
                if isinstance(exc, OSError):
                    raise DataError(f"Could not write export / No se ha podido escribir la exportación: {exc}") from exc
                raise

        return self.run_heavy(logged_write, timeout=MAX_INGEST_TIMEOUT_S)

    def _export_sheets(self, first_row, first_version, first_name: Optional[str], first_totals: bool,
                       extra_sheets: Optional[list[dict[str, Any]]], totals_label: str, out_path: Path, staged: Path,
                       lang: Optional[str] = None) -> dict:
        """One new workbook, a sheet per dataset version; every name and version is checked before anything is written."""
        requested = [(first_row, first_version, first_name, bool(first_totals))]
        for item in extra_sheets or []:
            with use_lang(lang):  # an unknown dataset answers in the language the caller asked for
                row = self._dataset_row(item["dataset"])
                requested.append((row, self._version_row(row, item.get("version")), item.get("sheet_name"),
                                  bool(item.get("totals"))))
        chosen = [multisheet_export.check_sheet_name(name) for _, _, name, _ in requested if name is not None]
        taken = {name.lower() for name in chosen}
        if len(taken) != len(chosen):
            raise DataError("two sheets have the same name; sheet names are not case sensitive")
        sheets = []
        with self.engine.lock() as conn:
            for row, version_row, name, with_totals in requested:
                if name is None:
                    name = multisheet_export.default_sheet_name(row["name"], version_row["version"], taken)
                    taken.add(name.lower())
                cursor = conn.execute(f'SELECT * FROM "{version_row["table_name"]}"')
                sheets.append({"name": name, "dataset": row["name"], "version": version_row["version"],
                               "columns": [item[0] for item in cursor.description], "rows": cursor.fetchall(),
                               "totals": with_totals})
        written = multisheet_export.write_sheets(staged, sheets, totals_label)
        for sheet, item in zip(sheets, written):
            item.update({"dataset": sheet["dataset"], "dataset_version": sheet["version"], "columns": sheet["columns"]})
        names = ", ".join(f"{item['sheet']} ({item['dataset']} v{item['dataset_version']})" for item in written)
        return {"path": str(out_path), "format": "xlsx", "mode": "sheets", "sheets": written,
                "row_count": sum(item["row_count"] for item in written), "dataset": first_row["name"],
                "dataset_version": first_version["version"], "sha256": workbook_export.sha256_file(staged),
                "_log_summary": f"exported sheets {names}"}

    def export_undo(self, token: str, source: str = "agent") -> dict:
        return self._log("export_undo", source, None, {},
                         lambda: {"paths": self._export_files.undo(token), "undone": True})

    def _write_xlsx(self, table_name: str, out_path: Path) -> None:
        import openpyxl

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "data"
        with self.engine.lock() as conn:
            cur = conn.execute(f'SELECT * FROM "{table_name}"')
            cols = [d[0] for d in cur.description]
            ws.append(cols)
            for cell in ws[1]:
                cell.data_type = "s"
            for n, row in enumerate(cur.fetchall(), start=2):
                values = [str(v) if isinstance(v, (dict, list)) else v for v in row]
                ws.append(values)
                for column, value in enumerate(values, start=1):
                    if isinstance(value, str):
                        ws.cell(n, column).data_type = "s"
        wb.save(out_path)

    # ---- analysis log --------------------------------------------------------
    def log_search(self, q: Optional[str] = None, source: Optional[str] = None, dataset: Optional[str] = None,
                    limit: int = 50) -> dict:
        rows = self.meta.search_log(q, source, dataset, limit)
        return {"entries": [dict(r) for r in rows]}

    def log_get(self, op_id: str) -> dict:
        row = self.meta.get_log(op_id)
        if row is None:
            raise NotFoundError(f"unknown log entry: {op_id}")
        return dict(row)

    # ---- story: relato con los datos ------------------------------------------
    def _story_row(self, story_id: int) -> sqlite3.Row:
        row = self.meta.get_story(int(story_id))
        if row is None:
            raise NotFoundError(t("story.unknown", None, id=story_id))
        return row

    def _story_spec(self, row: sqlite3.Row) -> dict:
        return json.loads(row["spec_json"])

    def story_build(self, dataset_name: str, lang: Optional[str] = None, rewrite: bool = False,
                    source: str = "ui", *, previous_story: int | None = None) -> dict:
        """Compute the findings of a dataset's current version and keep them as a story.

        ``rewrite`` asks the family's model to reword each sentence; a sentence
        whose numbers are not the finding's own is discarded and the template
        stays, so the text can never say something the query did not.

        ``lang`` is the language of the interface (``?lang=`` on the request);
        the sentences, the titles and the figure labels are written in it. A caller that does not say
        (an agent, a script) gets the language the app is configured in, never English by accident.
        """
        lang = lang or request_lang() or applang.current()
        dataset_row = self._dataset_row(dataset_name)

        def do():
            with self._dataset_lock(dataset_row["id"]):
                current = self._dataset_row(dataset_name)
                if current["id"] != dataset_row["id"]:
                    raise ValueError(t("story.version_changed", lang))
                version = self._version_row(current)
                columns = json.loads(version["columns_json"])
                built = story_mod.build_findings(self.engine, dataset_row["name"], columns, lang)
            built["version"] = version["version"]
            built["version_id"] = version["id"]
            built["title"] = dataset_row["name"]
            if previous_story is not None:
                original = self._story_row(previous_story)
                if original["dataset_id"] != dataset_row["id"]:
                    raise ValueError(t("story.version_changed", lang))
                built["comparison"] = story_mod.compare_story(self._story_spec(original), built, previous_story)
            notes = self._story_rewrite(built, lang) if rewrite else []
            with self._dataset_lock(dataset_row["id"]):
                if self._version_row(self._dataset_row(dataset_name))["id"] != version["id"]:
                    raise ValueError(t("story.version_changed", lang))
                story_id = self.meta.add_story(dataset_row["id"], dataset_row["name"], dataset_row["name"], built)
            out = {"story_id": story_id, "source_state": "current", **story_mod.render_story(built, lang), "notes": notes,
                   "_log_summary": f"story for {dataset_row['name']!r}: {len(built['findings'])} finding(s)"}
            return out

        return self._log("story_refresh" if previous_story else "story_build", source, dataset_row["name"],
                          {"rewrite": rewrite, "previous_story": previous_story},
                          lambda: self.run_heavy(do, timeout=MAX_LAB_TIMEOUT_S))

    def story_refresh(self, story_id: int, source: str = "ui") -> dict:
        """Save a fresh analysis. The earlier order, edits and citations stay in the original."""
        row = self._story_row(story_id)
        return self.story_build(row["dataset"], source=source, previous_story=story_id)

    def _story_source_state(self, row, spec: dict) -> str:
        if not spec.get("version_id"):
            return "unknown"
        dataset = self.meta.get_dataset_by_id(row["dataset_id"])
        current = self.meta.get_version(dataset["id"], dataset["current_version"]) if dataset else None
        return "current" if current and current["id"] == spec["version_id"] else "changed"

    def _story_rewrite(self, built: dict, lang: str) -> list[str]:
        """Ask the model to reword the sentences; keep only the ones whose numbers check out."""
        findings = built.get("findings") or []
        if not findings:
            return []
        rendered = [story_mod.render_finding(finding, lang) for finding in findings]
        lines = [f"{finding['id']}\t{finding['template']}" for finding in rendered]
        messages = [
            {"role": "system", "content": t("story.rewrite_prompt", lang, lang=lang)},
            {"role": "user", "content": "\n".join(lines)},
        ]
        try:
            answer = self.link.sync.chat(messages, capability="llm", temperature=0.0, max_tokens=900)
        except Exception as exc:  # noqa: BLE001 - no model is a normal state, not a failure of the story
            return [t("story.rewrite_unavailable", lang, detail=str(exc))]
        by_id = {finding["id"]: finding for finding in findings}
        notes = []
        for line in str(getattr(answer, "text", "") or "").splitlines():
            if "\t" not in line:
                continue
            key, _, sentence = line.partition("\t")
            finding = by_id.get(key.strip())
            sentence = sentence.strip()
            if finding is None or not sentence:
                continue
            check = story_mod.verify_statement(sentence, finding.get("figures", []), lang,
                                               finding.get("extra_texts", []))
            if check["ok"]:
                finding["statement"] = sentence
                finding["statement_source"] = "model"
                finding["statement_lang"] = lang
            else:
                finding["statement"] = None
                finding["statement_source"] = "template"
                notes.append(t("story.statement_rejected", lang, numbers=", ".join(check["unsupported"])))
        return notes

    def story_get(self, story_id: int, lang: Optional[str] = None) -> dict:
        lang = lang or request_lang() or applang.current()
        row = self._story_row(story_id)
        spec = self._story_spec(row)
        return {"story_id": row["id"], "title": row["title"], "created_at": row["created_at"],
                "updated_at": row["updated_at"], "source_state": self._story_source_state(row, spec),
                **story_mod.render_story(spec, lang)}

    def story_list(self, dataset_name: Optional[str] = None) -> dict:
        rows = self.meta.list_stories(dataset_name)
        return {"stories": [{"story_id": row["id"], "dataset": row["dataset"], "title": row["title"],
                             "findings": len(self._story_spec(row).get("findings", [])),
                             "created_at": row["created_at"], "updated_at": row["updated_at"]}
                            for row in rows]}

    def story_update(self, story_id: int, order: Optional[list[str]] = None,
                     remove: Optional[list[str]] = None, statements: Optional[dict[str, str]] = None,
                     title: Optional[str] = None, lang: Optional[str] = None, source: str = "ui") -> dict:
        """Reorder, drop findings or edit a sentence. A sentence whose numbers are
        not the finding's own is discarded and the template stays."""
        lang = lang or request_lang() or applang.current()
        row = self._story_row(story_id)

        def do():
            spec = self._story_spec(row)
            findings = spec.get("findings", [])
            by_id = {finding["id"]: finding for finding in findings}
            if remove:
                unknown = [key for key in remove if key not in by_id]
                if unknown:
                    raise ValueError(t("story.unknown_finding", lang, id=unknown[0]))
                findings = [finding for finding in findings if finding["id"] not in set(remove)]
            if order:
                unknown = [key for key in order if key not in {f["id"] for f in findings}]
                if unknown:
                    raise ValueError(t("story.unknown_finding", lang, id=unknown[0]))
                position = {key: index for index, key in enumerate(order)}
                findings.sort(key=lambda finding: position.get(finding["id"], len(position)))
            rejected = []
            for key, sentence in (statements or {}).items():
                finding = by_id.get(key)
                if finding is None:
                    raise ValueError(t("story.unknown_finding", lang, id=key))
                text = str(sentence or "").strip()
                if not text:
                    finding["statement"] = None
                    finding["statement_source"] = "template"
                    continue
                check = story_mod.verify_statement(text, finding.get("figures", []), lang,
                                                   finding.get("extra_texts", []))
                if check["ok"]:
                    finding["statement"] = text
                    finding["statement_source"] = "edited"
                    finding["statement_lang"] = lang
                else:
                    finding["statement"] = None
                    finding["statement_source"] = "template"
                    rejected.append({"id": key, "numbers": check["unsupported"],
                                     "message": t("story.statement_rejected", lang,
                                                  numbers=", ".join(check["unsupported"]))})
            spec["findings"] = findings
            self.meta.update_story(row["id"], spec, title)
            out = {"story_id": row["id"], "title": title or row["title"], "rejected": rejected,
                   "source_state": self._story_source_state(row, spec), **story_mod.render_story(spec, lang)}
            out["_log_summary"] = f"story {row['id']} updated: {len(findings)} finding(s)"
            return out

        return self._log("story_update", source, row["dataset"],
                          {"order": bool(order), "remove": remove or [], "statements": list((statements or {}))}, do)

    def story_export(self, story_id: int, fmt: str = "html", lang: Optional[str] = None,
                     source: str = "ui") -> dict:
        """Write the story as one standalone HTML file, or build a presentation in Cicero's Hoard."""
        lang = lang or request_lang() or applang.current()
        row = self._story_row(story_id)
        if fmt not in ("html", "presentation"):
            raise ValueError("format must be 'html' or 'presentation'")

        def do():
            spec = self._story_spec(row)
            if not spec.get("findings"):
                raise ValueError(t("story.export_empty", lang))
            if fmt == "presentation":
                result = story_export.build_presentation({**spec, "title": row["title"]}, lang, row["title"])
                return {**result, "_log_summary": f"story {row['id']} -> presentation {result.get('deck_id') or 'not built'}"}
            path = self.config.exports_dir / f"story_{row['id']}_{int(self.now())}.html"
            story_export.write_html(path, {**spec, "title": row["title"]}, lang)
            return {"ok": True, "path": str(path), "filename": path.name,
                    "_log_summary": f"story {row['id']} -> {path.name}"}

        return self._log("story_export", source, row["dataset"], {"format": fmt}, do)

    def story_export_path(self, path: str) -> Path:
        """Resolve an exported story to a real file inside the exports folder."""
        exports_dir = self.config.exports_dir.resolve()
        candidate = Path(path).resolve()
        if exports_dir not in candidate.parents or not candidate.is_file():
            raise LookupError(f"story file not found: {path!r}")
        return candidate

    def story_delete(self, story_id: int, source: str = "ui") -> dict:
        row = self._story_row(story_id)
        self.meta.delete_story(row["id"])
        return {"ok": True, "story_id": row["id"]}

    # ---- ask your data ---------------------------------------------------------
    async def ask(self, question: str, datasets: Optional[list[str]] = None, source: str = "ui") -> dict:
        import json as _json

        names = datasets or [d["name"] for d in self.meta.list_datasets()]
        views = {}
        for name in names:
            dataset_row = self._dataset_row(name)
            v = self._version_row(dataset_row)
            views[dataset_row["name"]] = _json.loads(v["columns_json"])
        start = time.monotonic()
        try:
            result = await ask_engine.ask(self.engine, self.link, question, views)
        except Exception as exc:  # noqa: BLE001
            elapsed = (time.monotonic() - start) * 1000
            self.meta.log("ask", source, None, {"question": question}, "", False, str(exc), elapsed)
            raise
        elapsed = (time.monotonic() - start) * 1000
        op_id = self.meta.log("ask", source, None, {"question": question}, f"{result['row_count']} row(s)", True, None, elapsed)
        result["log_id"] = op_id
        return result

    def ask_available(self) -> dict:
        return {"used_capabilities": list(backend.USED_CAPABILITIES),
                 "config_error": backend.config_error(self.config.data_dir)}

    # ---- lab: EDA / quality / drift ------------------------------------------
    def _dataset_df(self, dataset_name: str, version: Optional[int] = None):
        dataset_row = self._dataset_row(dataset_name)
        v = self._version_row(dataset_row, version)
        return self.engine.to_dataframe(v["table_name"], limit=MAX_CHART_ROWS_FOR_DF), dataset_row, v

    def lab_eda_profile(self, dataset_name: str, source: str = "ui") -> dict:
        def do():
            df, dataset_row, v = self._dataset_df(dataset_name)
            result = lab_eda.eda_profile(df)
            result["dataset"], result["version"] = dataset_row["name"], v["version"]
            result["_log_summary"] = f"EDA on {dataset_row['name']!r}: quality {result['quality_score']['score']}/100"
            return result

        return self._log("lab_eda", source, dataset_name, {}, lambda: self.run_heavy(do, timeout=MAX_LAB_TIMEOUT_S))

    def lab_quality_score(self, dataset_name: str, source: str = "ui") -> dict:
        def do():
            df, dataset_row, v = self._dataset_df(dataset_name)
            result = lab_eda.quality_score(df)
            result["dataset"], result["version"] = dataset_row["name"], v["version"]
            result["_log_summary"] = f"quality score {result['score']}/100 for {dataset_row['name']!r}"
            return result

        return self._log("lab_quality_score", source, dataset_name, {}, lambda: self.run_heavy(do, timeout=MAX_LAB_TIMEOUT_S))

    def lab_drift(self, dataset_name: str, other_dataset: str, columns: Optional[list[str]] = None,
                  source: str = "ui") -> dict:
        def do():
            df_a, dataset_row, _ = self._dataset_df(dataset_name)
            df_b, other_row, _ = self._dataset_df(other_dataset)
            result = lab_drift.compare_distributions(df_a, df_b, columns)
            result["dataset_a"], result["dataset_b"] = dataset_row["name"], other_row["name"]
            result["_log_summary"] = f"drift {dataset_row['name']!r} vs {other_row['name']!r}: {result['n_flagged']} flagged"
            return result

        return self._log("lab_drift", source, dataset_name, {"other_dataset": other_dataset, "columns": columns},
                          lambda: self.run_heavy(do, timeout=MAX_LAB_TIMEOUT_S))

    def lab_compare_curves(self, dataset_name: str, x: str, y: str, group: Optional[str] = None,
                            source: str = "ui") -> dict:
        def do():
            df, dataset_row, _ = self._dataset_df(dataset_name)
            result = lab_drift.curve_comparison(df, x, y, group)
            result["dataset"] = dataset_row["name"]
            result["_log_summary"] = f"curve comparison on {dataset_row['name']!r} ({x} vs {y})"
            return result

        return self._log("lab_compare", source, dataset_name, {"x": x, "y": y, "group": group},
                          lambda: self.run_heavy(do, timeout=MAX_LAB_TIMEOUT_S))

    # ---- lab: model registry --------------------------------------------------
    def lab_backends(self, task: Optional[str] = None) -> dict:
        return lab_registry.list_backends(task)

    def _lab_model_row(self, model_id: int) -> sqlite3.Row:
        row = self.meta.get_model(model_id)
        if row is None:
            raise NotFoundError(f"unknown model: {model_id}")
        return row

    def _lab_load(self, model_id: int) -> tuple[sqlite3.Row, "lab_registry.SavedModel"]:
        row = self._lab_model_row(model_id)
        if not row["artifact_path"]:
            raise LabError(f"model {model_id} has no saved artifact (trained before Lab, or write_to='none')")
        return row, lab_registry.load_model(row["artifact_path"])

    def _lab_training_df(self, row: sqlite3.Row):
        dataset_row = self.meta.get_dataset_by_id(row["dataset_id"])
        if dataset_row is None:
            raise NotFoundError(f"model {row['id']}'s training dataset no longer exists")
        v = self._version_row(dataset_row, row["dataset_version"])
        return self.engine.to_dataframe(v["table_name"], limit=MAX_CHART_ROWS_FOR_DF), dataset_row

    def _lab_register(self, dataset_row: sqlite3.Row, version: int, result: dict, name: Optional[str],
                       extra_params: dict) -> int:
        model_id = self.meta.add_model(
            name or f"{dataset_row['name']}_{result['backend']}", dataset_row["id"], version, result["task"],
            result["target"], result["features"],
            {"backend": result["backend"], "lab": True, **extra_params}, result["metrics"], extra_params.get("seed", 42),
            None,
        )
        path = lab_registry.save_model(self.config.lab_models_dir, model_id, result)
        self.meta.set_model_artifact_path(model_id, path)  # only known once model_id exists
        return model_id

    def lab_model_train(self, dataset_name: str, target: str, features: Optional[list[str]] = None,
                         task: Optional[str] = None, backend_name: str = "random_forest", test_size: float = 0.2,
                         seed: int = 42, write_to: str = "new_dataset", name: Optional[str] = None,
                         source: str = "ui") -> dict:
        dataset_row = self._dataset_row(dataset_name)

        def do():
            v = self._version_row(dataset_row)
            df = self.engine.to_dataframe(v["table_name"], limit=MAX_CHART_ROWS_FOR_DF)
            result = lab_registry.train_model(df, target, features, task, backend_name, test_size, seed)
            model_id = self._lab_register(dataset_row, v["version"], result, name, {"test_size": test_size, "seed": seed})
            X_all, _ = lab_registry.prep_features(df, result["features"])
            X_all = X_all.reindex(columns=result["_X_columns"], fill_value=0)
            predictions = result["_model"].predict(X_all)
            if result["_label_encoder"] is not None:
                predictions = result["_label_encoder"].inverse_transform(predictions.astype(int))
            out = {"model_id": model_id,
                   **{k: v2 for k, v2 in result.items() if not k.startswith("_")},
                   "_log_summary": f"trained {result['task']} ({result['backend']}) on {dataset_row['name']!r}"}
            pred_col = f"predicted_{target}"
            write_result = self._write_model_output(
                dataset_row, v, df, model_id, "lab_model", "lab_model_train",
                key_cols=self._model_key_columns(df, [*result["features"], target]),
                inputs=[*result["features"], target],
                extra={pred_col: list(predictions)}, write_to=write_to,
            )
            out.update(write_result)
            out["prediction_column"] = pred_col
            return out

        return self._log("lab_model_train", source, dataset_row["name"], {"target": target, "backend": backend_name},
                          lambda: self.run_heavy(do, timeout=MAX_LAB_TIMEOUT_S))

    def lab_model_tune(self, dataset_name: str, target: str, features: Optional[list[str]] = None,
                        task: Optional[str] = None, backend_name: str = "random_forest",
                        param_space: Optional[dict] = None, n_trials: int = 20, timeout: Optional[float] = None,
                        cv: int = 5, seed: int = 42, test_size: float = 0.2, name: Optional[str] = None,
                        source: str = "ui") -> dict:
        dataset_row = self._dataset_row(dataset_name)

        def do():
            v = self._version_row(dataset_row)
            df = self.engine.to_dataframe(v["table_name"], limit=MAX_CHART_ROWS_FOR_DF)
            result = lab_tuning.tune_model(df, target, features, task, backend_name, param_space, n_trials,
                                            timeout, cv, seed, test_size)
            model_id = self._lab_register(dataset_row, v["version"], result, name,
                                           {"seed": seed, "tuned": True, "tuning_method": result["tuning"]["method"]})
            return {"model_id": model_id, **{k: v2 for k, v2 in result.items() if not k.startswith("_")},
                    "_log_summary": f"tuned {result['backend']} on {dataset_row['name']!r} "
                                     f"({result['tuning']['method']}, best cv={result['tuning']['best_cv_score']})"}

        return self._log("lab_model_tune", source, dataset_row["name"], {"target": target, "backend": backend_name},
                          lambda: self.run_heavy(do, timeout=MAX_LAB_TIMEOUT_S))

    def lab_model_evaluate(self, model_id: int, eval_dataset: Optional[str] = None, date_col: Optional[str] = None,
                            group_col: Optional[str] = None, source: str = "ui") -> dict:
        def do():
            row, saved = self._lab_load(model_id)
            df_train, train_dataset_row = self._lab_training_df(row)
            note = None
            if eval_dataset:
                df_eval, eval_row, _ = self._dataset_df(eval_dataset)
                eval_name = eval_row["name"]
            else:
                df_eval, eval_name = df_train, train_dataset_row["name"]
                note = "no eval_dataset given; evaluated in-sample against the training dataset"
            result = lab_diagnostics.evaluate_model(saved, df_eval, df_train, seed=42, date_col=date_col,
                                                      group_col=group_col)
            result["model_id"] = model_id
            result["eval_dataset"] = eval_name
            if note:
                result["note"] = note
            result["_log_summary"] = f"evaluated model {model_id} on {eval_name!r}"
            return result

        return self._log("lab_model_evaluate", source, None, {"model_id": model_id, "eval_dataset": eval_dataset},
                          lambda: self.run_heavy(do, timeout=MAX_LAB_TIMEOUT_S))

    def lab_model_explain(self, model_id: int, dataset_name: Optional[str] = None, sample_size: int = 200,
                           row_index: Optional[int] = None, seed: int = 42, source: str = "ui") -> dict:
        def do():
            row, saved = self._lab_load(model_id)
            if dataset_name:
                df, dataset_row, _ = self._dataset_df(dataset_name)
            else:
                df, dataset_row = self._lab_training_df(row)
            result = lab_explain.explain_model(saved, df, sample_size, row_index, seed)
            result["model_id"] = model_id
            result["dataset"] = dataset_row["name"]
            result["_log_summary"] = f"explained model {model_id} ({result['method']}) on {dataset_row['name']!r}"
            return result

        return self._log("lab_model_explain", source, None, {"model_id": model_id, "dataset": dataset_name},
                          lambda: self.run_heavy(do, timeout=MAX_LAB_TIMEOUT_S))

    def lab_model_optimize(self, model_id: int, direction: str = "maximize", bounds: Optional[dict] = None,
                            fixed: Optional[dict] = None, integer_features: Optional[list[str]] = None,
                            categorical_features: Optional[dict] = None, constraints: Optional[list[dict]] = None,
                            acquisition: str = "ei", n_candidates: int = 3000, batch_size: int = 5, seed: int = 42,
                            write_to: str = "none", source: str = "ui") -> dict:
        def do():
            row, saved = self._lab_load(model_id)
            df, dataset_row = self._lab_training_df(row)
            result = lab_optimize.optimize(saved, df, direction, bounds, fixed, integer_features,
                                            categorical_features, constraints, acquisition, n_candidates,
                                            batch_size, seed)
            result["model_id"] = model_id
            result["_log_summary"] = f"optimize model {model_id}: {len(result['suggested_points'])} suggestion(s)"
            if write_to == "new_dataset":
                import pandas as pd

                rows = [{**s["inputs"], "predicted_value": s["predicted_value"], "uncertainty": s["uncertainty"]}
                        for s in result["suggested_points"]]
                out_df = pd.DataFrame(rows)
                out_name = slugify_name(f"{dataset_row['name']}__optimize_{model_id}")
                out_id = self.meta.add_dataset(out_name, None)
                out_table = f"ds_{out_id}_v0"
                row_count, columns = self.engine.materialize_from_dataframe(out_table, out_df)
                self.meta.add_version(out_id, 0, None, "lab_optimize_output", {"model_id": model_id}, "(optimize)",
                                        out_table, row_count, columns)
                self.meta.set_current_version(out_id, 0)
                self.engine.set_view(out_name, out_table)
                result["write_to"] = "new_dataset"
                result["optimize_dataset"] = out_name
            else:
                result["write_to"] = "none"
            return result

        return self._log("lab_model_optimize", source, None, {"model_id": model_id, "direction": direction},
                          lambda: self.run_heavy(do, timeout=MAX_LAB_TIMEOUT_S))

    def lab_pareto(self, model_ids: list[int], directions: list[str], bounds: Optional[dict] = None,
                    fixed: Optional[dict] = None, n_candidates: int = 1000, seed: int = 42,
                    write_to: str = "none", source: str = "ui") -> dict:
        def do():
            saved_models = []
            dfs = []
            for mid in model_ids:
                row, saved = self._lab_load(mid)
                df, _ = self._lab_training_df(row)
                saved_models.append(saved)
                dfs.append(df)
            import pandas as pd

            merged = pd.concat(dfs, ignore_index=True, sort=False) if len(dfs) > 1 else dfs[0]
            result = lab_optimize.pareto_front(saved_models, merged, directions, bounds, fixed, n_candidates, seed)
            result["model_ids"] = model_ids
            result["_log_summary"] = f"pareto front over {len(model_ids)} model(s): {result['n_front']} point(s)"
            if write_to == "new_dataset":
                rows = [{**p["inputs"], **{f"objective_{i}": v for i, v in enumerate(p["objectives"])}}
                        for p in result["front"]]
                out_df = pd.DataFrame(rows)
                out_name = slugify_name(f"pareto_{'_'.join(str(m) for m in model_ids)}")
                out_id = self.meta.add_dataset(out_name, None)
                out_table = f"ds_{out_id}_v0"
                row_count, columns = self.engine.materialize_from_dataframe(out_table, out_df)
                self.meta.add_version(out_id, 0, None, "lab_pareto_output", {"model_ids": model_ids}, "(pareto)",
                                        out_table, row_count, columns)
                self.meta.set_current_version(out_id, 0)
                self.engine.set_view(out_name, out_table)
                result["write_to"] = "new_dataset"
                result["pareto_dataset"] = out_name
            else:
                result["write_to"] = "none"
            return result

        return self._log("lab_pareto", source, None, {"model_ids": model_ids, "directions": directions},
                          lambda: self.run_heavy(do, timeout=MAX_LAB_TIMEOUT_S))

    def lab_registry_list(self, dataset_name: Optional[str] = None) -> dict:
        import json as _json

        dataset_id = self._dataset_row(dataset_name)["id"] if dataset_name else None
        out = []
        for m in self.meta.list_models(dataset_id):
            params = _json.loads(m["params_json"])
            if not params.get("lab"):
                continue
            out.append({"id": m["id"], "name": m["name"], "kind": m["kind"], "target": m["target"],
                         "backend": params.get("backend"), "features": _json.loads(m["features_json"]),
                         "params": params, "metrics": _json.loads(m["metrics_json"]),
                         "created_at": m["created_at"], "dataset_id": m["dataset_id"],
                         "dataset_version": m["dataset_version"], "has_artifact": bool(m["artifact_path"])})
        return {"models": out}

    def lab_registry_get(self, model_id: int) -> dict:
        import json as _json

        row = self._lab_model_row(model_id)
        params = _json.loads(row["params_json"])
        return {"id": row["id"], "name": row["name"], "kind": row["kind"], "target": row["target"],
                "backend": params.get("backend"), "features": _json.loads(row["features_json"]), "params": params,
                "metrics": _json.loads(row["metrics_json"]), "dataset_id": row["dataset_id"],
                "dataset_version": row["dataset_version"], "created_at": row["created_at"],
                "has_artifact": bool(row["artifact_path"])}

    def lab_registry_compare(self, model_ids: list[int]) -> dict:
        return {"models": [self.lab_registry_get(mid) for mid in model_ids]}

    def lab_registry_delete(self, model_id: int, source: str = "ui") -> dict:
        row = self._lab_model_row(model_id)
        path = row["artifact_path"]
        self.meta.delete_model(model_id)
        if path:
            Path(path).unlink(missing_ok=True)
        return {"ok": True, "model_id": model_id}

    def lab_report(self, dataset_name: str, model_id: Optional[int] = None, eval_dataset: Optional[str] = None,
                    optimize: bool = False, optimize_params: Optional[dict] = None, source: str = "ui") -> dict:
        dataset_row = self._dataset_row(dataset_name)

        def do():
            eda_result = self.lab_eda_profile(dataset_row["name"], source="agent")
            model_result = None
            diagnostics_result = None
            optimize_result = None
            if model_id:
                model_result = self.lab_registry_get(model_id)
                diagnostics_result = self.lab_model_evaluate(model_id, eval_dataset, source="agent")
                if optimize:
                    optimize_result = self.lab_model_optimize(model_id, source="agent", **(optimize_params or {}))
            out_path = self.config.exports_dir / f"lab_report_{dataset_row['name']}_{int(self.now())}.pdf"
            path = lab_report_mod.build_report(out_path, dataset_row["name"], eda_result, model_result,
                                                 diagnostics_result, optimize_result)
            return {"path": str(path), "_log_summary": f"Lab report for {dataset_row['name']!r} -> {path.name}"}

        return self._log("lab_report", source, dataset_row["name"], {"model_id": model_id},
                          lambda: self.run_heavy(do, timeout=MAX_LAB_TIMEOUT_S))

    def lab_report_path(self, path: str) -> Path:
        """Resolve a Lab report path (as returned by `lab_report`) to a real
        file inside the exports directory — never anything else on disk."""
        exports_dir = self.config.exports_dir.resolve()
        candidate = Path(path).resolve()
        if exports_dir not in candidate.parents or not candidate.is_file():
            raise LookupError(f"report file not found: {path!r}")
        return candidate

    # ---- lab: visual pipeline --------------------------------------------------
    def lab_pipeline_graph(self, dataset_name: str) -> dict:
        dataset_row = self._dataset_row(dataset_name)
        steps = self.recipe(dataset_row["name"], "show")["steps"]
        graph = lab_pipeline.dataset_graph(dataset_row["current_version"], steps)
        graph["dataset"] = dataset_row["name"]
        return graph

    def lab_pipeline_apply(self, dataset_name: str, graph: dict, dry_run: bool = False, source: str = "ui") -> dict:
        dataset_row = self._dataset_row(dataset_name)

        def do():
            import json as _json

            steps = lab_pipeline.validate_graph(graph)
            if dry_run:
                # a preview never mutates version history, so it never needs the per-dataset write lock
                v0 = self._version_row(dataset_row, 0)
                current_table = v0["table_name"]
                temp_tables = []
                row_count, columns = v0["row_count"], _json.loads(v0["columns_json"])
                try:
                    for i, step in enumerate(steps):
                        new_table = f"__pipeline_preview_{dataset_row['id']}_{i}_{int(self.now() * 1000)}"
                        _, row_count, columns = self.engine.apply_step(current_table, new_table, step["op"],
                                                                         step["params"], self._resolve_table_by_name)
                        temp_tables.append(new_table)
                        current_table = new_table
                    preview_rows = self.engine.query(f'SELECT * FROM "{current_table}"', limit=20)["rows"]
                    return {"dry_run": True, "steps": steps, "row_count": row_count, "columns": columns,
                            "preview_rows": preview_rows,
                            "_log_summary": f"pipeline preview for {dataset_row['name']!r}: {len(steps)} step(s)"}
                finally:
                    for t in temp_tables:
                        self.engine.drop_table(t)
            # apply for real: branch off v0, discarding every recorded step after it (same rule as transform_apply)
            with self._dataset_lock(dataset_row["id"]):
                fresh = self.meta.get_dataset_by_id(dataset_row["id"])
                if fresh is None:
                    raise NotFoundError(f"dataset {dataset_row['name']!r} no longer exists")
                v0 = self._version_row(fresh, 0)
                self.retire(self.meta.delete_versions_after(fresh["id"], 0))
                current_table = v0["table_name"]
                current_version = 0
                for step in steps:
                    new_version = current_version + 1
                    new_table = f"ds_{fresh['id']}_v{new_version}"
                    select_sql, row_count, columns = self.engine.apply_step(current_table, new_table, step["op"],
                                                                              step["params"], self._resolve_table_by_name)
                    self.meta.add_version(fresh["id"], new_version, current_version, step["op"], step["params"],
                                            select_sql, new_table, row_count, columns)
                    self.meta.set_current_version(fresh["id"], new_version)
                    current_table, current_version = new_table, new_version
                row = self.meta.get_dataset_by_id(fresh["id"])
            self._refresh_view(row)
            summary = self.dataset_summary(row)
            summary["_log_summary"] = f"applied pipeline graph to {dataset_row['name']!r}: {len(steps)} step(s) -> v{current_version}"
            return summary

        return self._log("lab_pipeline_apply", source, dataset_row["name"], {"dry_run": dry_run, "n_nodes": len(graph.get("nodes", []))},
                          lambda: self.run_heavy(do, timeout=MAX_LAB_TIMEOUT_S))
