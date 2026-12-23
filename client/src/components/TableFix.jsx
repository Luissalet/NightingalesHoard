// Correct a table by hand: write in a cell, add a row, take rows out. Every change is a step of the recipe.
import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { formatCellValue, formatNumber } from "../format.js";
import { Modal } from "./ui.jsx";

const PAGE = 100;
const WIDTH = 160;
const NUMERIC = /^(TINYINT|SMALLINT|INTEGER|BIGINT|HUGEINT|UTINYINT|USMALLINT|UINTEGER|UBIGINT|FLOAT|DOUBLE|DECIMAL)/;

export default function TableFix({ dataset, version, stamp, onChanged, t, lang }) {
  const es = lang === "es";
  const [view, setView] = useState({ sort: "", desc: false, search: "", offset: 0 });
  const [data, setData] = useState(null);
  const [cell, setCell] = useState(null);     // the cell being written
  const [picked, setPicked] = useState([]);   // rows chosen to take out
  const [adding, setAdding] = useState(null); // the values of a new row
  const [previous, setPrevious] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    let current = true;
    const timer = setTimeout(() => api.rows(dataset, { ...view, desc: view.desc ? "true" : "", limit: PAGE }).then(
      (value) => { if (current) { setData(value); setPicked([]); } },
      (problem) => { if (current) setError(problem.message); },
    ), view.search ? 250 : 0);
    return () => { current = false; clearTimeout(timer); };
  }, [dataset, version, stamp, view]);

  const columns = data?.columns || [];
  const idAt = columns.findIndex((c) => c.name === data?.key);
  const keyOf = (row) => (idAt >= 0 ? row[idAt + 1] : row[0]);

  async function change(work) {
    setBusy(true);
    setError(null);
    try {
      const out = await work();
      setPrevious(out.previous ? { steps: out.previous, recipe: out.recipe } : null);
      await onChanged();
      return true;
    } catch (problem) {
      setError(problem.message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!cell) return;
    const { row, column, text, was } = cell;
    setCell(null);
    if (text === was) return;
    await change(() => api.editCells(dataset, { cells: [{ row, column, value: text === "" ? null : text }] }));
  }
  const remove = () => change(() => api.editCells(dataset, { delete: picked }));
  const undo = () => change(async () => { await api.setSteps(dataset, previous.steps, previous.recipe); return {}; });

  async function openRow() {
    setError(null);
    const values = {};
    const id = columns.find((c) => c.name === data.key);
    if (id) {
      // a free id to start with; it can be changed before adding
      const profile = NUMERIC.test(id.type) ? await api.profile(dataset).catch(() => null) : null;
      const top = Number(profile?.profile?.[id.name]?.max);
      values[id.name] = Number.isFinite(top) ? String(top + 1) : NUMERIC.test(id.type) ? "" : `n${Date.now().toString(36)}`;
    }
    setAdding(values);
  }
  async function add(e) {
    e.preventDefault();
    const values = Object.fromEntries(Object.entries(adding).filter(([, v]) => v !== ""));
    if (await change(() => api.editCells(dataset, { insert: [{ values }] }))) setAdding(null);
  }

  const sort = (name) => setView((v) => (v.sort !== name ? { ...v, sort: name, desc: false, offset: 0 }
    : v.desc ? { ...v, sort: "", desc: false, offset: 0 } : { ...v, desc: true, offset: 0 }));

  return (
    <div className="flex min-w-0 flex-col gap-2" data-testid="table-fix">
      <div className="flex flex-wrap items-center gap-2">
        <input type="search" className="field" style={{ width: 220, maxWidth: "100%" }} aria-label={es ? "Buscar en la tabla" : "Search the table"}
          placeholder={es ? "Buscar…" : "Search…"} value={view.search} onChange={(e) => setView({ ...view, search: e.target.value, offset: 0 })} />
        <button type="button" className="btn btn-sm" disabled={busy || !data} onClick={openRow} data-testid="row-add">{es ? "Añadir fila" : "Add row"}</button>
        <button type="button" className="btn btn-sm" disabled={busy || !picked.length} onClick={remove} data-testid="row-delete">
          {es ? "Quitar filas" : "Remove rows"}{picked.length > 0 && ` (${picked.length})`}
        </button>
        {previous && <button type="button" className="btn btn-sm" disabled={busy} onClick={undo} data-testid="cells-undo">{es ? "Deshacer el cambio" : "Undo the change"}</button>}
      </div>
      {error && <div role="alert" className="help" style={{ color: "var(--danger-ink)" }}>{error}</div>}
      {!data ? <div className="help">{t("common_loading")}</div> : (
        <div className="grid-wrap" style={{ maxHeight: 420 }}>
          <div className="grid-head" style={{ width: "max-content" }}>
            <div className="grid-cell" style={{ width: 36 }} />
            {columns.map((c) => (
              <div key={c.name} className="grid-cell" style={{ width: WIDTH }} title={c.type} onClick={() => sort(c.name)}>
                <button type="button" className="grid-head-label" style={{ font: "inherit" }}>{c.name}{view.sort === c.name && (view.desc ? " ↓" : " ↑")}</button>
              </div>
            ))}
          </div>
          {data.rows.map((row) => {
            const key = keyOf(row);
            return (
              <div className="grid-row" key={row[0]} style={{ width: "max-content" }} data-row={String(key)}>
                <label className="grid-cell flex items-center" style={{ width: 36 }}>
                  <input type="checkbox" aria-label={`${es ? "Elegir la fila" : "Select row"} ${row[0]}`} checked={picked.includes(key)}
                    onChange={(e) => setPicked(e.target.checked ? [...picked, key] : picked.filter((k) => k !== key))} />
                </label>
                {columns.map((c, i) => {
                  const value = row[i + 1];
                  const { text, raw } = formatCellValue(value, c.type, lang);
                  const open = cell && cell.pos === row[0] && cell.column === c.name;
                  const start = () => {
                    if (busy || i === idAt) return;
                    const was = value === null ? "" : typeof value === "object" ? JSON.stringify(value) : String(value);
                    setCell({ pos: row[0], row: key, column: c.name, text: was, was });
                  };
                  return (
                    <div key={c.name} className="grid-cell" style={{ width: WIDTH, padding: open ? 2 : undefined }} title={raw || undefined}
                      data-column={c.name} tabIndex={open || i === idAt ? undefined : 0} onClick={open ? undefined : start}
                      onKeyDown={(e) => { if (!open && e.key === "Enter") { e.preventDefault(); start(); } }}>
                      {open ? <input autoFocus className="field" style={{ padding: "2px 6px" }} aria-label={`${c.name}, ${es ? "fila" : "row"} ${row[0]}`}
                        value={cell.text} onChange={(e) => setCell({ ...cell, text: e.target.value })} onBlur={save}
                        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); save(); } if (e.key === "Escape") setCell(null); }} />
                        : text === null ? <span className="help">null</span> : text}
                    </div>
                  );
                })}
              </div>
            );
          })}
        </div>
      )}
      {data && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="help">{formatNumber(data.total, lang)} {t("common_rows")}</span>
          {data.total > PAGE && <>
            <button type="button" className="btn btn-sm" disabled={!view.offset} onClick={() => setView({ ...view, offset: view.offset - PAGE })}>{es ? "Anterior" : "Previous"}</button>
            <button type="button" className="btn btn-sm" disabled={view.offset + PAGE >= data.total} onClick={() => setView({ ...view, offset: view.offset + PAGE })}>{es ? "Siguiente" : "Next"}</button>
          </>}
        </div>
      )}
      {adding && (
        <Modal title={es ? "Fila nueva" : "New row"} onClose={() => setAdding(null)}>
          <form onSubmit={add} className="flex flex-col gap-2" data-testid="row-form">
            {columns.map((c) => (
              <div key={c.name}>
                <label className="label" htmlFor={`new-${c.name}`}>{c.name} <span className="help">{c.type}</span></label>
                <input id={`new-${c.name}`} className="field" value={adding[c.name] ?? ""} onChange={(e) => setAdding({ ...adding, [c.name]: e.target.value })} />
              </div>
            ))}
            {error && <div role="alert" className="help" style={{ color: "var(--danger-ink)" }}>{error}</div>}
            <div className="flex justify-end gap-2">
              <button type="button" className="btn btn-sm" onClick={() => setAdding(null)}>{t("common_cancel")}</button>
              <button type="submit" className="btn btn-sm btn-primary" disabled={busy} data-testid="row-save">{es ? "Añadir" : "Add"}</button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
