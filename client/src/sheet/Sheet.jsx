import React, { forwardRef, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState } from "react";
import { formatCellValue } from "../format.js";
import { isNumeric } from "./rows.js";

const HEAD = 30;
const GUTTER = 52;
const OVER = 8;
const ROW = () => (matchMedia("(max-width:760px),(pointer:coarse)").matches ? 40 : 27);

const TYPE = { es: { n: "número", d: "fecha", b: "sí o no", t: "texto", x: "otro" }, en: { n: "number", d: "date", b: "yes or no", t: "text", x: "other" } };
export function typeName(type, lang) {
  const k = isNumeric(type) ? "n" : /^(DATE|TIME)/.test(type || "") ? "d" : type === "BOOLEAN" ? "b" : type === "VARCHAR" ? "t" : "x";
  return TYPE[lang === "es" ? "es" : "en"][k];
}

/** How the values of a column are written: every number with the same decimals, so the figures line up. */
export function writer(column, sample, lang) {
  const es = lang === "es";
  if (column.type === "BOOLEAN") return (v) => (v === null || v === undefined ? { text: null } : { text: v ? (es ? "sí" : "yes") : "no" });
  if (!isNumeric(column.type)) return (v) => formatCellValue(v, column.type, lang);
  let decimals = 0;
  for (const v of sample) if (typeof v === "number" && !Number.isInteger(v)) decimals = Math.max(decimals, Math.min(4, (String(v).split(".")[1] || "").replace(/e.*$/, "").length));
  if (decimals === 1) decimals = 2;
  const own = new Intl.NumberFormat(es ? "es-ES" : "en-US", { minimumFractionDigits: decimals, maximumFractionDigits: Math.max(decimals, 4), useGrouping: "always" });
  const plain = /(^|_)(id|year|año|anio|ejercicio|cp|codigo|code)$/i.test(column.name) && !decimals;
  return (v) => (typeof v !== "number" ? formatCellValue(v, column.type, lang) : { text: plain ? String(v) : own.format(v), raw: es ? String(v).replace(".", ",") : String(v) });
}

function widthOf(column, sample, write) {
  let longest = column.name.length + 3;
  for (const value of sample) {
    const text = write(value).text;
    if (text !== null && text !== undefined) longest = Math.max(longest, Math.min(String(text).length, 42));
  }
  return Math.round(Math.min(300, Math.max(72, longest * 7.1 + 22)));
}

/** The grid: rows by windows, one selected range, cells written in place. Everything it does not own comes in as props:
 * `columns` (`{name, type, state?, formula?}`), `source` (see rows.js), `marks` (`"row column"` → a proposed change). */
const Sheet = forwardRef(function Sheet({ columns, source, total, lang, sort, onSort, selected, onSelect, column, onColumn, onColumnMenu, onEdit, onPaste, onClear,
  onOpenRow, onDeleteRows, marks, current, reviewKey, readOnly, label, storeKey, onStats, thing }, ref) {
  const wrap = useRef(null);
  const [view, setView] = useState({ top: 0, height: 600 });
  const [rowH, setRowH] = useState(ROW);
  const [editing, setEditing] = useState(null);
  const [widths, setWidths] = useState({});
  const drag = useRef(null);
  const es = lang === "es";

  useEffect(() => { try { setWidths(JSON.parse(localStorage.getItem(`ng-widths:${storeKey}`)) || {}); } catch { setWidths({}); } }, [storeKey]);
  useLayoutEffect(() => {
    const node = wrap.current;
    const measure = () => { setView({ top: node.scrollTop, height: node.clientHeight }); setRowH(ROW()); };
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(node);
    return () => watch.disconnect();
  }, []);

  const names = columns.map((c) => c.name).join("\u0000");
  const [auto, write] = useMemo(() => {
    const out = {}, writers = [];
    columns.forEach((c, i) => {
      const sample = [];
      for (let r = 0; r < Math.min(60, total); r += 1) { const row = source.row(r); if (row) sample.push(row.cells[i]); }
      writers[i] = writer(c, sample, lang);
      out[c.name] = widthOf(c, sample, writers[i]);
    });
    return [out, writers];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [names, source.info, lang]);
  const width = (c) => widths[c.name] || auto[c.name] || 120;
  const lefts = [];
  let x = GUTTER;
  for (const c of columns) { lefts.push(x); x += width(c); }

  const first = Math.max(0, Math.floor(view.top / rowH) - OVER);
  const last = Math.min(total, Math.ceil((view.top + view.height) / rowH) + OVER);
  useEffect(() => { source.need(first, last); }, [first, last, source]);

  const range = selected && { r1: Math.min(selected.r, selected.r2 ?? selected.r), r2: Math.max(selected.r, selected.r2 ?? selected.r),
    c1: Math.min(selected.c, selected.c2 ?? selected.c), c2: Math.max(selected.c, selected.c2 ?? selected.c) };

  const reveal = useCallback((r, c) => {
    const node = wrap.current;
    if (!node) return;
    const top = r * rowH, bottom = top + rowH;
    if (top < node.scrollTop) node.scrollTop = top;
    else if (bottom > node.scrollTop + node.clientHeight - HEAD) node.scrollTop = bottom - node.clientHeight + HEAD;
    if (c !== undefined && lefts[c] !== undefined) {
      if (lefts[c] - GUTTER < node.scrollLeft) node.scrollLeft = lefts[c] - GUTTER;
      else if (lefts[c] + width(columns[c]) > node.scrollLeft + node.clientWidth) node.scrollLeft = lefts[c] + width(columns[c]) - node.clientWidth;
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rowH, names, widths, auto]);
  useImperativeHandle(ref, () => ({ reveal, focus: () => wrap.current?.focus({ preventScroll: true }), edit: () => selected && startEdit(selected.r, selected.c) }));

  function select(r, c, extend) {
    if (!total || !columns.length) return;
    const row = Math.max(0, Math.min(total - 1, r)), col = Math.max(0, Math.min(columns.length - 1, c));
    onSelect(extend && selected ? { ...selected, r2: row, c2: col } : { r: row, c: col });
    reveal(row, col);
  }
  function startEdit(r, c, text) {
    const col = columns[c], row = source.row(r);
    if (readOnly || !row || !col || col.state === "gone") return;
    const value = row.cells[c];
    setEditing({ r, c, text: text ?? (value === null || value === undefined ? "" : isNumeric(col.type) && es ? String(value).replace(".", ",") : String(value)) });
  }
  function commit(move) {
    const { r, c, text } = editing;
    const row = source.row(r), col = columns[c];
    setEditing(null);
    wrap.current?.focus({ preventScroll: true });
    const old = row.cells[c];
    if (text !== (old === null || old === undefined ? "" : isNumeric(col.type) && es ? String(old).replace(".", ",") : String(old))) onEdit([{ r, c, text }]);
    if (move) select(r + move[0], c + move[1]);
  }

  // What is selected, in numbers: count, sum and mean of what is loaded.
  useEffect(() => {
    if (!range || (range.r1 === range.r2 && range.c1 === range.c2)) { onStats?.(null); return; }
    let count = 0, sum = 0, numbers = 0;
    for (let r = range.r1; r <= Math.min(range.r2, range.r1 + 20000); r += 1) {
      const row = source.row(r);
      if (row) for (let c = range.c1; c <= range.c2; c += 1) {
        const v = row.cells[c];
        if (v === null || v === undefined || v === "") continue;
        count += 1;
        if (typeof v === "number") { sum += v; numbers += 1; }
      }
    }
    onStats?.({ rows: range.r2 - range.r1 + 1, count, sum: numbers ? sum : null, mean: numbers ? sum / numbers : null });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected, source]);

  function copy(event) {
    if (!range || editing) return;
    const lines = [];
    for (let r = range.r1; r <= range.r2; r += 1) {
      const row = source.row(r);
      if (row) lines.push(row.cells.slice(range.c1, range.c2 + 1).map((v) => (v === null || v === undefined ? "" : typeof v === "number" && es ? String(v).replace(".", ",") : String(v))).join("\t"));
    }
    event.clipboardData.setData("text/plain", lines.join("\n"));
    event.preventDefault();
  }
  function paste(event) {
    if (!range || editing || readOnly) return;
    const text = event.clipboardData.getData("text/plain");
    if (!text) return;
    event.preventDefault();
    const grid = text.replace(/\r?\n$/, "").split(/\r?\n/).map((l) => l.split("\t"));
    const one = grid.length === 1 && grid[0].length === 1;
    const out = [];
    if (one) for (let r = range.r1; r <= range.r2; r += 1) for (let c = range.c1; c <= range.c2; c += 1) out.push({ r, c, text: grid[0][0] });
    else grid.forEach((line, i) => line.forEach((v, j) => { if (range.r1 + i < total && range.c1 + j < columns.length) out.push({ r: range.r1 + i, c: range.c1 + j, text: v }); }));
    onPaste(out);
    onSelect({ r: range.r1, c: range.c1, r2: Math.min(total - 1, range.r1 + (one ? range.r2 - range.r1 : grid.length - 1)), c2: Math.min(columns.length - 1, range.c1 + (one ? range.c2 - range.c1 : grid[0].length - 1)) });
  }

  function key(event) {
    if (editing || event.target !== wrap.current) return;
    if (!event.ctrlKey && !event.metaKey && !event.altKey && reviewKey?.(event.key)) { event.preventDefault(); return; }
    const at = selected || { r: 0, c: 0 };
    const r = event.shiftKey ? at.r2 ?? at.r : at.r, c = event.shiftKey ? at.c2 ?? at.c : at.c;
    const page = Math.max(1, Math.floor(view.height / rowH) - 2);
    const go = { ArrowDown: [r + 1, c], ArrowUp: [r - 1, c], ArrowRight: [r, c + 1], ArrowLeft: [r, c - 1], PageDown: [r + page, c], PageUp: [r - page, c],
      Home: [event.ctrlKey ? 0 : r, 0], End: [event.ctrlKey ? total - 1 : r, columns.length - 1] }[event.key];
    if (go) {
      event.preventDefault();
      if (event.ctrlKey && event.key.startsWith("Arrow")) select(event.key === "ArrowDown" ? total - 1 : event.key === "ArrowUp" ? 0 : r, event.key === "ArrowRight" ? columns.length - 1 : event.key === "ArrowLeft" ? 0 : c, event.shiftKey);
      else select(go[0], go[1], event.shiftKey);
      return;
    }
    if (event.key === "Tab" && selected) { event.preventDefault(); select(at.r, at.c + (event.shiftKey ? -1 : 1)); return; }
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a") { event.preventDefault(); onSelect({ r: 0, c: 0, r2: total - 1, c2: columns.length - 1 }); return; }
    if (event.ctrlKey || event.metaKey || event.altKey || !selected) return;
    if (event.key === "Enter" || event.key === "F2") { event.preventDefault(); startEdit(at.r, at.c); }
    else if (event.key === " ") { event.preventDefault(); event.stopPropagation(); onOpenRow?.(at.r); }
    else if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault();
      if (range.c1 === 0 && range.c2 === columns.length - 1 && onDeleteRows) onDeleteRows(range.r1, range.r2);
      else onClear(range);
    } else if (event.key === "Escape") onSelect({ r: at.r, c: at.c });
    else if (event.key.length === 1) { event.preventDefault(); startEdit(at.r, at.c, event.key); }
  }

  function down(event, r, c) {
    if (event.button !== 0) return;
    if (editing) commit();
    wrap.current.focus({ preventScroll: true });
    if (c < 0) { onSelect({ r, c: 0, r2: r, c2: columns.length - 1 }); return; }
    select(r, c, event.shiftKey);
    drag.current = { r, c };
  }
  function over(r, c) { if (drag.current && c >= 0) onSelect({ ...drag.current, r2: r, c2: c }); }
  useEffect(() => { const up = () => { drag.current = null; }; addEventListener("pointerup", up); return () => removeEventListener("pointerup", up); }, []);

  function resize(event, c) {
    event.preventDefault(); event.stopPropagation();
    const start = event.clientX, was = width(c);
    const move = (e) => setWidths((old) => ({ ...old, [c.name]: Math.max(48, was + e.clientX - start) }));
    const done = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", done); setWidths((old) => { try { localStorage.setItem(`ng-widths:${storeKey}`, JSON.stringify(old)); } catch { /* private window */ } return old; }); };
    addEventListener("pointermove", move); addEventListener("pointerup", done);
  }

  const body = [];
  for (let r = first; r < last; r += 1) {
    const row = source.row(r);
    const picked = range && r >= range.r1 && r <= range.r2;
    body.push(
      <div key={r} role="row" aria-rowindex={r + 2} className="ng-row" data-state={row?.state || undefined} style={{ top: r * rowH, height: rowH, width: x }}>
        <div className="ng-gutter" role="rowheader" data-on={picked || undefined} onPointerDown={(e) => down(e, r, -1)}>{row?.pos ?? ""}</div>
        {columns.map((c, i) => {
          const on = picked && i >= range.c1 && i <= range.c2;
          const focus = selected && selected.r === r && selected.c === i;
          const mark = row && marks?.get(`${row.key ?? row.pos} ${c.name}`);
          const was = row?.was?.[i];
          const value = row ? row.cells[i] : undefined;
          const say = write[i] || ((v) => formatCellValue(v, c.type, lang));
          const { text, raw } = row ? say(value) : { text: "" };
          return (
            <div key={c.name} role="gridcell" aria-colindex={i + 2} aria-selected={on || undefined} className="ng-cell" data-num={isNumeric(c.type) || undefined} data-focus={focus || undefined}
              data-col={column === c.name || undefined} data-state={c.state || undefined} data-was={was ? "" : undefined} data-mark={mark ? (mark.id === current ? "now" : "yes") : undefined}
              style={{ left: lefts[i], width: width(c) }} title={raw || undefined} onPointerDown={(e) => down(e, r, i)} onPointerEnter={() => over(r, i)} onDoubleClick={() => startEdit(r, i)}>
              {(was || mark) && <s>{say(was ? was.value : mark.before).text ?? (es ? "vacío" : "empty")}</s>}
              {mark ? <ins>{say(mark.after).text ?? (es ? "vacío" : "empty")}</ins> : was ? <ins>{text ?? (es ? "vacío" : "empty")}</ins> : text === null ? <i className="ng-null" /> : text}
            </div>
          );
        })}
      </div>,
    );
  }
  const edited = editing && columns[editing.c];

  return (
    <div ref={wrap} className="ng-sheet h-rueda" role="grid" tabIndex={0} aria-label={label} aria-rowcount={total + 1} aria-colcount={columns.length + 1} data-testid="data-grid" data-look="content"
      data-hoard-thing={thing || undefined} data-hoard-type={thing ? "table" : undefined} data-hoard-title={thing ? label : undefined} data-hoard-drag="off"
      onScroll={(e) => setView({ top: e.currentTarget.scrollTop, height: e.currentTarget.clientHeight })} onKeyDown={key} onCopy={copy} onPaste={paste}>
      <div className="ng-head" role="row" style={{ width: x, height: HEAD }}>
        <div className="ng-gutter" role="columnheader" onClick={() => total && onSelect({ r: 0, c: 0, r2: total - 1, c2: columns.length - 1 })} title={es ? "Elegir todo" : "Select all"} />
        {columns.map((c, i) => (
          <div key={c.name} role="columnheader" aria-sort={sort?.sort === c.name ? (sort.desc ? "descending" : "ascending") : undefined} className="ng-th" data-on={column === c.name || undefined}
            data-state={c.state || undefined} data-num={isNumeric(c.type) || undefined} style={{ left: lefts[i], width: width(c) }}
            onContextMenu={(e) => { e.preventDefault(); onColumn(c.name, i); onColumnMenu?.(c, e.clientX, e.clientY); }}>
            <button type="button" className="ng-th-name" title={`${c.name}, ${typeName(c.type, lang)}`} onClick={() => onColumn(c.name, i)} onDoubleClick={() => onSort?.(c.name)}>
              {c.formula && <em aria-label={es ? "Fórmula" : "Formula"}>=</em>}<span>{c.name}</span>
            </button>
            {sort?.sort === c.name && <button type="button" className="ng-sort" onClick={() => onSort?.(c.name)} aria-label={es ? "Cambiar el orden" : "Change the order"}>{sort.desc ? "↓" : "↑"}</button>}
            {onColumnMenu && <button type="button" className="ng-th-more" aria-label={`${es ? "Acciones de" : "Actions for"} ${c.name}`} onClick={(e) => { const b = e.currentTarget.getBoundingClientRect(); onColumn(c.name, i); onColumnMenu(c, b.left, b.bottom + 4); }}>
              <svg className="h-ic" viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M4 6.5 8 10.5l4-4" fill="none" stroke="currentColor" strokeWidth="1.5" /></svg></button>}
            <span className="ng-grip" onPointerDown={(e) => resize(e, c)} onDoubleClick={() => setWidths(({ [c.name]: _gone, ...rest }) => rest)} />
          </div>
        ))}
      </div>
      <div className="ng-body" style={{ height: total * rowH, width: x }}>
        {body}
        {editing && edited && (
          <input className="ng-editor" autoFocus aria-label={edited.name} value={editing.text} data-num={isNumeric(edited.type) || undefined}
            style={{ top: editing.r * rowH, left: lefts[editing.c], height: rowH, minWidth: width(edited), width: `${Math.max(8, editing.text.length + 2)}ch` }}
            onChange={(e) => setEditing({ ...editing, text: e.target.value })} onBlur={() => editing && commit()}
            onKeyDown={(e) => {
              e.stopPropagation();
              if (e.key === "Enter") { e.preventDefault(); commit([e.shiftKey ? -1 : 1, 0]); }
              else if (e.key === "Tab") { e.preventDefault(); commit([0, e.shiftKey ? -1 : 1]); }
              else if (e.key === "Escape") { setEditing(null); setTimeout(() => wrap.current?.focus({ preventScroll: true })); }
            }} />
        )}
      </div>
    </div>
  );
});
export default Sheet;
