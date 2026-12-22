import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { useApp } from "../App.jsx";
import { formatCellValue, formatNumber } from "../format.js";
import { familyTarget } from "../components/FamilyArrival.jsx";
import { Modal } from "../components/ui.jsx";
import VersionComparison from "../components/VersionComparison.jsx";
import DatasetExport from "../components/DatasetExport.jsx";
import WorkbookExport from "../components/WorkbookExport.jsx";
import { OntologyPanel, TermBadge, termsByColumn, useOntology } from "../components/OntologyHints.jsx";
import DatasetDerivatives from "../components/Derivatives.jsx";
import FamilyRelated, { showsRelated } from "../components/FamilyRelated.jsx";
import { useCopilotActive, useCopilotRefresh } from "../copilot-hooks.js";
import Sheet, { typeName } from "../sheet/Sheet.jsx";
import { isNumeric, useTable, useTrace } from "../sheet/rows.js";
import FormulaBar from "../sheet/FormulaBar.jsx";
import Menu from "../sheet/Menu.jsx";
import ColumnPanel from "../sheet/ColumnPanel.jsx";
import Recipe, { SqlDialog, StepEditor, draftOf, readDraft } from "../sheet/Recipe.jsx";
import { splitPath, useProposal } from "../sheet/proposals.js";
import { STEP_GROUPS, stepDetail, stepName } from "../sheet/words.js";
import { w } from "../words.js";

const ICON = {
  undo: "M6 4 3 7l3 3M3 7h6.5a3.5 3.5 0 0 1 0 7H7", redo: "m10 4 3 3-3 3m3-3H6.5a3.5 3.5 0 0 0 0 7H9", more: "M3.5 8h.01M8 8h.01M12.5 8h.01", side: "M2.5 3.5h11v9h-11zM10 3.5v9",
};
export function Ic({ d, size = 16, w = 1.5 }) {
  return <svg className="h-ic" viewBox="0 0 16 16" width={size} height={size} fill="none" stroke="currentColor" strokeWidth={w} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={d} /></svg>;
}

export default function TablePage({ param }) {
  const { t, lang, datasets, refreshDatasets, notify } = useApp();
  const es = lang === "es";
  const name = param || datasets[0]?.name || null;
  const dataset = datasets.find((d) => d.name === name) || null;
  if (!datasets.length) return <main className="h-centro"><div className="h-vacio"><b>{t("datasets_empty")}</b><a className="h-btn h-btn-1" href="#/sources">{es ? "Traer datos" : "Bring data"}</a></div></main>;
  if (!dataset) return <main className="h-centro"><div className="h-vacio"><b>{es ? `No hay ninguna tabla «${name}»` : `There is no table “${name}”`}</b><a className="h-btn" href="#/datasets">{es ? "Ver las que hay" : "See the ones there are"}</a></div></main>;
  return <Table key={dataset.id} dataset={dataset} datasets={datasets} refreshDatasets={refreshDatasets} notify={notify} t={t} lang={lang} />;
}

function Table({ dataset, datasets, refreshDatasets, notify, t, lang }) {
  const es = lang === "es";
  const name = dataset.name, version = dataset.current_version, uri = `hoard://nightingale/dataset/${dataset.id}`;
  const [stamp, setStamp] = useState(0);
  const [tab, setTab] = useState("data");
  const [side, setSide] = useState("column");
  const [show, setShow] = useState(() => localStorage.getItem("ng-side") !== "off");
  const [mobileSide, setMobileSide] = useState(false);
  const [view, setView] = useState({ sort: "", desc: false, search: "", where: "" });
  const [typed, setTyped] = useState("");
  const [selected, setSelected] = useState({ r: 0, c: 0 });
  const [column, setColumn] = useState(null);
  const [draft, setDraft] = useState(null);
  const [formula, setFormula] = useState(null);
  const [recipe, setRecipe] = useState(null);
  const [lineage, setLineage] = useState(null);
  const [profile, setProfile] = useState(null);
  const [link, setLink] = useState(null);
  const [menu, setMenu] = useState(null);
  const [dialog, setDialog] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [quality, setQuality] = useState(null);
  const [stats, setStats] = useState(null);
  const [record, setRecord] = useState(null);
  const sheet = useRef(null);
  const formulaInput = useRef(null);

  // ---- what is on screen
  const table = useTable(name, version, stamp, view);
  const columnsNow = table.info?.columns || dataset.columns || [];
  const steps = recipe?.steps || [];
  const plain = useMemo(() => steps.filter((s) => s.version > 0).map((s) => ({ id: s.step_id, op: s.op, params: s.params })), [steps]);

  const refresh = useCallback(async () => {
    await refreshDatasets();
    setStamp((n) => n + 1);
  }, [refreshDatasets]);
  const review = useProposal(uri, refresh);
  const change = review.change;
  const parts = change ? splitPath(change.path) : [];

  useEffect(() => {
    let mine = true;
    Promise.all([api.recipe(name, "show"), api.lineage(name)]).then(([r, l]) => { if (mine) { setRecipe(r); setLineage(l); } }, (e) => mine && setError(e.message));
    api.profile(name).then((p) => mine && setProfile(p), () => {});
    api.tableLink(name).then((l) => mine && setLink(l), () => {});
    return () => { mine = false; };
  }, [name, version, stamp, dataset.version_count]);

  // The step or the formula being written, as the recipe it would leave. It waits for a pause in the typing.
  const wanted = useMemo(() => {
    if (formula) {
      if (!formula.expr.trim() || !formula.name.trim()) return null;
      const params = { name: formula.name.trim(), expr: formula.expr.trim() };
      const at = formula.id ? plain.findIndex((s) => s.id === formula.id) : -1;
      return at >= 0 ? plain.map((s, i) => (i === at ? { ...s, params } : s)) : [...plain, { id: "draft", op: "derive", params }];
    }
    if (!draft) return null;
    const read = readDraft(draft);
    if (!read.params) return null;
    const at = draft.id ? plain.findIndex((s) => s.id === draft.id) : -1;
    return at >= 0 ? plain.map((s, i) => (i === at ? { ...s, params: read.params } : s)) : [...plain, { id: "draft", op: draft.op, params: read.params }];
  }, [formula, draft, plain]);
  const [traced, setTraced] = useState(null);
  useEffect(() => { const timer = setTimeout(() => setTraced(wanted), wanted ? 300 : 0); return () => clearTimeout(timer); }, [wanted]);
  const reviewSteps = !wanted && change && parts[0] === "steps" ? { proposal: review.proposal.id, changes: [change.id] } : null;
  const trace = useTrace(name, traced ? { steps: traced } : wanted ? null : reviewSteps, `${version}:${stamp}`);
  const tracing = trace.on && !!trace.info && (!!wanted || !!reviewSteps);
  const source = tracing ? trace : table;
  const shownError = trace.on ? trace.error : null;

  const formulas = useMemo(() => {
    const out = {};
    plain.forEach((s) => {
      const p = s.params;
      if (s.op === "derive") out[p.name] = { id: s.id, expr: p.expr };
      else if (s.op === "rename") Object.entries(p.mapping || {}).forEach(([a, b]) => { if (out[a]) { out[b] = out[a]; delete out[a]; } });
      else if (["cast", "text", "replace", "fill_null"].includes(s.op)) delete out[p.new_column || p.column];
      else if (["group", "pivot", "unpivot", "sql"].includes(s.op)) Object.keys(out).forEach((k) => delete out[k]);
    });
    return out;
  }, [plain]);
  const columns = (tracing ? trace.info.all : columnsNow).map((c) => ({ ...c, formula: !!formulas[c.name] || (c.state === "new" && !!formula) }));
  const total = source.info?.total ?? dataset.row_count;
  const ontology = useOntology(name, version);
  const terms = useMemo(() => termsByColumn(ontology), [ontology]);
  const nowColumn = columns.find((c) => c.name === column) || columns[selected?.c ?? 0];

  // ---- the proposal, on its cells
  const { marks, gone } = useMemo(() => {
    const marksOut = new Map(), goneOut = new Set();
    for (const c of review.pending) {
      const p = splitPath(c.path);
      if (p[0] !== "rows") continue;
      if (p.length === 3) marksOut.set(`${p[1]} ${p[2]}`, c);
      else if (c.op === "delete") goneOut.add(p[1]);
    }
    return { marks: marksOut, gone: goneOut };
  }, [review.pending]);
  useEffect(() => {
    if (!change || wanted) return;
    setTab("data");
    if (parts[0] === "steps") { setSide("recipe"); return; }
    const go = async () => {
      let index = Number(parts[1]) - 1;
      if (columnsNow.some((c) => c.name === "id")) {
        const got = await api.rows(name, { where: `CAST("id" AS VARCHAR) = '${parts[1].replaceAll("'", "''")}'`, limit: 1 }).catch(() => null);
        index = got?.rows?.[0] ? got.rows[0][0] - 1 : -1;
      }
      if (index < 0) return;
      if (view.sort || view.search || view.where) { setTyped(""); setView({ sort: "", desc: false, search: "", where: "" }); }
      const c = Math.max(0, columnsNow.findIndex((x) => x.name === parts[2]));
      setSelected({ r: index, c });
      sheet.current?.reveal(index, c);
    };
    go();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [change?.id]);
  const firstChanged = tracing && trace.info.mapped ? trace.info.first_changed : null;
  useEffect(() => { if (firstChanged) sheet.current?.reveal(Math.max(0, firstChanged - 1)); }, [firstChanged]);
  useEffect(() => {
    if (!tracing) return;
    const at = trace.info.all.findIndex((c) => c.state);
    if (at >= 0) sheet.current?.reveal(Math.max(0, (firstChanged || 1) - 1), at);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tracing, trace.info?.all?.map((c) => c.name + (c.state || "")).join()]);

  // ---- doing things
  const failed = useCallback((e) => {
    setError(e.status === 409 ? (es ? "La tabla ha cambiado desde entonces y no se ha tocado, para no perder lo nuevo." : "The table has changed since then and was left alone, so nothing new is lost.") : e.message);
    if (e.status === 409) refresh();
  }, [refresh, es]);
  const act = useCallback(async (work, said, again) => {
    setBusy(true); setError(null);
    try {
      const out = await work();
      await refresh();
      if (said) {
        const back = out?.previous;
        notify(typeof said === "function" ? said(out) : said, back ? { label: es ? "Deshacer" : "Undo", run: async () => { try { await api.setSteps(name, back, out.recipe); await refresh(); } catch (e) { failed(e); } } } : again);
      }
      return out;
    } catch (e) { failed(e); setStamp((n) => n + 1); return null; } finally { setBusy(false); }
  }, [refresh, notify, name, es, failed]);

  const rowName = (r) => source.row(r)?.key;
  const write = (list, said) => {
    const cells = list.map(({ r, c, text }) => ({ row: rowName(r), column: columns[c].name, value: text === "" ? null : text })).filter((c) => c.row !== undefined && c.column !== "id");
    if (!cells.length) return;
    list.forEach(({ r, c, text }) => table.patch(r, (row) => ({ ...row, cells: row.cells.map((v, i) => (i === c ? (isNumeric(columns[c].type) && text !== "" && !Number.isNaN(Number(text.replace(",", "."))) ? Number(text.replace(",", ".")) : text === "" ? null : text) : v)) })));
    act(() => api.editCells(name, { cells }), said || (cells.length > 1 ? `${formatNumber(cells.length, lang)} ${es ? "celdas cambiadas" : "cells changed"}` : null));
  };
  const clear = ({ r1, r2, c1, c2 }) => {
    const list = [];
    for (let r = r1; r <= r2 && list.length < 5000; r += 1) for (let c = c1; c <= c2; c += 1) if (source.row(r)) list.push({ r, c, text: "" });
    write(list, es ? "Celdas vaciadas" : "Cells cleared");
  };
  const deleteRows = (r1, r2) => {
    const rows = [];
    for (let r = r1; r <= r2; r += 1) if (rowName(r) !== undefined) rows.push(rowName(r));
    if (rows.length === 0 || rows.length > 5000) return;
    act(() => api.editCells(name, { delete: rows }), rows.length === 1 ? (es ? "Fila eliminada" : "Row deleted") : `${rows.length} ${es ? "filas eliminadas" : "rows deleted"}`);
  };
  const addRow = () => {
    const id = columnsNow.find((c) => c.name === "id");
    const last = source.row(selected?.r2 ?? selected?.r ?? 0);
    const values = id ? { id: isNumeric(id.type) ? Math.max(0, ...Array.from({ length: Math.min(total, 200) }, (_, i) => Number(source.row(i)?.cells[columnsNow.indexOf(id)]) || 0)) + 1 + Math.floor(Date.now() / 1000) % 100000 : `n${Date.now().toString(36)}` } : {};
    act(() => api.editCells(name, { insert: [{ values, ...(last ? { after: last.key } : {}) }] }), es ? "Fila añadida" : "Row added").then(() => { if (last && !view.sort) { setSelected({ r: (selected?.r2 ?? selected?.r ?? 0) + 1, c: id ? 1 : 0 }); sheet.current?.focus(); } });
  };

  const openStep = (op, values = {}) => {
    if (op === "derive") { startFormula({ name: "", expr: "", ...values }); return; }
    setFormula(null); setDraft({ op, values }); setTab("data"); setSide("recipe"); setShow(true); setMobileSide(true);
  };
  const startFormula = (next) => {
    setDraft(null); setTab("data");
    const own = formulas[next.name];
    const free = () => { let n = 1; const base = es ? "calculo" : "result"; while (columnsNow.some((c) => c.name === (n === 1 ? base : `${base}_${n}`))) n += 1; return n === 1 ? base : `${base}_${n}`; };
    setFormula({ was: null, ...next, name: next.name || free(), ...(own && next.expr === own.expr ? { id: own.id, was: own.expr } : own ? { id: own.id, was: own.expr } : {}) });
    requestAnimationFrame(() => { const node = formulaInput.current; node?.focus(); node?.setSelectionRange(node.value.length, node.value.length); });
  };
  const editStep = (step) => {
    if (step.op === "derive") { setDraft(null); setFormula({ id: step.step_id, name: step.params.name, expr: step.params.expr, was: step.params.expr }); requestAnimationFrame(() => formulaInput.current?.focus()); return; }
    setFormula(null); setDraft(draftOf(step)); setSide("recipe");
  };
  const applyDraft = async () => {
    if (!wanted || shownError) return;
    const said = draft?.id || formula?.id ? (es ? "Paso cambiado" : "Step changed") : formula ? (es ? "Columna calculada" : "Column calculated") : es ? "Paso aplicado" : "Step applied";
    const next = wanted.map((s) => (s.id === "draft" ? { op: s.op, params: s.params } : s));
    const done = await act(() => api.setSteps(name, next, recipe?.recipe), said);
    if (done) { if (formula) setColumn(formula.name); setDraft(null); setFormula(null); sheet.current?.focus(); }
  };
  const cancelDraft = () => { setDraft(null); setFormula(null); sheet.current?.focus(); };
  const stepAct = (what, i) => {
    const next = [...plain], at = i - 1;
    if (what === "remove") next.splice(at, 1);
    else { const [s] = next.splice(at, 1); next.splice(what === "up" ? at - 1 : at + 1, 0, s); }
    act(() => api.setSteps(name, next, recipe?.recipe), what === "remove" ? (es ? "Paso quitado" : "Step removed") : es ? "Paso movido" : "Step moved");
  };
  const openVersion = (v) => { const delta = v - version; if (delta) act(() => (delta < 0 ? api.undo(name, -delta) : api.redo(name, delta))); };
  const refreshSource = () => act(async () => { const r = await api.refresh(name); setQuality(r.quality || null); return {}; }, es ? "Datos al día" : "Data up to date");

  const sort = (c, desc) => setView((v) => (v.sort === c && desc === undefined ? (v.desc ? { ...v, sort: "", desc: false } : { ...v, desc: true }) : { ...v, sort: c, desc: !!desc }));
  useEffect(() => { const timer = setTimeout(() => setView((v) => (v.search === typed ? v : { ...v, search: typed })), 250); return () => clearTimeout(timer); }, [typed]);
  const only = (c, value) => setView((v) => ({ ...v, where: value === null ? `"${c}" IS NULL` : `CAST("${c}" AS VARCHAR) = '${String(value).replaceAll("'", "''")}'` }));

  useCopilotActive("dataset", name);
  useCopilotRefresh(() => { if (!busy) refresh(); review.reload(); });
  useEffect(() => {
    const key = (e) => {
      const field = e.target.closest?.("input,textarea,select,[contenteditable]");
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !field && e.key.toLowerCase() === "z") { e.preventDefault(); if (e.shiftKey) { if (version < dataset.version_count - 1) openVersion(version + 1); } else if (version > 0) openVersion(version - 1); }
      if ((e.ctrlKey || e.metaKey) && !field && e.key.toLowerCase() === "f") { e.preventDefault(); document.getElementById("ng-search")?.focus(); }
      if (!field && !e.ctrlKey && !e.metaKey && !e.altKey && e.target.getAttribute?.("role") !== "grid" && reviewKey(e.key)) e.preventDefault();
      if (e.key === "Escape" && (draft || formula) && !field) cancelDraft();
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  });

  const reviewKey = (k) => {
    if (!change || wanted || dialog) return false;
    const what = { j: () => review.move(1), k: () => review.move(-1), a: () => decide("keep", [change.id]), x: () => decide("discard", [change.id]), z: () => decide("undo") }[k.toLowerCase()];
    if (!what) return false;
    what();
    return true;
  };
  const decide = async (verb, ids) => {
    try {
      const got = verb === "keep" ? await review.keep(ids) : verb === "discard" ? await review.discard(ids) : await review.undo();
      if (got?.failed?.length) setError(got.failed[0].error || got.failed[0].message);
      if (verb !== "undo") {
        const n = (got?.kept?.length || 0) + (got?.discarded?.length || 0);
        notify(`${verb === "keep" ? (es ? "Conservado" : "Kept") : es ? "Descartado" : "Discarded"}${n > 1 ? `, ${n}` : ""}`, { label: es ? "Deshacer" : "Undo", run: () => decide("undo") });
      }
    } catch (e) { setError(e.message); }
  };

  // ---- the family: what is selected and what can be done with it from Ctrl K
  useEffect(() => {
    const g = window.hoardGestures = window.hoardGestures || {};
    const go = (fn) => () => fn();
    g.actions = [
      { id: "ng-step", title: { es: "Añadir un paso a la receta", en: "Add a step to the recipe" }, icon: "plus", keywords: "transformar limpiar filtrar agrupar transform", run: go(() => openMenuSteps(innerWidth / 2 - 120, 90)) },
      { id: "ng-formula", title: { es: "Añadir una columna con fórmula", en: "Add a formula column" }, icon: "table", keywords: "calcular expresión formula", run: go(() => startFormula({ name: "", expr: "" })) },
      { id: "ng-row", title: { es: "Añadir una fila", en: "Add a row" }, icon: "plus", run: go(addRow) },
      { id: "ng-chart", title: { es: "Dibujar un gráfico con la tabla", en: "Draw a chart from the table" }, icon: "chart", run: go(() => { location.hash = `#/charts?dataset=${encodeURIComponent(name)}`; }) },
      { id: "ng-export", title: { es: "Exportar la tabla", en: "Export the table" }, icon: "save", run: go(() => setDialog("export")) },
      { id: "ng-undo", title: { es: "Deshacer el último paso", en: "Undo the last step" }, icon: "previous", when: () => version > 0, run: go(() => openVersion(version - 1)) },
      ...(link?.linked ? [{ id: "ng-return", title: { es: "Devolver los cambios a su sitio", en: "Send the changes back" }, icon: "go", when: () => link.changes > 0, run: go(sendBack) }] : []),
    ];
    return () => { g.actions = []; };
  });
  const sendBack = async () => {
    const got = await act(() => api.tableReturn(name, ""), null);
    if (got) notify(`${formatNumber(got.changes, lang)} ${es ? "cambios enviados como propuesta" : "changes sent as a proposal"}`, { label: es ? "Ver allí" : "See there", run: () => openThere(got.uri) });
  };
  const openThere = (where) => { if (window.hoardGestures?.openThing) window.hoardGestures.openThing({ uri: where }); else fetch("api/family/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ uri: where, start: true }) }); };

  const openRow = (r) => {
    const row = source.row(r);
    if (!row) return;
    const words = columns.map((c, i) => [c.name, formatCellValue(row.cells[i], c.type, lang).text ?? ""]);
    const say = window.hoardGestures?.preview;
    if (say) say({ type: "table", title: `${name}, ${es ? "fila" : "row"} ${row.pos}`, blocks: [{ as: "table", columns: [es ? "Columna" : "Column", es ? "Valor" : "Value"], rows: words, total: words.length }] });
    else setRecord({ pos: row.pos, words });
  };

  // ---- menus
  const openMenuSteps = (x, y) => setMenu({ x, y, label: es ? "Pasos" : "Steps", items: STEP_GROUPS.flatMap((g, i) => [i > 0 && "-", { title: g[es ? "es" : "en"] }, ...g.ops.map((op) => ({ label: stepName(op, lang), run: () => openStep(op) }))]) });
  const columnMenu = (c, x, y) => {
    const own = formulas[c.name];
    setMenu({ x, y, label: c.name, items: tracing ? [] : [
      { label: es ? "Ordenar de menor a mayor" : "Sort ascending", run: () => sort(c.name, false) }, { label: es ? "Ordenar de mayor a menor" : "Sort descending", run: () => sort(c.name, true) },
      view.sort && { label: es ? "Orden original" : "Original order", run: () => setView({ ...view, sort: "", desc: false }) }, "-",
      own && { label: es ? "Cambiar la fórmula" : "Change the formula", run: () => startFormula({ name: c.name, expr: own.expr }) },
      { label: es ? "Añadir columna con fórmula" : "Add formula column", run: () => startFormula({ name: "", expr: "" }) },
      { label: stepName("filter", lang), run: () => openStep("filter", { expr: `"${c.name}" ` }) }, { label: stepName("cast", lang), run: () => openStep("cast", { column: c.name }) },
      { label: stepName("replace", lang), run: () => openStep("replace", { column: c.name }) }, c.type === "VARCHAR" && { label: stepName("text", lang), run: () => openStep("text", { column: c.name }) },
      { label: stepName("fill_null", lang), run: () => openStep("fill_null", { column: c.name, strategy: "value" }) }, { label: es ? "Cambiar el nombre" : "Rename", run: () => openStep("rename", { mapping: `${c.name}:` }) }, "-",
      { label: es ? "Agrupar por ella" : "Group by it", run: () => openStep("group", { group_by: JSON.stringify([c.name]) }) },
      { label: es ? "Quitar la columna" : "Drop the column", danger: true, disabled: c.name === "id" && link?.linked, run: () => act(() => api.setSteps(name, [...plain, { op: "drop", params: { columns: [c.name] } }], recipe?.recipe), `${es ? "Quitada" : "Dropped"} ${c.name}`) },
    ] });
  };
  const moreMenu = (x, y) => setMenu({ x, y, label: es ? "Más" : "More", items: [
    { label: es ? "Añadir fila" : "Add row", run: addRow }, { label: es ? "Leer la fuente otra vez" : "Read the source again", disabled: !lineage?.source, run: refreshSource }, "-",
    { label: es ? "Reglas de calidad" : "Quality rules", run: () => { location.hash = `#/quality?dataset=${encodeURIComponent(name)}`; } },
    { label: es ? "Dibujar un gráfico" : "Draw a chart", run: () => { location.hash = `#/charts?dataset=${encodeURIComponent(name)}`; } },
    { label: t("lab_open_in_lab"), run: () => { location.hash = `#/lab/explore/${encodeURIComponent(name)}`; } }, "-",
    { label: es ? "Eliminar la tabla" : "Delete the table", danger: true, run: async () => { try { setDialog({ remove: await api.datasetDependents(name) }); } catch (e) { setError(e.message); } } }] });

  // ---- words for the formula bar
  const cell = selected && source.row(selected.r);
  const cellColumn = columns[selected?.c ?? -1];
  const place = cell && cellColumn ? { column: cellColumn.name, label: `${cellColumn.name} ${cell.pos ?? ""}` } : null;
  const cellValue = cell && cellColumn ? cell.cells[selected.c] : null;
  const barValue = cellValue === null || cellValue === undefined ? "" : isNumeric(cellColumn?.type) && es ? String(cellValue).replace(".", ",") : String(cellValue);
  const draftRead = draft ? readDraft(draft) : null;
  const sideOpen = show;
  const reason = change?.reason;

  return <>
    <main className="h-centro ng-table" {...familyTarget(name, name)} data-hoard-thing={uri} data-hoard-type="table" data-hoard-title={name}>
      <div className="h-herr ng-tools">
        <div className="h-seg" role="group" aria-label={es ? "Vista" : "View"}>
          <button type="button" aria-pressed={tab === "data"} onClick={() => setTab("data")}>{t("datasets_preview_tab")}</button>
          <button type="button" aria-pressed={tab === "profile"} onClick={() => setTab("profile")}>{t("datasets_profile_tab")}</button>
          <button type="button" aria-pressed={tab === "compare"} onClick={() => setTab("compare")}>{es ? "Versiones" : "Versions"}</button>
        </div>
        {tab === "data" && <input id="ng-search" className="h-campo ng-search" type="search" placeholder={es ? "Buscar en la tabla" : "Search the table"} value={typed} onChange={(e) => setTyped(e.target.value)} />}
        {view.where && <button type="button" className="h-ins h-ins-on ng-only" onClick={() => setView({ ...view, where: "" })} title={view.where}>{view.where.replace(/CAST\((".*?") AS VARCHAR\)/, "$1").replaceAll('"', "")} <span aria-hidden="true">×</span></button>}
        <span className="h-crece" />
        <button type="button" className="h-btn h-btn-0 h-btn-i" disabled={busy || version === 0} onClick={() => openVersion(version - 1)} aria-label={t("common_undo")} title={`${t("common_undo")} (Ctrl Z)`} data-testid="recipe-undo"><Ic d={ICON.undo} /></button>
        <button type="button" className="h-btn h-btn-0 h-btn-i" disabled={busy || version >= dataset.version_count - 1} onClick={() => openVersion(version + 1)} aria-label={t("common_redo")} title={`${t("common_redo")} (Ctrl Mayús Z)`} data-testid="recipe-redo"><Ic d={ICON.redo} /></button>
        <button type="button" className="h-btn ng-wide" onClick={() => startFormula({ name: "", expr: "" })}>{es ? "Fórmula" : "Formula"}</button>
        <button type="button" className="h-btn" onClick={(e) => { const b = e.currentTarget.getBoundingClientRect(); openMenuSteps(b.left, b.bottom + 4); }} data-testid="step-menu">{es ? "Añadir paso" : "Add step"}</button>
        <button type="button" className="h-btn ng-wide" onClick={() => setDialog("export")}>{es ? "Exportar" : "Export"}</button>
        <button type="button" className="h-btn h-btn-0 h-btn-i" aria-label={es ? "Más acciones" : "More actions"} data-testid="dataset-more" onClick={(e) => { const b = e.currentTarget.getBoundingClientRect(); moreMenu(b.right - 210, b.bottom + 4); }}><Ic d={ICON.more} w={2.4} /></button>
        <button type="button" className="h-btn h-btn-0 h-btn-i" aria-pressed={sideOpen} aria-label={es ? "Panel de la derecha" : "Side panel"} title={es ? "Panel de la derecha" : "Side panel"}
          onClick={() => { if (matchMedia("(max-width:760px)").matches) setMobileSide(true); else { setShow(!show); try { localStorage.setItem("ng-side", show ? "off" : "on"); } catch { /* private window */ } } }}><Ic d={ICON.side} /></button>
      </div>

      {link?.linked && <LinkStrip link={link} lang={lang} busy={busy} onReturn={sendBack} onRefresh={refreshSource} onOpen={() => openThere(link.uri)} />}
      {review.pending.length > 0 && (
        <div className="h-aviso ng-review-strip" role="status" data-testid="proposal-strip">
          <span className="h-crece"><b>{review.proposal.agent && review.proposal.agent !== "person" ? cap(review.proposal.agent) : es ? "Cambios propuestos" : "Proposed changes"}</b> {/^(data|table) \w+$/.test(review.proposal.request) ? review.proposal.summary : review.proposal.request}</span>
          <span className="ng-count">{review.at + 1} {es ? "de" : "of"} {review.pending.length}</span>
          <button type="button" className="h-btn h-btn-0 h-btn-i h-btn-s" aria-label={es ? "Cambio anterior" : "Previous change"} onClick={() => review.move(-1)}><Ic d="m4 10 4-4 4 4" /></button>
          <button type="button" className="h-btn h-btn-0 h-btn-i h-btn-s" aria-label={es ? "Cambio siguiente" : "Next change"} onClick={() => review.move(1)}><Ic d="m4 6 4 4 4-4" /></button>
          <button type="button" className="h-btn h-btn-0 h-btn-s" disabled={review.busy} onClick={() => decide("discard", "all")}>{es ? "Descartar todo" : "Discard all"}</button>
          <button type="button" className="h-btn h-btn-s" disabled={review.busy} onClick={() => decide("keep", "all")}>{es ? "Conservar todo" : "Keep all"}</button>
        </div>
      )}
      {(error || (table.error && !tracing)) && <div className="h-aviso ng-wrong" role="alert"><span className="h-crece">{error || table.error}</span><button type="button" className="h-btn h-btn-0 h-btn-s" onClick={() => { setError(null); setStamp((n) => n + 1); if (table.error) { setTyped(""); setView({ sort: "", desc: false, search: "", where: "" }); } }}>{es ? "Cerrar" : w("Close")}</button></div>}
      {quality && <div className={`h-aviso${quality.failed_rules?.length ? "" : " ng-quiet"}`} data-testid="dataset-refresh-quality"><span className="h-crece">{quality.error ? `${es ? "Datos al día; no se pudieron pasar las reglas:" : "Data refreshed; the rules could not run:"} ${quality.error}`
        : quality.failed_rules.length ? `${es ? "No cumplen" : "Failing"}: ${quality.failed_rules.map((r) => `${r.name} (${formatNumber(r.failed, lang)})`).join(", ")}` : `${es ? "Calidad" : "Quality"}: ${quality.passed_rules} ${es ? "de" : "of"} ${quality.checked_rules} ${es ? "reglas se cumplen" : "rules pass"}`}</span>
        <button type="button" className="h-btn h-btn-0 h-btn-s" onClick={() => setQuality(null)}>{es ? "Cerrar" : w("Close")}</button></div>}

      {tab === "data" && <>
        <FormulaBar lang={lang} place={place} value={barValue} formula={cellColumn && formulas[cellColumn.name]?.expr} draft={formula} columns={columnsNow} error={formula ? shownError : null} busy={busy} inputRef={formulaInput}
          readOnly={tracing || cellColumn?.name === "id"} onDraft={(d) => (formula ? setFormula({ ...formula, ...d }) : startFormula(d))} onApply={applyDraft} onCancel={cancelDraft} onCommit={(text) => write([{ r: selected.r, c: selected.c, text }])} />
        {!table.info && !tracing ? <div className="h-rueda ng-loading"><span className="h-carga">{t("common_loading")}</span></div>
          : total === 0 && !tracing ? <div className="h-vacio"><b>{typed || view.where ? (es ? "Ninguna fila encaja" : "No row matches") : es ? "La tabla no tiene filas" : "The table has no rows"}</b>
            {typed || view.where ? <button type="button" className="h-btn" onClick={() => { setTyped(""); setView({ ...view, search: "", where: "" }); }}>{es ? "Ver todas las filas" : "See every row"}</button> : <button type="button" className="h-btn" onClick={addRow}>{es ? "Añadir fila" : "Add row"}</button>}</div>
          : <Sheet ref={sheet} columns={columns} source={source} total={total} lang={lang} sort={view} onSort={(c) => sort(c)} selected={selected} onSelect={(s) => { setSelected(s); const c = columns[s.c]; if (c && s.r2 === undefined) setColumn(c.name); }}
            column={column} onColumn={(c, i) => { if (formula && formulaInput.current && document.activeElement === formulaInput.current) return; setColumn(c); setSide("column"); setSelected({ r: selected?.r ?? 0, c: i }); }} onColumnMenu={tracing ? null : columnMenu}
            onEdit={write} onPaste={(l) => write(l)} onClear={clear} onDeleteRows={deleteRows} onOpenRow={openRow} marks={tracing ? null : marks} current={change?.id} reviewKey={reviewKey} readOnly={tracing || busy} label={name} storeKey={dataset.id}
            onStats={setStats} thing={uri} />}
        {change && !wanted && (
          <div className="h-flot h-suelto ng-review" role="group" aria-label={es ? "Cambio propuesto" : "Proposed change"} data-testid="proposal-change">
            <div className="ng-review-words">
              <b>{parts[0] === "steps" ? stepTitle(change, parts, plain, lang) : change.label}</b>
              <span>{change.op === "delete" ? <s>{parts[0] === "rows" ? (es ? "Quitar la fila" : "Take the row out") : es ? "Quitar el paso" : "Remove the step"}</s>
                : change.op === "insert" ? <ins>{parts[0] === "steps" ? stepDetail(change.after.op, change.after.params || {}, lang) : `${es ? "Fila nueva" : "New row"}: ${Object.entries(change.after).filter(([k]) => k !== "id").map(([, v]) => v).filter((v) => v !== null && v !== "").slice(0, 5).join(", ")}`}</ins>
                : change.op === "call" ? <ins>{change.label}</ins>
                : <><s>{say(change.before, parts, columnsNow, lang, es)}</s> <ins>{say(change.after, parts, columnsNow, lang, es)}</ins></>}</span>
              {reason && <small>{reason}</small>}
            </div>
            <button type="button" className="h-btn h-btn-0" disabled={review.busy} onClick={() => decide("discard", [change.id])}>{es ? "Descartar" : "Discard"} <kbd className="h-tecl">X</kbd></button>
            <button type="button" className="h-btn h-btn-1" disabled={review.busy} onClick={() => decide("keep", [change.id])}>{es ? "Conservar" : "Keep"} <kbd className="h-tecl">A</kbd></button>
          </div>
        )}
      </>}
      {tab === "profile" && <ProfileTable profile={profile} rows={dataset.row_count} terms={terms} lang={lang} t={t} onPick={(c) => { setColumn(c); setSide("column"); setShow(true); }} column={column} />}
      {tab === "compare" && <div className="h-rueda ng-page"><VersionComparison dataset={name} currentVersion={version} versionCount={dataset.version_count} t={t} lang={lang} /></div>}
    </main>

    {(sideOpen || mobileSide) && (
      <aside className="h-inspector h-panel" data-open={mobileSide || undefined} data-shown={sideOpen || undefined}>
        <div className="h-tabs" role="tablist">
          {[["column", es ? "Columna" : w("Column")], ["recipe", `${es ? "Receta" : "Recipe"}${plain.length ? ` ${plain.length}` : ""}`], ["related", es ? "Relacionado" : "Related"]].map(([id, label]) => (
            <button key={id} type="button" role="tab" aria-selected={side === id} onClick={() => setSide(id)}>{label}</button>
          ))}
          <button type="button" className="ng-side-close" onClick={() => setMobileSide(false)}>{es ? "Volver" : "Back"}</button>
        </div>
        <div className="h-rueda">
          {side === "column" && <ColumnPanel dataset={name} version={version} column={columnsNow.find((c) => c.name === nowColumn?.name)} entry={profile?.profile?.[nowColumn?.name]} lang={lang}
            badge={terms[nowColumn?.name] && <TermBadge hint={terms[nowColumn.name]} lang={lang} t={t} />} formula={formulas[nowColumn?.name]?.expr}
            onStep={openStep} onFormula={() => startFormula({ name: nowColumn.name, expr: formulas[nowColumn.name].expr })} onFilter={only} />}
          {side === "recipe" && (draft ? <StepEditor draft={draft} onChange={setDraft} columns={columnsNow} datasets={datasets} dataset={name} lang={lang} t={t} result={tracing ? trace.info : null} error={draftRead?.error || shownError} busy={busy} onApply={applyDraft} onCancel={cancelDraft} />
            : <Recipe dataset={name} steps={steps} version={version} versionCount={dataset.version_count} lineage={lineage} lang={lang} t={t} busy={busy} draft={formula} pending={review.pending} currentChange={change?.id}
              onPick={(id) => { const at = review.pending.findIndex((c) => c.id === id); review.move(at - review.at); }} onEdit={editStep} onAct={stepAct} onOpenVersion={openVersion} onExportSql={() => setDialog("sql")} onReplay={refreshSource} />)}
          {side === "related" && <div className="ng-related">
            <DatasetDerivatives key={`derivatives:${name}:${version}`} dataset={name} lang={lang} />
            <OntologyPanel ontology={ontology} lang={lang} t={t} />
            {showsRelated(ontology) && <FamilyRelated key={`${name}:${version}`} dataset={name} id={dataset.id} lang={lang} />}
          </div>}
        </div>
      </aside>
    )}

    <footer className="h-estado h-barra h-abajo">
      <span>{formatNumber(total, lang)} {total === 1 ? (es ? "fila" : "row") : t("common_rows")}{total !== dataset.row_count && !tracing ? ` ${es ? "de" : "of"} ${formatNumber(dataset.row_count, lang)}` : ""}, {columns.length} {t("common_columns")}</span>
      {tracing && <span className="ng-tracing">{es ? "Así quedaría" : "How it would look"}</span>}
      <span className="h-crece" />
      {stats && <span>{formatNumber(stats.count, lang)} {es ? "con valor" : "with a value"}</span>}
      {stats?.sum !== null && stats?.sum !== undefined && <><span>{es ? "Suma" : "Sum"} {formatNumber(stats.sum, lang)}</span><span>{es ? "Media" : w("Mean")} {formatNumber(stats.mean, lang)}</span></>}
    </footer>

    {menu && <Menu {...menu} onClose={() => setMenu(null)} />}
    {dialog === "export" && <Modal title={es ? "Exportar la tabla" : "Export the table"} wide onClose={() => setDialog(null)}>
      <DatasetExport dataset={name} version={version} rowCount={dataset.row_count} lang={lang} open />
      <WorkbookExport dataset={name} version={version} lang={lang} />
    </Modal>}
    {dialog === "sql" && <Modal title={es ? "La receta en SQL" : "The recipe in SQL"} wide onClose={() => setDialog(null)}><SqlDialog dataset={name} version={version} lang={lang} onClose={() => setDialog(null)} /></Modal>}
    {dialog?.remove && <RemoveDialog deps={dialog.remove} name={name} t={t} lang={lang} onClose={() => setDialog(null)} onDone={async () => { setDialog(null); location.hash = "#/datasets"; await refreshDatasets(); notify(t("datasets_deleted")); }} onError={setError} />}
    {record && <Modal title={`${es ? "Fila" : "Row"} ${record.pos}`} onClose={() => setRecord(null)}><dl className="ng-record">{record.words.map(([k, v]) => <React.Fragment key={k}><dt>{k}</dt><dd>{v}</dd></React.Fragment>)}</dl></Modal>}
  </>;
}

function stepTitle(change, parts, steps, lang) {
  if (change.op === "insert") return stepName(change.after.op, lang);
  const step = steps.find((s) => s.id === parts[1]);
  const p = step?.params || {};
  return step ? `${stepName(step.op, lang)}${p.new_column || p.name || p.column ? `, ${p.new_column || p.name || p.column}` : ""}` : change.label;
}
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
function say(value, parts, columns, lang, es) {
  if (value === null || value === undefined || value === "") return es ? "vacío" : "empty";
  if (parts[0] === "rows") return formatCellValue(value, columns.find((c) => c.name === parts[2])?.type, lang).text ?? String(value);
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

function LinkStrip({ link, lang, busy, onReturn, onRefresh, onOpen }) {
  const es = lang === "es";
  const sent = link.sent?.counts;
  const said = sent && link.sent.status !== "withdrawn" ? [sent.kept && `${sent.kept} ${es ? "conservados" : "kept"}`, sent.discarded && `${sent.discarded} ${es ? "descartados" : "discarded"}`, sent.pending && `${sent.pending} ${es ? "por decidir" : "to decide"}`].filter(Boolean).join(", ") : "";
  return (
    <div className="h-aviso ng-link" data-testid="link-strip">
      <span className="h-crece">{es ? "Vive en" : "Lives in"} <button type="button" className="ng-link-name" onClick={onOpen}>{cap(link.app)}, {link.title}</button>
        {link.cannot ? <em>{es ? "La tabla ya no tiene una fila por id: no puede volver a su sitio" : "The table no longer has one row per id: it cannot go back"}</em>
          : link.changes > 0 ? <em>{link.summary}</em> : null}
        {said && <em>{es ? "Enviado" : "Sent"}: {said}</em>}
        {link.new_columns.length > 0 && link.changes > 0 && <em>{es ? "Se queda aquí" : "Stays here"}: {link.new_columns.join(", ")}</em>}</span>
      <button type="button" className="h-btn h-btn-0 h-btn-s" disabled={busy} onClick={onRefresh}>{es ? "Traer lo nuevo" : "Bring what is new"}</button>
      <button type="button" className="h-btn h-btn-s" disabled={busy || !link.changes || !!link.cannot} onClick={onReturn} data-testid="table-return">{es ? "Devolver cambios" : "Send changes back"}</button>
    </div>
  );
}

function ProfileTable({ profile, rows, terms, lang, t, onPick, column }) {
  const es = lang === "es";
  if (!profile) return <div className="h-rueda ng-loading"><span className="h-carga">{t("common_loading")}</span></div>;
  const n = (v) => (typeof v === "number" ? formatNumber(v, lang) : v ?? "");
  return (
    <div className="h-rueda">
      <table className="h-tabla">
        <thead><tr><th>{es ? "Columna" : w("Column")}</th><th>{es ? "Tipo" : "Type"}</th><th className="h-num">{es ? "Huecos" : "Empty"}</th><th className="h-num">{es ? "Distintos" : "Distinct"}</th><th className="h-num">{es ? "Mínimo" : w("Min")}</th><th className="h-num">{es ? "Máximo" : w("Max")}</th><th className="h-num">{es ? "Media" : w("Mean")}</th><th>{es ? "Reparto" : "Shape"}</th></tr></thead>
        <tbody>{profile.columns.map((c) => {
          const e = profile.profile?.[c.name] || {}, top = Math.max(...(e.histogram || [0]), 1);
          return (
            <tr key={c.name} tabIndex={0} aria-selected={c.name === column || undefined} onClick={() => onPick(c.name)} onKeyDown={(ev) => { if (ev.key === "Enter") onPick(c.name); }}>
              <td><b>{c.name}</b>{terms[c.name] && <TermBadge hint={terms[c.name]} lang={lang} t={t} />}</td><td>{typeName(c.type, lang)}</td><td className="h-num">{e.nulls_pct !== undefined ? `${n(e.nulls_pct)} %` : ""}</td><td className="h-num">{n(Math.min(e.distinct_approx ?? 0, rows))}</td>
              <td className="h-num">{typeof e.min === "string" && c.type !== "VARCHAR" ? formatCellValue(e.min, c.type, lang).text : n(e.min)}</td><td className="h-num">{typeof e.max === "string" && c.type !== "VARCHAR" ? formatCellValue(e.max, c.type, lang).text : n(e.max)}</td><td className="h-num">{n(e.mean)}</td>
              <td>{e.histogram ? <span className="ng-spark" data-look="data" aria-hidden="true">{e.histogram.map((v, i) => <i key={i} style={{ height: `${Math.max(6, (v / top) * 100)}%` }} />)}</span> : <span className="ng-tops">{(e.top_values || []).slice(0, 3).map((v) => String(v.value)).join(", ")}</span>}</td>
            </tr>
          );
        })}</tbody>
      </table>
    </div>
  );
}

function RemoveDialog({ deps, name, t, lang, onClose, onDone, onError }) {
  const [busy, setBusy] = useState(false);
  const es = lang === "es";
  const lists = [[deps.charts, t("datasets_delete_dependents_charts")], [deps.dashboards, t("datasets_delete_dependents_dashboards")], [deps.models, t("datasets_delete_dependents_models")]].filter(([l]) => l.length);
  return (
    <Modal title={es ? `¿Eliminar «${name}»?` : `Delete “${name}”?`} onClose={onClose}>
      <p className="ng-p">{t("datasets_delete_confirm_body")}</p>
      {lists.length > 0 && <><p className="ng-p h-error">{t("datasets_delete_dependents_warning")}</p><ul className="ng-ul">{lists.map(([l, label]) => <li key={label}>{l.length} {label}: {l.map((x) => x.name).join(", ")}</li>)}</ul></>}
      <div className="h-pie"><button type="button" className="h-btn h-btn-0" onClick={onClose}>{t("common_cancel")}</button>
        <button type="button" className="h-btn h-btn-x h-lleno" disabled={busy} data-testid="dataset-delete-confirm" onClick={async () => { setBusy(true); try { await api.datasetDelete(name, true); await onDone(); } catch (e) { onError(e.message); onClose(); } }}>{t("datasets_delete_confirm_button")}</button></div>
    </Modal>
  );
}
