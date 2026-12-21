"""What Nightingale has and hands over: tables, charts, stories, dashboards and compiled workbooks (``docs/commons/materials`` of the Hub)."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any, Optional

from . import applang, recipes, tables
from .hoard_link import fam_materials as fm
from .workbench.engine import q

_FORMATS = {"table/csv": "csv", "table/xlsx": "xlsx", "table/json": "json", "table/parquet": "parquet"}


def _digest(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()[:16]


def _n(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _datasets(svc) -> list[dict[str, Any]]:
    out = []
    for d in svc.meta.list_datasets():
        v = svc.meta.get_version(d["id"], d["current_version"])
        if v is None:
            continue
        columns = json.loads(v["columns_json"] or "[]")
        link = tables.link_of(svc, d)
        out.append(fm.thing("dataset", d["id"], d["name"], updated=v["created_at"], created=d["created_at"], revision=str(v["id"]),
                            summary=f"{_n(v['row_count'])} filas, {len(columns)} columnas" + (f", de {link['title']}" if link else "")))
    return out


def _charts(svc) -> list[dict[str, Any]]:
    out = []
    for c in svc.meta.list_charts():
        dataset = svc.meta.get_dataset_by_id(c["dataset_id"]) if c["dataset_id"] else None
        if dataset is None:
            continue
        v = svc._version_row(dataset)
        out.append(fm.thing("chart", c["id"], c["name"], updated=max(c["created_at"], v["created_at"]), created=c["created_at"],
                            revision=_digest(c["spec_json"], v["id"]), summary=f"Con los datos de {dataset['name']}"))
    return out


def _stories(svc) -> list[dict[str, Any]]:
    out = []
    for s in svc.meta.list_stories():
        found = len(json.loads(s["spec_json"] or "{}").get("findings", []))
        out.append(fm.thing("story", s["id"], s["title"] or s["dataset"], updated=s["updated_at"], created=s["created_at"],
                            revision=_digest(s["spec_json"], s["title"]), summary=f"{found} {'hallazgo' if found == 1 else 'hallazgos'} en {s['dataset']}"))
    return out


def _dashboards(svc) -> list[dict[str, Any]]:
    out = []
    for d in svc.meta.list_dashboards():
        spec = json.loads(d["spec_json"] or "{}")
        n = len(spec.get("items") or [])
        out.append(fm.thing("saved-dashboard", d["id"], d["name"], updated=d["updated_at"], created=d["created_at"], revision=_digest(d["spec_json"]),
                            summary=f"{n} {'pieza' if n == 1 else 'piezas'}"))
    return out


def _workbooks(svc) -> list[dict[str, Any]]:
    from .sheets.store import WorkbookStore
    out = []
    for w in WorkbookStore(svc.config.data_dir).list():
        out.append(fm.thing("workbook", w["id"], w.get("name") or w["id"], updated=w.get("created_at"), summary=str(w.get("original") or w.get("file") or "")))
    return out


_KINDS = {"dataset": _datasets, "chart": _charts, "story": _stories, "saved-dashboard": _dashboards, "workbook": _workbooks}


def _chart_png(svc, chart_id: int) -> Optional[str]:
    row = svc.meta.get_chart(chart_id)
    dataset = svc.meta.get_dataset_by_id(row["dataset_id"]) if row is not None and row["dataset_id"] else None
    if dataset is None:
        return None
    lang = applang.current()
    path = Path(svc.config.charts_dir) / f"thing_{chart_id}_{_digest(row['spec_json'], svc._version_row(dataset)['id'], lang)}.png"
    if not path.is_file():
        path.write_bytes(base64.b64decode(svc.chart_get(chart_id, image=True, lang=lang)["image_base64"]))
    return str(path)


def _table_block(svc, dataset_row) -> dict[str, Any]:
    v = svc._version_row(dataset_row)
    got = svc.engine.query(f"SELECT * FROM {q(v['table_name'])}", limit=50, cell_cap=120)
    names = [c["name"] for c in got["columns"]]
    return fm.table(names, [[r[n] for n in names] for r in got["rows"]], total=v["row_count"])


def _story_text(svc, story_id: int) -> str:
    story = svc.story_get(story_id, applang.current())
    parts = [f"# {story['title']}"] + [str(story[k]) for k in ("headline", "summary") if story.get(k)]
    for finding in story.get("findings") or []:
        parts.append("\n\n".join(x for x in (f"## {finding.get('title')}" if finding.get("title") else "", str(finding.get("sentence") or "")) if x))
    return "\n\n".join(parts)


def install(app) -> None:
    svc = lambda: app.state.services  # noqa: E731

    def things(query):
        out: list[dict[str, Any]] = []
        for kind, read in _KINDS.items():
            if query.wants(kind):
                out += read(svc())
        return [t for t in out if str(t["id"]) == str(query.id)] if query.id else out

    def preview(ref):
        s = svc()
        if ref.kind == "dataset":
            row = _dataset(s, ref.id)
            if row is None:
                return None
            steps = recipes.steps_of(s, row)
            lines = "\n".join(f"{i}. {recipes.sentence(x['op'], x['params'], applang.current())}" for i, x in enumerate(steps, 1))
            return [_table_block(s, row), *([fm.text(lines, format="markdown")] if lines else [])]
        if ref.kind == "chart":
            png = _chart_png(s, int(ref.id)) if str(ref.id).isdecimal() else None
            row = s.meta.get_chart(int(ref.id)) if png else None
            return png and [fm.image(png, alt=row["name"]), _chart_table(s, int(ref.id))]
        if ref.kind == "story":
            return [fm.text(_story_text(s, int(ref.id)), format="markdown")] if s.meta.get_story(int(ref.id)) else None
        if ref.kind == "saved-dashboard":
            if s.meta.get_dashboard(int(ref.id)) is None:
                return None
            got = s.dashboard_get(int(ref.id))
            pictures = [fm.image(p, alt=i["chart"]["name"]) for i in got["items"] if i.get("type") == "chart" and i.get("chart") and (p := _chart_png(s, i["chart_id"]))]
            figures = [{"label": {"es": i.get("label") or i.get("expr"), "en": i.get("label") or i.get("expr")}, "value": str(i.get("value"))}
                       for i in got["items"] if i.get("type") == "kpi"]
            return [*([fm.gallery(pictures[:24], total=len(pictures))] if pictures else []), *([fm.facts(figures[:12])] if figures else [])] or [fm.text("")]
        return _workbook_preview(s, ref.id)

    def material(ref, type_):
        s = svc()
        if ref.kind == "dataset":
            row = _dataset(s, ref.id)
            if row is None:
                return None
            v = s._version_row(row)
            path = Path(s.config.exports_dir) / f"{row['name']}_v{v['id']}.{_FORMATS[type_]}"
            if not path.is_file():
                s.export(row["name"], _FORMATS[type_], str(path), source="family")
            return fm.file(str(path), type_, name=f"{row['name']}.{_FORMATS[type_]}")
        if ref.kind == "chart":
            row = s.meta.get_chart(int(ref.id))
            if row is None:
                return None
            if type_ == "image/png":
                return fm.file(_chart_png(s, int(ref.id)), type_, name=f"{row['name']}.png")
            from .handoff import build
            return fm.content(build(s, chart_id=int(ref.id), limit=2000)["csv"], type_)
        if ref.kind == "story":
            if s.meta.get_story(int(ref.id)) is None:
                return None
            return fm.content(_story_text(s, int(ref.id)), type_) if type_ == "text/markdown" else fm.file(s.story_export(int(ref.id), "html", source="family")["path"], type_)
        if ref.kind == "workbook":
            path = _workbook_file(s, ref.id)
            return path and fm.file(path, type_)
        return None

    fm.install_fastapi(app, "nightingale", things=things, preview=preview, material=material)


def _dataset(svc, ident: str):
    return svc.meta.get_dataset_by_id(int(ident)) if str(ident).isdecimal() else svc.meta.get_dataset(str(ident))


def _chart_table(svc, chart_id: int) -> dict[str, Any]:
    from .handoff import build
    got = build(svc, chart_id=chart_id, limit=50)
    return fm.table(got["columns"], got["rows"], total=got["row_count"])


def _workbook_file(svc, ident: str) -> Optional[str]:
    from .sheets.store import WorkbookStore
    store = WorkbookStore(svc.config.data_dir)
    try:
        found = sorted(p for p in store._dir(ident).iterdir() if p.suffix.lower() in (".xlsx", ".xlsm"))
    except (LookupError, ValueError, OSError):
        return None
    return str(found[0]) if found else None


def _workbook_preview(svc, ident: str) -> Optional[list[dict[str, Any]]]:
    path = _workbook_file(svc, ident)
    if path is None:
        return None
    from openpyxl import load_workbook
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = book.worksheets[0]
        rows = [["" if v is None else v for v in r] for r in sheet.iter_rows(max_row=41, max_col=16, values_only=True)]
        total = sheet.max_row or len(rows)
    finally:
        book.close()
    head, *rest = rows or [[""]]
    return [fm.table([str(c) for c in head], [[fm._cell(v) for v in r] for r in rest], total=max(0, total - 1))]
