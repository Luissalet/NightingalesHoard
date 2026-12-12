"""Business terms from the family's central memory, offered as suggestions.

The central memory keeps an ontology: business terms with the tables and columns where each lives, joins between
tables (also across apps) and SQL statements, each ``proposed``, ``ratified`` or ``rejected`` by a person. This module
reads the *ratified* part of it through the hub and uses it to annotate Nightingale's datasets:

* a column whose name (or one of the term's aliases) matches a term gets the term, its short definition and, when the
  ontology states them, its unit and type; a column the names do not explain can be looked up by meaning
  (``mopple_term``, which ranks by names and by embedding when the memory has the model loaded);
* a dataset that looks like a table of the ontology (by name or by sharing most of its columns) inherits that table's
  ratified joins, offered as join suggestions with the local datasets that could sit on the other side;
* ratified SQL whose terms the dataset carries is offered as an applicable metric, with a local version of the
  statement when every table it reads has a local counterpart.

Everything is a suggestion: nothing is applied, and nothing is ever written to the central memory. Reads are
``mopple_ontology`` with ``action`` ``terms``/``joins``/``sql`` and ``mopple_term``.

The setting ``knowledge.ontology`` is ``off`` or ``suggest`` (``NIGHTINGALE_KNOWLEDGE_ONTOLOGY`` wins over
``<data-dir>/knowledge.json``). Unset, it behaves as ``suggest`` and simply reports ``unavailable`` when the memory
cannot be reached. Every lookup has one short deadline (:data:`TIMEOUT_S`); the ratified lists are cached in memory
for :data:`CACHE_TTL_S` and a failure is not retried for :data:`RETRY_AFTER_S`, so a slow, stopped or missing memory
never slows a tool down more than once in a while. Nothing here raises.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

SETTING_KEY = "knowledge.ontology"
SETTING_ENV = "NIGHTINGALE_KNOWLEDGE_ONTOLOGY"
SETTING_FILE = "knowledge.json"
MODES = ("off", "suggest")

TIMEOUT_S = 1.5             # the whole lookup (lists + meaning) for one call
CACHE_TTL_S = 300.0         # the ratified terms, joins and SQL
RETRY_AFTER_S = 30.0        # after a failure, answer "unavailable" at once for this long
MEANING_LOOKUPS = 6         # columns looked up by meaning per call, at most
MEANING_MIN_SCORE = 0.5     # the memory's own ranking score (exact name 2+, shared words up to 1, meaning above)
SHAPE_MIN_COLUMNS = 3       # a dataset "is" a table of the ontology when it shares this many columns...
SHAPE_MIN_SHARE = 0.6       # ...and this share of the table's columns
MAX_PLACES = 3              # where a term lives, shown per annotation

#: ``(tool, arguments, timeout_s) -> {"ok": bool, "data": <tool result>, "error": str}``
Caller = Callable[[str, dict, float], dict]

_SPLIT = re.compile(r"[^0-9a-zA-Z]+|(?<=[a-z0-9])(?=[A-Z])")
_SUFFIXES = (("ies", "y"), ("sses", "ss"), ("ches", "ch"), ("shes", "sh"), ("xes", "x"), ("s", ""))
_REF_SUFFIXES = ("id", "uuid", "key", "fk")
_TECHNICAL = frozenset("""id uuid rowid created created_at updated updated_at deleted deleted_at modified modified_at
    inserted_at ts timestamp version revision hash sha sha256 checksum etag raw payload json data meta metadata blob
    sort_order position ordinal seq sequence""".split())
_SQL_NAME = re.compile(r'\b([A-Za-z_][A-Za-z0-9_]*)\."([^"]+)"')


# ---- names (the same reading of names the central memory uses) ---------------------------------------------------

def fold(text: Any) -> str:
    text = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def words(name: Any) -> list[str]:
    return [fold(w) for w in _SPLIT.split(unicodedata.normalize("NFKC", str(name or ""))) if w]


def singular(word: str) -> str:
    if len(word) <= 3 or word.endswith(("ss", "us", "is")):
        return word
    for suffix, replacement in _SUFFIXES:
        if word.endswith(suffix):
            return word[: len(word) - len(suffix)] + replacement
    return word


def phrase(name: Any) -> str:
    """``Due_Dates`` -> ``due date``: the words of a name, folded and singular, for comparing names."""
    return " ".join(singular(w) for w in words(name))


def reference_target(column: str) -> str:
    """``customer_id`` -> ``customer``; empty when the name does not point at anything."""
    parts = words(column)
    if len(parts) > 1 and parts[-1] in _REF_SUFFIXES:
        return phrase(" ".join(parts[:-1]))
    return ""


def is_technical(column: str) -> bool:
    parts = words(column)
    return not parts or "_".join(parts) in _TECHNICAL or (len(parts) == 1 and parts[0] in _TECHNICAL)


# ---- the setting ---------------------------------------------------------------------------------------------------

def read_setting(data_dir: Path | str | None) -> tuple[str, str]:
    """``(mode, origin)``; origin is ``env``, ``file`` or ``default`` (``suggest`` when the memory is reachable)."""
    env = (os.environ.get(SETTING_ENV) or "").strip().lower()
    if env in MODES:
        return env, "env"
    if data_dir is not None:
        try:
            data = json.loads((Path(data_dir) / SETTING_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        value = str(data.get("ontology") or "").strip().lower() if isinstance(data, dict) else ""
        if value in MODES:
            return value, "file"
    return "suggest", "default"


def write_setting(data_dir: Path | str, mode: str) -> str:
    mode = str(mode or "").strip().lower()
    if mode not in MODES:
        raise ValueError(f"{SETTING_KEY} must be one of {', '.join(MODES)}")
    path = Path(data_dir) / SETTING_FILE
    try:
        current = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        current = {}
    current = current if isinstance(current, dict) else {}
    current["ontology"] = mode
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(current, indent=2), encoding="utf-8")
    tmp.replace(path)
    return mode


# ---- talking to the central memory ---------------------------------------------------------------------------------

def hub_caller(tool: str, arguments: dict, timeout_s: float) -> dict:
    """One read-only tool of the central memory through the hub (the shared family client)."""
    from .hoard_link import family
    from .hoard_link.service_contracts import OWNERS

    if not family.status().get("app"):
        return {"ok": False, "error": "the family client is not configured (the app runs outside the hub)"}
    owner = OWNERS.get("know", "mopple")
    raw = family.call(owner, tool, arguments, timeout=timeout_s)
    if not isinstance(raw, dict):
        return {"ok": False, "error": "unexpected answer from the hub"}
    if not raw.get("ok"):
        status = raw.get("status")
        detail = raw.get("error") or (f"HTTP {status}" if status else "no answer")
        return {"ok": False, "error": f"{owner}: {str(detail)[:200]}"}
    data = raw.get("result")
    if isinstance(data, dict) and data.get("ok") is False:
        return {"ok": False, "error": str(data.get("error") or "the tool failed")[:200], "data": data}
    return {"ok": True, "data": data}


def _in_thread(fn: Callable[[], Any], deadline: float) -> tuple[bool, Any]:
    """Run ``fn`` in a daemon thread and wait until ``deadline`` (monotonic). ``(finished, result_or_exception)``."""
    box: dict[str, Any] = {}

    def work():
        try:
            box["value"] = fn()
        except Exception as exc:  # noqa: BLE001 - reported to the caller as a reason
            box["value"] = exc

    thread = threading.Thread(target=work, name="nightingale-ontology", daemon=True)
    thread.start()
    thread.join(max(0.0, deadline - time.monotonic()))
    return ("value" in box), box.get("value")


class Snapshot:
    """The ratified part of the ontology, indexed for matching names."""

    def __init__(self, terms: list[dict], joins: list[dict], sql: list[dict]):
        self.terms = [t for t in terms if isinstance(t, dict) and t.get("state") == "ratified"]
        self.joins = [j for j in joins if isinstance(j, dict) and j.get("state") == "ratified"]
        self.sql = [s for s in sql if isinstance(s, dict) and s.get("state") == "ratified"]
        self.by_id = {t["id"]: t for t in self.terms if t.get("id")}
        self.names: dict[str, list[tuple[dict, str]]] = {}
        self.sql_names: dict[str, tuple[str, str]] = {}
        for term in self.terms:
            for name, how in self._names_of(term):
                bucket = self.names.setdefault(name, [])
                if all(t["id"] != term["id"] for t, _ in bucket):
                    bucket.append((term, how))
            for table in term.get("tables") or []:
                if table.get("sql_name"):
                    self.sql_names[table["sql_name"]] = (table.get("source", ""), table.get("table", ""))
        for bucket in self.names.values():       # a term named so wins over one that only has it as an alias
            bucket.sort(key=lambda item: item[1] != "name")

    @staticmethod
    def _names_of(term: dict) -> Iterable[tuple[str, str]]:
        name = phrase(term.get("name"))
        if name:
            yield name, "name"
        for alias in [term.get("name_es"), *(term.get("synonyms") or [])]:
            alias = phrase(alias)
            if alias and alias != name:
                yield alias, "alias"

    def entity_tables(self) -> list[tuple[dict, dict]]:
        return [(term, table) for term in self.terms if term.get("kind") == "entity" for table in term.get("tables") or []]


_TERM_KEYS = ("term", "term_id", "kind", "name_es", "definition", "unit", "data_type")


# ---- the hints -----------------------------------------------------------------------------------------------------

def _short(term: dict) -> dict:
    out = {"term": term.get("name"), "term_id": term.get("id"), "kind": term.get("kind")}
    if term.get("name_es"):
        out["name_es"] = term["name_es"]
    out["definition"] = term.get("description") or ""
    for key in ("unit", "data_type", "type"):       # stated by the ontology only when it knows them
        if term.get(key):
            out["unit" if key == "unit" else "data_type"] = term[key]
    return out


def _places(term: dict, column: Optional[str] = None) -> list[str]:
    """Where a term lives (``source.table`` or ``source.table.column``); for a column, the same-named columns first."""
    out = []
    for table in term.get("tables") or []:
        where = ".".join(p for p in (table.get("source"), table.get("table")) if p)
        if term.get("kind") == "entity":
            out.append(where)
            continue
        cols = [c.get("name") for c in table.get("columns") or [] if c.get("name")]
        if column is not None:
            cols = [c for c in cols if phrase(c) == phrase(column)] or cols
        out.extend(f"{where}.{c}" for c in cols)
    return out[:MAX_PLACES]


class OntologyHints:
    def __init__(self, data_dir: Path | str | None, caller: Optional[Caller] = None,
                 clock: Callable[[], float] = time.monotonic):
        self.data_dir = Path(data_dir) if data_dir is not None else None
        self.caller = caller or hub_caller
        self.clock = clock
        self._lock = threading.Lock()
        self._snapshot: Optional[Snapshot] = None
        self._snapshot_until = 0.0
        self._down_until = 0.0
        self._down_reason = ""
        self._meaning: dict[str, tuple[float, Optional[dict]]] = {}
        self.calls = 0          # tool calls made to the memory (tests and diagnostics)
        # what the hub's memory panel reads (``status``): counters since start, never a term or a column name
        self._stats: dict[str, Any] = {"served": 0, "errors": 0, "last_error": "", "last_ok": None,
                                       "last_error_at": None, "last_ms": None, "reachable": None, "terms": None}

    def status(self) -> dict:
        """The ``ontology`` lane of the ``knowledge`` block in ``/api/health``: reading ratified terms, joins and metrics
        from the central memory. Counts and times only."""
        mode = self.setting()["value"]
        with self._lock:
            stats = dict(self._stats)
        if mode == "off":
            return {"backend": "local", "effective": "local", "note": f"{SETTING_KEY} is off: nothing is read"}
        lane = {"backend": "mopple", "effective": "mopple", "served_by_mopple": stats["served"], "errors": stats["errors"],
                "last_error": stats["last_error"], "mopple_reachable": stats["reachable"], "last_ok": stats["last_ok"],
                "last_error_at": stats["last_error_at"], "last_mopple_ms": stats["last_ms"]}
        if stats["terms"] is not None:
            lane["note"] = f"{stats['terms']} ratified terms"
        return lane

    def _record(self, ok: bool, reason: str = "", ms: Optional[float] = None, terms: Optional[int] = None) -> None:
        stamp = datetime.now(timezone.utc).isoformat()
        with self._lock:
            if ok:
                self._stats.update(reachable=True, last_ok=stamp, last_ms=ms, terms=terms)
            else:
                self._stats.update(reachable=False, last_error=str(reason)[:300], last_error_at=stamp,
                                   errors=self._stats["errors"] + 1)

    # ---- setting ----
    def setting(self) -> dict:
        mode, origin = read_setting(self.data_dir)
        return {"key": SETTING_KEY, "value": mode, "origin": origin, "modes": list(MODES),
                "timeout_s": TIMEOUT_S, "cache_s": CACHE_TTL_S}

    def set_setting(self, mode: str) -> dict:
        if self.data_dir is None:
            raise ValueError("no data folder to keep the setting in")
        write_setting(self.data_dir, mode)
        return self.setting()

    def forget(self) -> None:
        with self._lock:
            self._snapshot, self._snapshot_until, self._down_until, self._down_reason = None, 0.0, 0.0, ""
            self._meaning.clear()

    # ---- reading the memory ----
    def _call(self, tool: str, args: dict, timeout_s: float) -> dict:
        self.calls += 1
        return self.caller(tool, args, timeout_s)

    def snapshot(self, deadline: float) -> tuple[Optional[Snapshot], str, bool]:
        """``(snapshot, reason, cached)``: the ratified lists, from the cache when fresh."""
        now = self.clock()
        with self._lock:
            if self._snapshot is not None and now < self._snapshot_until:
                self._stats["served"] += 1
                return self._snapshot, "", True
            if now < self._down_until:
                return None, f"{self._down_reason} (next try in {int(self._down_until - now) + 1} s)", False
        started = time.monotonic()
        wanted = {"terms": "terms", "joins": "joins", "sql": "sql"}
        budget = max(0.1, deadline - time.monotonic())
        results: dict[str, Any] = {}
        threads = []
        for action in wanted:
            def work(action=action):
                results[action] = self._call("mopple_ontology", {"action": action}, budget)
            thread = threading.Thread(target=work, name=f"nightingale-ontology-{action}", daemon=True)
            thread.start()
            threads.append(thread)
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        reason = ""
        if len(results) < len(wanted):
            reason = f"the central memory did not answer within {TIMEOUT_S:g} s"
        else:
            failed = [r for r in results.values() if not isinstance(r, dict) or not r.get("ok")]
            if failed:
                first = failed[0]
                reason = str(first.get("error") if isinstance(first, dict) else "no answer") or "no answer"
        if not reason:
            try:
                snap = Snapshot(list((results["terms"]["data"] or {}).get("terms") or []),
                                list((results["joins"]["data"] or {}).get("joins") or []),
                                list((results["sql"]["data"] or {}).get("sql") or []))
            except (AttributeError, TypeError) as exc:
                reason = f"unexpected answer from the central memory ({type(exc).__name__})"
        self._record(not reason, reason, round((time.monotonic() - started) * 1000, 1),
                     None if reason else len(snap.terms))
        with self._lock:
            if reason:
                self._down_until, self._down_reason = self.clock() + RETRY_AFTER_S, reason
                return None, reason, False
            self._snapshot, self._snapshot_until = snap, self.clock() + CACHE_TTL_S
            self._down_until, self._down_reason = 0.0, ""
            self._stats["served"] += 1
            return snap, "", False

    def _lookup_meaning(self, snap: Snapshot, names: list[str], deadline: float) -> tuple[dict[str, dict], str]:
        """Ask the memory for the closest ratified term of each name (cached). ``(found, state)``."""
        found: dict[str, dict] = {}
        todo = []
        now = self.clock()
        with self._lock:
            for name in names:
                hit = self._meaning.get(name)
                if hit and now < hit[0]:
                    if hit[1] is not None:
                        found[name] = hit[1]
                else:
                    todo.append(name)
        if not todo:
            return found, "done"
        if deadline - time.monotonic() < 0.15:
            return found, "skipped"
        answers: dict[str, Any] = {}

        def ask(name: str):
            answers[name] = self._call("mopple_term", {"term": name}, max(0.1, deadline - time.monotonic()))

        threads = [threading.Thread(target=ask, args=(n,), daemon=True) for n in todo]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        for name in todo:
            answer = answers.get(name)
            if answer is None:
                continue
            best = None
            if isinstance(answer, dict) and answer.get("ok"):
                for term in (answer.get("data") or {}).get("terms") or []:
                    if term.get("id") in snap.by_id and float(term.get("score") or 0) >= MEANING_MIN_SCORE:
                        best = {**snap.by_id[term["id"]], "score": round(float(term.get("score") or 0), 3)}
                        break
            elif not (isinstance(answer, dict) and "no term" in str(answer.get("error", "")).lower()):
                continue          # a failure is not remembered as "nothing found"
            with self._lock:
                self._meaning[name] = (self.clock() + CACHE_TTL_S, best)
            if best is not None:
                found[name] = best
        return found, "done" if len(answers) == len(todo) else "partial"

    # ---- matching ----
    @staticmethod
    def match_column(snap: Snapshot, column: str) -> Optional[tuple[dict, str]]:
        name = phrase(column)
        for term, how in snap.names.get(name, []):
            return term, how
        target = reference_target(column)
        if target:
            for term, how in snap.names.get(target, []):
                if term.get("kind") == "entity":
                    return term, "reference"
        return None

    @staticmethod
    def match_dataset(snap: Snapshot, name: str, columns: list[dict]) -> list[dict]:
        """The tables of the ontology this dataset looks like: by its name, or by sharing most of their columns."""
        mine = {fold(c.get("name")) for c in columns if c.get("name")}
        wanted = phrase(name)
        out: list[dict] = []
        for term, table in snap.entity_tables():
            names = {n: how for n, how in Snapshot._names_of(term)}
            cols = {fold(c.get("name")) for c in table.get("columns") or [] if c.get("name")}
            shared = mine & cols
            how = None
            if wanted in names or phrase(table.get("table")) == wanted:
                how = "name" if names.get(wanted, "name") == "name" else "alias"
            elif len(shared) >= SHAPE_MIN_COLUMNS and cols and len(shared) / len(cols) >= SHAPE_MIN_SHARE:
                how = "columns"
            if how:
                out.append({**_short(term), "source": table.get("source"), "table": table.get("table"),
                            "match": how, "shared_columns": len(shared), "table_columns": len(cols)})
        out.sort(key=lambda m: (m["match"] == "columns", -m["shared_columns"]))
        return out

    def _annotate(self, snap: Snapshot, dataset: str, columns: list[dict], catalog: dict[str, list[dict]],
                  deadline: float, meaning: bool = True) -> dict:
        annotations, unmatched = [], []
        for col in columns:
            name = col.get("name")
            if not name:
                continue
            hit = self.match_column(snap, name)
            if hit is None:
                unmatched.append(col)
                continue
            term, how = hit
            annotations.append({"column": name, "column_type": col.get("type"), **_short(term), "match": how,
                                "lives_in": _places(term, None if how == "reference" else name)})
        meaning_state = "off"
        if meaning:
            names = []
            for col in unmatched:
                key = phrase(col["name"])
                if key and len(key) >= 3 and not is_technical(col["name"]) and key not in names:
                    names.append(key)
            names = names[:MEANING_LOOKUPS]
            found, meaning_state = self._lookup_meaning(snap, names, deadline) if names else ({}, "done")
            for col in list(unmatched):
                term = found.get(phrase(col["name"]))
                if term is not None:
                    annotations.append({"column": col["name"], "column_type": col.get("type"), **_short(term),
                                        "match": "meaning", "score": term.get("score"), "lives_in": _places(term)})
                    unmatched.remove(col)
        tables = self.match_dataset(snap, dataset, columns)
        recognised = {a["term_id"] for a in annotations} | {t["term_id"] for t in tables}
        return {"columns": annotations, "dataset": tables, "joins": self._joins(snap, dataset, columns, tables, catalog),
                "metrics": self._metrics(snap, dataset, tables, recognised, catalog),
                "unmatched_columns": len(unmatched), "meaning_lookup": meaning_state}

    def _local_matches(self, snap: Snapshot, source: str, table: str, column: str, catalog: dict[str, list[dict]],
                       skip: str) -> list[str]:
        out = []
        for other, cols in catalog.items():
            if other == skip or not any(fold(c.get("name")) == fold(column) for c in cols):
                continue
            if any(m["source"] == source and m["table"] == table for m in self.match_dataset(snap, other, cols)):
                out.append(other)
        return out[:5]

    def _joins(self, snap: Snapshot, dataset: str, columns: list[dict], tables: list[dict],
               catalog: dict[str, list[dict]]) -> list[dict]:
        mine = {fold(c.get("name")): c.get("name") for c in columns if c.get("name")}
        like = {(t["source"], t["table"]) for t in tables}
        out, seen = [], set()
        for join in snap.joins:
            left, right = join.get("left") or {}, join.get("right") or {}
            for side, other in ((left, right), (right, left)):
                column = mine.get(fold(side.get("column")))
                if not column:
                    continue
                if (side.get("source"), side.get("table")) in like:
                    because = f"the dataset looks like {side.get('source')}.{side.get('table')}"
                elif reference_target(column):
                    because = f"the column {column!r} has the name of the joined column"
                else:
                    continue
                key = (column, other.get("source"), other.get("table"), other.get("column"))  # one per target
                if key in seen:
                    continue
                seen.add(key)
                local = self._local_matches(snap, other.get("source"), other.get("table"), other.get("column"),
                                            catalog, dataset)
                out.append({"ontology_join": join.get("id"), "column": column,
                            "joins_to": {"source": other.get("source"), "table": other.get("table"),
                                         "column": other.get("column")},
                            "matched_rows": join.get("matched_rows"), "because": because, "local_datasets": local,
                            **({"try": {"tool": "data_join_preview", "dataset": dataset, "other_dataset": local[0],
                                        "on": [{"left": column, "right": other.get("column")}]}} if local else {})})
        return out

    def _metrics(self, snap: Snapshot, dataset: str, tables: list[dict], recognised: set[str],
                 catalog: dict[str, list[dict]]) -> list[dict]:
        out = []
        for stmt in snap.sql:
            terms = [t for t in stmt.get("terms") or [] if t in recognised]
            if not terms:
                continue
            entry = {"ontology_sql": stmt.get("id"), "question": stmt.get("question"), "sql": stmt.get("sql"),
                     "because": [snap.by_id[t].get("name") for t in terms if t in snap.by_id],
                     "runs_in": "central memory (mopple_query with sql)"}
            local_sql = self._localise(snap, stmt.get("sql") or "", dataset, tables, catalog)
            if local_sql:
                entry["local_sql"] = local_sql
                entry["local_note"] = "adapted to local dataset names, not run: check it with data_query"
            out.append(entry)
        return out[:10]

    def _localise(self, snap: Snapshot, sql: str, dataset: str, tables: list[dict],
                  catalog: dict[str, list[dict]]) -> str:
        """The statement over local datasets, when every table it reads has a local counterpart."""
        names = set(m.group(0) for m in _SQL_NAME.finditer(sql))
        if not names:
            return ""
        mapping: dict[str, str] = {}
        for sql_name in names:
            place = snap.sql_names.get(sql_name)
            if place is None:
                return ""
            if any((t["source"], t["table"]) == place for t in tables):
                mapping[sql_name] = dataset
                continue
            local = next((other for other, cols in catalog.items() if other != dataset
                          and any((m["source"], m["table"]) == place for m in self.match_dataset(snap, other, cols))), None)
            if local is None:
                return ""
            mapping[sql_name] = local
        out = sql
        for sql_name, local in mapping.items():
            out = out.replace(sql_name, '"' + local.replace('"', '""') + '"')
        return out

    # ---- public entry points ----
    def _unavailable(self, reason: str, setting: dict) -> dict:
        return {"status": "unavailable", "reason": reason, "setting": setting["value"]}

    def annotate(self, dataset: str, columns: list[dict], catalog: dict[str, list[dict]] | None = None) -> dict:
        """The ``ontology`` block of a dataset's description: matched columns, the tables it looks like, joins and
        metrics. Always a dict with ``status`` ``ok``, ``off`` or ``unavailable`` (with the ``reason``)."""
        setting = self.setting()
        if setting["value"] == "off":
            return {"status": "off", "setting": "off"}
        try:
            deadline = time.monotonic() + TIMEOUT_S
            snap, reason, cached = self.snapshot(deadline)
            if snap is None:
                return self._unavailable(reason, setting)
            body = self._annotate(snap, dataset, columns, catalog or {}, deadline)
            return {"status": "ok", "setting": setting["value"], "cached": cached, "ratified_terms": len(snap.terms),
                    **body, "note": "suggestions from the central memory's ratified ontology; nothing was applied"}
        except Exception as exc:  # noqa: BLE001 - the tools answer as before whatever happens here
            return self._unavailable(f"internal error: {type(exc).__name__}: {exc}"[:200], setting)

    def terms(self, catalog: dict[str, list[dict]], *, dataset: Optional[str] = None, term: Optional[str] = None,
              limit: int = 50) -> dict:
        """``data_terms``: the terms of one dataset, where a term appears locally, or every ratified term."""
        setting = self.setting()
        if setting["value"] == "off":
            return {"status": "off", "setting": "off"}
        try:
            deadline = time.monotonic() + TIMEOUT_S
            snap, reason, cached = self.snapshot(deadline)
            if snap is None:
                return self._unavailable(reason, setting)
            head = {"status": "ok", "setting": setting["value"], "cached": cached, "ratified_terms": len(snap.terms)}
            if dataset is not None:
                body = self._annotate(snap, dataset, catalog.get(dataset, []), catalog, deadline)
                listed: dict[str, dict] = {}
                for item in body["columns"]:
                    entry = listed.setdefault(item["term_id"], {k: item[k] for k in _TERM_KEYS if k in item})
                    entry.setdefault("columns", []).append({"column": item["column"], "match": item["match"]})
                for item in body["dataset"]:
                    entry = listed.setdefault(item["term_id"], {k: item[k] for k in _TERM_KEYS if k in item})
                    entry.setdefault("tables", []).append({"source": item["source"], "table": item["table"],
                                                           "match": item["match"]})
                return {**head, "dataset": dataset, "terms": list(listed.values())[:limit], **body}
            if term is not None:
                return {**head, "query": term, **self._search(snap, term, catalog, deadline, limit)}
            rows = []
            for t in snap.terms:
                rows.append({**_short(t), "local_datasets": self._present_in(snap, t, catalog)[:10]})
            rows.sort(key=lambda r: (-len(r["local_datasets"]), str(r["term"])))
            return {**head, "terms": rows[:limit], "total": len(rows)}
        except Exception as exc:  # noqa: BLE001
            return self._unavailable(f"internal error: {type(exc).__name__}: {exc}"[:200], setting)

    def _present_in(self, snap: Snapshot, term: dict, catalog: dict[str, list[dict]]) -> list[dict]:
        out = []
        for name, cols in catalog.items():
            hits = []
            for col in cols:
                hit = self.match_column(snap, col.get("name") or "")
                if hit is not None and hit[0].get("id") == term.get("id"):
                    hits.append({"column": col["name"], "match": hit[1]})
            tables = [m for m in self.match_dataset(snap, name, cols) if m["term_id"] == term.get("id")]
            if hits or tables:
                out.append({"dataset": name, "columns": hits,
                            **({"looks_like": [f"{m['source']}.{m['table']}" for m in tables]} if tables else {})})
        return out

    def _search(self, snap: Snapshot, text: str, catalog: dict[str, list[dict]], deadline: float, limit: int) -> dict:
        found: list[tuple[dict, str]] = list(snap.names.get(phrase(text), []))
        lookup = "not needed"
        if not found:
            meaning, lookup = self._lookup_meaning(snap, [phrase(text)], deadline)
            if phrase(text) in meaning:
                found = [(meaning[phrase(text)], "meaning")]
        rows = []
        for term, how in found[:limit]:
            rows.append({**_short(term), "match": how, "lives_in": _places(term),
                         "local_datasets": self._present_in(snap, term, catalog)})
        return {"terms": rows, "meaning_lookup": lookup}
