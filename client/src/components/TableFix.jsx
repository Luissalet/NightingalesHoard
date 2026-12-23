// Correct a table by hand: write in a cell, add a row, take rows out. Every change is a step of the recipe.
import React, { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { blockText, parseBlock } from "../cellBlock.js";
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
  const [range, setRange] = useState(null);   // cells chosen: from (r1, c1), where it began, to (r2, c2)
  const [said, setSaid] = useState("");       // what the last paste left out
  const grid = useRef(null);
  const drag = useRef(null);

  useEffect(() => { setRange(null); setSaid(""); }, [dataset, view]);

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
  const box = range && { top: Math.min(range.r1, range.r2), bottom: Math.max(range.r1, range.r2), left: Math.min(range.c1, range.c2), right: Math.max(range.c1, range.c2) };
  const inBox = (r, c) => box && r >= box.top && r <= box.bottom && c >= box.left && c <= box.right;
  const many = box && (box.bottom > box.top || box.right > box.left);
  const stats = many && data ? (() => {
    let cells = 0, filled = 0, numbers = 0, sum = 0;
    for (let r = box.top; r <= box.bottom; r++) for (let c = box.left; c <= box.right; c++) {
      const value = data.rows[r]?.[c + 1];
      cells += 1;
      if (value === null || value === undefined || value === "") continue;
      filled += 1;
      if (NUMERIC.test(columns[c].type) && Number.isFinite(Number(value))) { numbers += 1; sum += Number(value); }
    }
    return { cells, filled, numbers, sum, mean: numbers ? sum / numbers : null };
  })() : null;
  const amount = (n) => new Intl.NumberFormat(es ? "es-ES" : "en-US", { maximumFractionDigits: 4 }).format(n);

  const cellNode = (r, c) => grid.current?.querySelector(`[data-at="${r}:${c}"]`);
  function goTo(r, c, extend, here) {
    const row = Math.max(0, Math.min(data.rows.length - 1, r)), col = Math.max(0, Math.min(columns.length - 1, c));
    setRange(!extend ? { r1: row, c1: col, r2: row, c2: col } : { ...(range || { r1: here.r, c1: here.c }), r2: row, c2: col });
    cellNode(row, col)?.focus();
  }

  // A value as another program expects to receive it: the whole value, with the decimal mark of the language.
  const plain = (value, type) => (value === null || value === undefined ? "" : typeof value === "object" ? JSON.stringify(value)
    : typeof value === "number" && es && NUMERIC.test(type) ? String(value).replace(".", ",") : String(value));
  // «1.234» typed with a thousands mark, as a sheet in Spanish copies it.
  const read = (text, type) => (es && NUMERIC.test(type) && /^\s*[+-]?\d{1,3}(\.\d{3})+\s*$/.test(text) ? text.replace(/\./g, "").trim() : text);

  async function paste(text, at) {
    const block = parseBlock(text);
    const one = block.length === 1 && block[0].length === 1;
    // one value over a chosen block fills it; anything bigger starts at its first cell and goes down and right
    const lines = one && at.bottom !== undefined ? Array.from({ length: at.bottom - at.top + 1 }, () => Array(at.right - at.left + 1).fill(block[0][0])) : block;
    setSaid("");
    setError(null);
    let rows = data.rows.slice(at.top);
    if (lines.length > rows.length && view.offset + data.rows.length < data.total) {
      // the block goes on past this page: ask for the rows it reaches, in the order on screen
      try { rows = (await api.rows(dataset, { ...view, desc: view.desc ? "true" : "", offset: view.offset + at.top, limit: lines.length })).rows; }
      catch (problem) { setError(problem.message); return; }
    }
    const cells = [];
    let outside = 0, named = 0;
    lines.forEach((line, i) => line.forEach((value, j) => {
      const c = at.left + j, row = rows[i];
      if (!row || c >= columns.length) { outside += 1; return; }
      if (c === idAt) { named += 1; return; }
      const next = read(value, columns[c].type);
      if (next !== plain(row[c + 1], columns[c].type)) cells.push({ row: keyOf(row), column: columns[c].name, value: next === "" ? null : next });
    }));
    const left = [
      outside && (es ? `${outside} celdas no caben en la tabla y no se han pegado` : `${outside} cells do not fit in the table and were not pasted`),
      named && (es ? `la columna ${data.key} nombra las filas y no se cambia` : `column ${data.key} names the rows and is not changed`),
    ].filter(Boolean).join("; ");
    if (cells.length && !(await change(() => api.editCells(dataset, { cells })))) return;
    setSaid(left);
    setRange({ r1: at.top, c1: at.left, r2: Math.min(data.rows.length, at.top + lines.length) - 1, c2: Math.min(columns.length, at.left + Math.max(...lines.map((l) => l.length))) - 1 });
  }

  // Copy and paste reach the table while one of its cells has the focus; in a field they are the field's own.
  const handlers = useRef({});
  handlers.current = {
    copy(event) {
      if (!box || !data || !grid.current?.contains(document.activeElement) || /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) return;
      const rows = data.rows.slice(box.top, box.bottom + 1).map((row) => columns.slice(box.left, box.right + 1).map((c, j) => plain(row[box.left + j + 1], c.type)));
      event.clipboardData.setData("text/plain", blockText(rows));
      event.preventDefault();
    },
    paste(event) {
      if (!box || !data || busy || !grid.current?.contains(document.activeElement) || /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) return;
      const text = event.clipboardData.getData("text/plain");
      if (!text) return;
      event.preventDefault();
      paste(text, many ? box : { top: box.top, left: box.left });
    },
  };
  useEffect(() => {
    const copy = (e) => handlers.current.copy(e), pasted = (e) => handlers.current.paste(e), release = () => { if (drag.current) drag.current.down = false; };
    document.addEventListener("copy", copy);
    document.addEventListener("paste", pasted);
    window.addEventListener("mouseup", release);
    return () => { document.removeEventListener("copy", copy); document.removeEventListener("paste", pasted); window.removeEventListener("mouseup", release); };
  }, []);

  function cellKey(event, r, c, start) {
    const step = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] }[event.key];
    if (step) {
      event.preventDefault();
      const from = event.shiftKey && range ? { r: range.r2, c: range.c2 } : { r, c };
      goTo(from.r + step[0], from.c + step[1], event.shiftKey, { r, c });
    } else if (event.key === "Enter") { event.preventDefault(); start(); }
    else if (event.key === "Escape") setRange(null);
    else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z" && previous && !busy) { event.preventDefault(); undo(); }
    else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a") {
      event.preventDefault();
      setRange({ r1: 0, c1: 0, r2: data.rows.length - 1, c2: columns.length - 1 });
    }
  }

  async function change(work) {
    setBusy(true);
    setError(null);
    try {
      const out = await work();
      if (!out.unchanged) setPrevious(out.previous ? { steps: out.previous, recipe: out.recipe } : null);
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
        <div className="grid-wrap" style={{ maxHeight: 420 }} ref={grid}>
          <div className="grid-head" style={{ width: "max-content" }}>
            <div className="grid-cell" style={{ width: 36 }} />
            {columns.map((c) => (
              <div key={c.name} className="grid-cell" style={{ width: WIDTH }} title={c.type} onClick={() => sort(c.name)}>
                <button type="button" className="grid-head-label" style={{ font: "inherit" }}>{c.name}{view.sort === c.name && (view.desc ? " ↓" : " ↑")}</button>
              </div>
            ))}
          </div>
          {data.rows.map((row, r) => {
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
                  const chosen = many && inBox(r, i);
                  const start = () => {
                    if (busy || i === idAt) return;
                    const was = value === null ? "" : typeof value === "object" ? JSON.stringify(value) : String(value);
                    setCell({ pos: row[0], row: key, column: c.name, text: was, was });
                  };
                  return (
                    <div key={c.name} className="grid-cell" style={{ width: WIDTH, padding: open ? 2 : undefined, userSelect: open ? undefined : "none", background: chosen ? "color-mix(in srgb, var(--accent) 24%, transparent)" : undefined }} title={raw || undefined}
                      data-column={c.name} data-at={`${r}:${i}`} aria-selected={chosen || undefined} tabIndex={open ? undefined : 0}
                      onFocus={(e) => { if (!open && e.target === e.currentTarget) setRange((v) => (v && (r - v.r1) * (r - v.r2) <= 0 && (i - v.c1) * (i - v.c2) <= 0 ? v : { r1: r, c1: i, r2: r, c2: i })); }}
                      onMouseDown={(e) => {
                        if (open || e.button) return;
                        if (e.shiftKey && range) { e.preventDefault(); drag.current = { moved: true }; goTo(r, i, true); return; }
                        drag.current = { down: true, moved: false };
                        setRange({ r1: r, c1: i, r2: r, c2: i });
                      }}
                      onMouseEnter={(e) => { if (drag.current?.down && e.buttons & 1) { drag.current.moved = true; setRange((v) => v && { ...v, r2: r, c2: i }); } }}
                      onClick={open ? undefined : (e) => { if (drag.current?.moved) { e.currentTarget.focus(); return; } start(); }}
                      onKeyDown={(e) => { if (!open) cellKey(e, r, i, start); }}>
                      {open ? <input autoFocus className="field" style={{ padding: "2px 6px" }} aria-label={`${c.name}, ${es ? "fila" : "row"} ${row[0]}`}
                        value={cell.text} onChange={(e) => setCell({ ...cell, text: e.target.value })} onBlur={save}
                        onPaste={(e) => {
                          // a block from a sheet pasted while writing in a cell fills from that cell
                          const text = e.clipboardData.getData("text/plain").replace(/\r?\n$/, "");
                          if (!/[\t\n]/.test(text)) return;
                          e.preventDefault();
                          setCell(null);
                          paste(text, { top: r, left: i });
                        }}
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
          <span className="help" role="status" data-testid="table-status">{formatNumber(data.total, lang)} {t("common_rows")}
            {stats && <> · {stats.cells} {es ? "celdas elegidas" : "cells chosen"} · {es ? "recuento" : "count"} {stats.filled}
              {stats.numbers > 0 && <> · {es ? "suma" : "sum"} {amount(stats.sum)} · {es ? "media" : "average"} {amount(stats.mean)}</>}</>}
            {said && <> · {said}</>}</span>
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
