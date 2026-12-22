"""SQLite metadata store: sources, datasets, versions/steps, quality rules and
results, charts, dashboards, models and the analysis log.

The connection itself (WAL, busy timeout, one shared connection behind one
re-entrant lock, row access by name, migrations) is the shared `sqlkit.Database`
of Hoard Link. The actual columnar data lives in DuckDB (`workbench/engine.py`);
this file only ever stores small JSON metadata plus the analysis log, so it is
safe to hit from any request without touching the single DuckDB connection.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Iterable, Optional

from .hoard_link import sqlkit

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '{}',
    incremental_key TEXT,
    created_at TEXT NOT NULL,
    last_refreshed_at TEXT
);

CREATE TABLE IF NOT EXISTS datasets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    source_id INTEGER REFERENCES sources(id) ON DELETE SET NULL,
    current_version INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    parent_version INTEGER,
    op TEXT NOT NULL,
    params_json TEXT NOT NULL DEFAULT '{}',
    sql TEXT NOT NULL DEFAULT '',
    table_name TEXT NOT NULL,
    row_count INTEGER NOT NULL DEFAULT 0,
    columns_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    UNIQUE(dataset_id, version)
);

CREATE TABLE IF NOT EXISTS quality_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    params_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quality_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id INTEGER NOT NULL REFERENCES quality_rules(id) ON DELETE CASCADE,
    dataset_id INTEGER NOT NULL,
    version INTEGER NOT NULL,
    passed INTEGER NOT NULL,
    checked INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    sample_json TEXT NOT NULL DEFAULT '[]',
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS charts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    dataset_id INTEGER REFERENCES datasets(id) ON DELETE CASCADE,
    spec_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dashboards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    spec_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    dataset_id INTEGER REFERENCES datasets(id) ON DELETE CASCADE,
    dataset_version INTEGER NOT NULL,
    kind TEXT NOT NULL,
    target TEXT,
    features_json TEXT NOT NULL DEFAULT '[]',
    params_json TEXT NOT NULL DEFAULT '{}',
    metrics_json TEXT NOT NULL DEFAULT '{}',
    seed INTEGER NOT NULL DEFAULT 42,
    artifact_path TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    op_id TEXT UNIQUE NOT NULL,
    op TEXT NOT NULL,
    source TEXT NOT NULL,
    dataset TEXT,
    input_json TEXT NOT NULL DEFAULT '{}',
    output_summary TEXT NOT NULL DEFAULT '',
    ok INTEGER NOT NULL,
    error TEXT,
    elapsed_ms REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_log_op ON log(op);
CREATE INDEX IF NOT EXISTS idx_log_source ON log(source);
"""

MAX_LOG_JSON = 20_000


#: migration 2: the per-dashboard action log (undo/redo) and the snapshot each dashboard started from
_ACTIONS_SCHEMA = """
CREATE TABLE IF NOT EXISTS dashboard_initial (
    dashboard_id INTEGER PRIMARY KEY REFERENCES dashboards(id) ON DELETE CASCADE,
    state_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dashboard_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dashboard_id INTEGER NOT NULL REFERENCES dashboards(id) ON DELETE CASCADE,
    action_json TEXT NOT NULL,
    inverse_json TEXT NOT NULL,
    source TEXT NOT NULL,
    undone INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_dashboard_actions ON dashboard_actions(dashboard_id, id);
"""


#: migration 3: the stories ("relato con los datos") — the findings computed from one dataset version,
#: kept as JSON so the screen, the export and the agent read the same numbers.
_STORY_SCHEMA = """
CREATE TABLE IF NOT EXISTS stories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id INTEGER REFERENCES datasets(id) ON DELETE CASCADE,
    dataset TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    spec_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_stories_dataset ON stories(dataset_id);
"""


#: migration 4: receipts of the family handoffs and the published figures. A step of its own: a database that already
#: ran migration 1 never runs it again, so a table added there would be missing from every existing installation.
_HANDOFF_SCHEMA = """
CREATE TABLE IF NOT EXISTS family_deliveries (
    operation TEXT NOT NULL,
    origin TEXT NOT NULL,
    request_id TEXT NOT NULL,
    signature TEXT NOT NULL,
    receipt_json TEXT NOT NULL,
    PRIMARY KEY (operation, origin, request_id)
);

CREATE TABLE IF NOT EXISTS published_figures (
    id TEXT PRIMARY KEY,
    chart_id INTEGER NOT NULL,
    payload_json TEXT NOT NULL
);
"""


#: migration 5: the name of a step, which stays when its table is built again (empty: ``v<id>`` of the version).
_STEP_ID = "ALTER TABLE versions ADD COLUMN step_id TEXT NOT NULL DEFAULT '';"


#: migration 6: the versions another app holds figures of, kept when the history they belonged to is rebuilt. The id is the
#: one the version had, which is the revision the other app wrote down.
_KEPT_SCHEMA = """
ALTER TABLE versions ADD COLUMN handed_at TEXT;

CREATE TABLE IF NOT EXISTS kept_versions (
    id INTEGER PRIMARY KEY,
    dataset_id INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    parent_version INTEGER,
    op TEXT NOT NULL,
    params_json TEXT NOT NULL DEFAULT '{}',
    sql TEXT NOT NULL DEFAULT '',
    table_name TEXT NOT NULL,
    row_count INTEGER NOT NULL DEFAULT 0,
    columns_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    step_id TEXT NOT NULL DEFAULT '',
    handed_at TEXT,
    retired_at TEXT NOT NULL
);
"""

#: how many of them each dataset keeps; the oldest go first
KEPT_VERSIONS = 5


def connect(data_dir: Path) -> sqlkit.Database:
    """Open (and migrate) the metadata database in ``data_dir``. Databases made before the shared layer have no
    ``schema_version`` table: the one migration is idempotent (``CREATE ... IF NOT EXISTS``), so they open unchanged."""
    return sqlkit.Database(Path(data_dir) / "nightingale-meta.sqlite",
                           migrations=[_SCHEMA, _ACTIONS_SCHEMA, _STORY_SCHEMA, _HANDOFF_SCHEMA, _STEP_ID, _KEPT_SCHEMA],
                           foreign_keys=True)


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def capped_json(value: Any) -> str:
    text = json.dumps(value, default=str, ensure_ascii=False)
    if len(text) <= MAX_LOG_JSON:
        return text
    return json.dumps({"truncated": True, "preview": text[: MAX_LOG_JSON - 200]}, ensure_ascii=False)


class Meta:
    """The metadata queries, over a shared ``sqlkit.Database`` (one connection, one re-entrant lock, autocommit;
    the methods that change several rows at once run in a transaction)."""

    def __init__(self, database: sqlkit.Database):
        self.db = database

    def close(self) -> None:
        self.db.close()

    # ---- sources ----
    def add_source(self, name: str, kind: str, path: str, options: dict, incremental_key: str | None = None) -> int:
        return self.db.execute(
            "INSERT INTO sources (name, kind, path, options_json, incremental_key, created_at) VALUES (?,?,?,?,?,?)",
            (name, kind, path, json.dumps(options), incremental_key, now_iso()),
        ).lastrowid

    def set_source_options(self, source_id: int, options: dict) -> None:
        self.db.execute("UPDATE sources SET options_json=? WHERE id=?", (json.dumps(options), source_id))

    def touch_source(self, source_id: int) -> None:
        self.db.execute("UPDATE sources SET last_refreshed_at=? WHERE id=?", (now_iso(), source_id))

    def get_source(self, source_id: int) -> Optional[sqlite3.Row]:
        return self.db.one("SELECT * FROM sources WHERE id=?", (source_id,))

    def list_sources(self) -> list[sqlite3.Row]:
        return self.db.query("SELECT * FROM sources ORDER BY id")

    # ---- datasets ----
    def add_dataset(self, name: str, source_id: int | None) -> int:
        return self.db.execute(
            "INSERT INTO datasets (name, source_id, current_version, created_at) VALUES (?,?,0,?)",
            (name, source_id, now_iso()),
        ).lastrowid

    def get_dataset(self, name: str) -> Optional[sqlite3.Row]:
        return self.db.one("SELECT * FROM datasets WHERE name=?", (name,))

    def get_dataset_by_id(self, dataset_id: int) -> Optional[sqlite3.Row]:
        return self.db.one("SELECT * FROM datasets WHERE id=?", (dataset_id,))

    def list_datasets(self) -> list[sqlite3.Row]:
        return self.db.query("SELECT * FROM datasets ORDER BY name")

    def set_current_version(self, dataset_id: int, version: int) -> None:
        self.db.execute("UPDATE datasets SET current_version=? WHERE id=?", (version, dataset_id))

    def delete_dataset(self, dataset_id: int) -> None:
        self.db.execute("DELETE FROM datasets WHERE id=?", (dataset_id,))

    # ---- versions ----
    def add_version(self, dataset_id: int, version: int, parent_version: int | None, op: str,
                     params: dict, sql: str, table_name: str, row_count: int, columns: list[dict], step_id: str = "") -> int:
        return self.db.execute(
            "INSERT INTO versions (dataset_id, version, parent_version, op, params_json, sql, table_name, "
            "row_count, columns_json, created_at, step_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (dataset_id, version, parent_version, op, json.dumps(params), sql, table_name, row_count,
             json.dumps(columns), now_iso(), step_id),
        ).lastrowid

    def get_version(self, dataset_id: int, version: int) -> Optional[sqlite3.Row]:
        return self.db.one(
            "SELECT * FROM versions WHERE dataset_id=? AND version=?", (dataset_id, version)
        )

    def list_versions(self, dataset_id: int) -> list[sqlite3.Row]:
        return self.db.query(
            "SELECT * FROM versions WHERE dataset_id=? ORDER BY version", (dataset_id,)
        )

    def get_revision(self, revision_id: Any, dataset_id: Optional[int] = None) -> Optional[sqlite3.Row]:
        """The version with this id, also when its history was rebuilt and it was kept (then it has ``retired_at``)."""
        for table in ("versions", "kept_versions"):
            row = self.db.one(f"SELECT * FROM {table} WHERE id=? AND (? IS NULL OR dataset_id=?)",
                              (revision_id, dataset_id, dataset_id))
            if row is not None:
                return row
        return None

    def mark_handed(self, revision_id: int) -> None:
        """Another app holds figures of this version: it is kept when the history is rebuilt."""
        self.db.execute("UPDATE versions SET handed_at=COALESCE(handed_at, ?) WHERE id=?", (now_iso(), revision_id))

    def published_revisions(self) -> set[str]:
        """The versions a published figure was made from."""
        return {str(row["revision"]) for row in self.db.query(
            "SELECT DISTINCT json_extract(payload_json, '$.source.revision') AS revision FROM published_figures")}

    def keep_version(self, row: sqlite3.Row, table_name: str) -> list[sqlite3.Row]:
        """Keep a version whose history is being rebuilt, now in ``table_name``. Returns the ones it pushes out."""
        with self.db.tx():
            self.db.execute(
                "INSERT OR REPLACE INTO kept_versions (id, dataset_id, version, parent_version, op, params_json, sql, table_name, "
                "row_count, columns_json, created_at, step_id, handed_at, retired_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (row["id"], row["dataset_id"], row["version"], row["parent_version"], row["op"], row["params_json"], row["sql"],
                 table_name, row["row_count"], row["columns_json"], row["created_at"], row["step_id"], row["handed_at"], now_iso()))
            old = self.db.query("SELECT * FROM kept_versions WHERE dataset_id=? ORDER BY id DESC LIMIT -1 OFFSET ?",
                                (row["dataset_id"], KEPT_VERSIONS))
            for gone in old:
                self.db.execute("DELETE FROM kept_versions WHERE id=?", (gone["id"],))
            return old

    def list_kept_versions(self, dataset_id: int) -> list[sqlite3.Row]:
        return self.db.query("SELECT * FROM kept_versions WHERE dataset_id=? ORDER BY id", (dataset_id,))

    def delete_all_versions(self, dataset_id: int) -> list[sqlite3.Row]:
        """Remove (and return) every version of a dataset — used by refresh, which rebuilds
        the whole version history from a freshly re-ingested source."""
        with self.db.tx():
            rows = self.db.query("SELECT * FROM versions WHERE dataset_id=?", (dataset_id,))
            self.db.execute("DELETE FROM versions WHERE dataset_id=?", (dataset_id,))
            return rows

    def delete_versions_after(self, dataset_id: int, version: int) -> list[sqlite3.Row]:
        """Remove (and return) every version strictly greater than `version` — used when a new
        step branches off after an undo, discarding the redo stack it replaces."""
        with self.db.tx():
            rows = self.db.query(
                "SELECT * FROM versions WHERE dataset_id=? AND version>?", (dataset_id, version)
            )
            self.db.execute("DELETE FROM versions WHERE dataset_id=? AND version>?", (dataset_id, version))
            return rows

    # ---- quality ----
    def add_rule(self, dataset_id: int, name: str, kind: str, params: dict) -> int:
        return self.db.execute(
            "INSERT INTO quality_rules (dataset_id, name, kind, params_json, created_at) VALUES (?,?,?,?,?)",
            (dataset_id, name, kind, json.dumps(params), now_iso()),
        ).lastrowid

    def list_rules(self, dataset_id: int) -> list[sqlite3.Row]:
        return self.db.query("SELECT * FROM quality_rules WHERE dataset_id=? ORDER BY id", (dataset_id,))

    def get_rule(self, rule_id: int) -> Optional[sqlite3.Row]:
        return self.db.one("SELECT * FROM quality_rules WHERE id=?", (rule_id,))

    def delete_rule(self, rule_id: int) -> None:
        self.db.execute("DELETE FROM quality_rules WHERE id=?", (rule_id,))

    def add_result(self, rule_id: int, dataset_id: int, version: int, passed: bool, checked: int,
                    failed: int, sample: list, message: str) -> int:
        return self.db.execute(
            "INSERT INTO quality_results (rule_id, dataset_id, version, passed, checked, failed, "
            "sample_json, message, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (rule_id, dataset_id, version, int(passed), checked, failed, capped_json(sample), message, now_iso()),
        ).lastrowid

    def list_results(self, dataset_id: int, rule_id: int | None = None, limit: int = 50) -> list[sqlite3.Row]:
        if rule_id:
            return self.db.query(
                "SELECT * FROM quality_results WHERE dataset_id=? AND rule_id=? ORDER BY id DESC LIMIT ?",
                (dataset_id, rule_id, limit),
            )
        return self.db.query(
            "SELECT * FROM quality_results WHERE dataset_id=? ORDER BY id DESC LIMIT ?", (dataset_id, limit)
        )

    # ---- charts ----
    def add_chart(self, name: str, dataset_id: int | None, spec: dict) -> int:
        return self.db.execute(
            "INSERT INTO charts (name, dataset_id, spec_json, created_at) VALUES (?,?,?,?)",
            (name, dataset_id, json.dumps(spec), now_iso()),
        ).lastrowid

    def get_chart(self, chart_id: int) -> Optional[sqlite3.Row]:
        return self.db.one("SELECT * FROM charts WHERE id=?", (chart_id,))

    def list_charts(self) -> list[sqlite3.Row]:
        return self.db.query("SELECT * FROM charts ORDER BY id DESC")

    def delete_chart(self, chart_id: int) -> None:
        self.db.execute("DELETE FROM charts WHERE id=?", (chart_id,))

    # ---- dashboards ----
    def add_dashboard(self, name: str, spec: dict) -> int:
        return self.db.execute(
            "INSERT INTO dashboards (name, spec_json, created_at, updated_at) VALUES (?,?,?,?)",
            (name, json.dumps(spec), now_iso(), now_iso()),
        ).lastrowid

    def get_dashboard(self, dashboard_id: int) -> Optional[sqlite3.Row]:
        return self.db.one("SELECT * FROM dashboards WHERE id=?", (dashboard_id,))

    def list_dashboards(self) -> list[sqlite3.Row]:
        return self.db.query("SELECT * FROM dashboards ORDER BY id DESC")

    def update_dashboard(self, dashboard_id: int, spec: dict) -> None:
        self.db.execute(
            "UPDATE dashboards SET spec_json=?, updated_at=? WHERE id=?", (json.dumps(spec), now_iso(), dashboard_id)
        )

    def rename_dashboard(self, dashboard_id: int, name: str) -> None:
        self.db.execute("UPDATE dashboards SET name=?, updated_at=? WHERE id=?", (name, now_iso(), dashboard_id))

    # ---- dashboard action log ----
    def get_dashboard_initial(self, dashboard_id: int) -> Optional[sqlite3.Row]:
        return self.db.one("SELECT * FROM dashboard_initial WHERE dashboard_id=?", (dashboard_id,))

    def set_dashboard_initial(self, dashboard_id: int, state: dict) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO dashboard_initial (dashboard_id, state_json, created_at) VALUES (?,?,?)",
            (dashboard_id, json.dumps(state), now_iso()),
        )

    def add_dashboard_action(self, dashboard_id: int, action: dict, inverse: dict, source: str) -> int:
        return self.db.execute(
            "INSERT INTO dashboard_actions (dashboard_id, action_json, inverse_json, source, created_at) VALUES (?,?,?,?,?)",
            (dashboard_id, json.dumps(action), json.dumps(inverse), source, now_iso()),
        ).lastrowid

    def list_dashboard_actions(self, dashboard_id: int) -> list[sqlite3.Row]:
        return self.db.query("SELECT * FROM dashboard_actions WHERE dashboard_id=? ORDER BY id", (dashboard_id,))

    def set_dashboard_action_undone(self, action_id: int, undone: bool) -> None:
        self.db.execute("UPDATE dashboard_actions SET undone=? WHERE id=?", (int(undone), action_id))

    def drop_undone_dashboard_actions(self, dashboard_id: int) -> None:
        self.db.execute("DELETE FROM dashboard_actions WHERE dashboard_id=? AND undone=1", (dashboard_id,))

    # ---- models ----
    def add_model(self, name: str, dataset_id: int | None, dataset_version: int, kind: str, target: str | None,
                  features: list[str], params: dict, metrics: dict, seed: int, artifact_path: str | None) -> int:
        return self.db.execute(
            "INSERT INTO models (name, dataset_id, dataset_version, kind, target, features_json, params_json, "
            "metrics_json, seed, artifact_path, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (name, dataset_id, dataset_version, kind, target, json.dumps(features), json.dumps(params),
             json.dumps(metrics), seed, artifact_path, now_iso()),
        ).lastrowid

    def get_model(self, model_id: int) -> Optional[sqlite3.Row]:
        return self.db.one("SELECT * FROM models WHERE id=?", (model_id,))

    def list_models(self, dataset_id: int | None = None) -> list[sqlite3.Row]:
        if dataset_id:
            return self.db.query("SELECT * FROM models WHERE dataset_id=? ORDER BY id DESC", (dataset_id,))
        return self.db.query("SELECT * FROM models ORDER BY id DESC")

    def delete_model(self, model_id: int) -> None:
        self.db.execute("DELETE FROM models WHERE id=?", (model_id,))

    def set_model_artifact_path(self, model_id: int, path: str) -> None:
        self.db.execute("UPDATE models SET artifact_path=? WHERE id=?", (path, model_id))

    # ---- analysis log ----
    def next_log_id(self) -> str:
        row = self.db.one("SELECT COALESCE(MAX(seq), 0) + 1 AS n FROM log")
        return f"N-{row['n']:06d}"

    # ---- stories ----
    def add_story(self, dataset_id: int | None, dataset: str, title: str, spec: dict) -> int:
        return self.db.execute(
            "INSERT INTO stories (dataset_id, dataset, title, spec_json, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (dataset_id, dataset, title, json.dumps(spec, default=str), now_iso(), now_iso()),
        ).lastrowid

    def get_story(self, story_id: int) -> Optional[sqlite3.Row]:
        return self.db.one("SELECT * FROM stories WHERE id=?", (story_id,))

    def list_stories(self, dataset: str | None = None) -> list[sqlite3.Row]:
        if dataset:
            return self.db.query("SELECT * FROM stories WHERE dataset=? ORDER BY id DESC", (dataset,))
        return self.db.query("SELECT * FROM stories ORDER BY id DESC")

    def update_story(self, story_id: int, spec: dict, title: str | None = None) -> None:
        if title is None:
            self.db.execute("UPDATE stories SET spec_json=?, updated_at=? WHERE id=?",
                            (json.dumps(spec, default=str), now_iso(), story_id))
        else:
            self.db.execute("UPDATE stories SET spec_json=?, title=?, updated_at=? WHERE id=?",
                            (json.dumps(spec, default=str), title, now_iso(), story_id))

    def delete_story(self, story_id: int) -> None:
        self.db.execute("DELETE FROM stories WHERE id=?", (story_id,))

    def log(self, op: str, source: str, dataset: str | None, input_data: Any, output_summary: str,
             ok: bool, error: str | None, elapsed_ms: float) -> str:
        with self.db.tx():  # the id comes from the highest row: reading it and inserting must be one step
            op_id = self.next_log_id()
            self.db.execute(
                "INSERT INTO log (op_id, op, source, dataset, input_json, output_summary, ok, error, "
                "elapsed_ms, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (op_id, op, source, dataset, capped_json(input_data), output_summary[:2000], int(ok), error,
                 elapsed_ms, now_iso()),
            )
            return op_id

    def get_log(self, op_id: str) -> Optional[sqlite3.Row]:
        return self.db.one("SELECT * FROM log WHERE op_id=?", (op_id,))

    def search_log(self, q: str | None = None, source: str | None = None, dataset: str | None = None,
                    limit: int = 50) -> list[sqlite3.Row]:
        clauses, params = [], []
        if q:
            clauses.append("(op LIKE ? OR output_summary LIKE ? OR input_json LIKE ? OR op_id = ?)")
            like = f"%{q}%"
            params += [like, like, like, q]
        if source:
            clauses.append("source=?")
            params.append(source)
        if dataset:
            clauses.append("dataset=?")
            params.append(dataset)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        return self.db.query(f"SELECT * FROM log {where} ORDER BY seq DESC LIMIT ?", params)


def row_to_dict(row: Optional[sqlite3.Row]) -> Optional[dict]:
    return dict(row) if row is not None else None


def rows_to_list(rows: Iterable[sqlite3.Row]) -> list[dict]:
    return [dict(r) for r in rows]
