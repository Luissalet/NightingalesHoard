import React, { useMemo, useRef, useState } from "react";
import { FUNCTIONS, quoted } from "./words.js";

/** The engine's complaint about a formula, in words. */
export function plainly(error, es) {
  const text = String(error || "");
  const column = /Referenced column "([^"]+)" not found/.exec(text) || /unknown column\(s\): \['([^']+)'/.exec(text);
  if (column) return es ? `No hay ninguna columna «${column[1]}»` : `There is no column “${column[1]}”`;
  const fn = /Scalar Function with name "?([\w]+)"? does not exist/i.exec(text) || /function.*?"?([\w]+)"? does not exist/i.exec(text);
  if (fn) return es ? `No existe la función ${fn[1]}` : `There is no function ${fn[1]}`;
  if (/No function matches/.test(text)) return es ? "Esos tipos no se pueden combinar así" : "Those types do not combine that way";
  if (/Parser Error/.test(text)) return es ? "La fórmula está a medias" : "The formula is not finished";
  if (/Conversion Error|Could not convert/i.test(text)) return es ? "Algún valor no se puede convertir" : "Some value cannot be converted";
  return text.replace(/^(\w+): /, "").replace(/^\w+ Error: /, "").split(/\n|LINE \d/)[0].slice(0, 160);
}

/** Over the grid, one line: the value of the cell in hand, or the formula of its column. `draft` is a formula being written. */
export default function FormulaBar({ lang, place, value, formula, draft, onDraft, onApply, onCancel, onCommit, columns, error, busy, readOnly, inputRef }) {
  const es = lang === "es";
  const [text, setText] = useState(null);
  const [focused, setFocused] = useState(false);
  const [pick, setPick] = useState(0);
  const own = useRef(null);
  const input = inputRef || own;
  const shown = draft ? draft.expr : text ?? (formula !== null && formula !== undefined ? `= ${formula}` : value ?? "");

  const word = useMemo(() => {
    if (!draft || !focused) return "";
    const at = input.current?.selectionStart ?? draft.expr.length;
    return (/["\p{L}_][\p{L}\p{N}_ ]*$/u.exec(draft.expr.slice(0, at)) || [""])[0].replace(/^"/, "").trim();
  }, [draft, focused, input]);
  const offers = useMemo(() => {
    if (!word) return [];
    const low = word.toLowerCase();
    const mine = columns.filter((c) => c.name.toLowerCase().includes(low) && c.name.toLowerCase() !== low).slice(0, 6).map((c) => ({ text: quoted(c.name), note: es ? "columna" : "column" }));
    const fns = FUNCTIONS.filter(([f, e, n]) => low.length > 1 && (f.toLowerCase().startsWith(low) || (es ? e : n).split(" ").some((w) => w.length > 3 && w.startsWith(low)))).slice(0, 6).map(([f, e, n]) => ({ text: f, note: es ? e : n }));
    return [...mine, ...fns].slice(0, 8);
  }, [word, columns, es]);

  function take(offer) {
    const node = input.current, at = node.selectionStart ?? draft.expr.length;
    const head = draft.expr.slice(0, at), from = head.length - (/["\p{L}_][\p{L}\p{N}_ ]*$/u.exec(head) || [""])[0].length;
    onDraft({ ...draft, expr: head.slice(0, from) + offer.text + draft.expr.slice(at) });
    setPick(0);
    requestAnimationFrame(() => { node.focus(); node.setSelectionRange(from + offer.text.length, from + offer.text.length); });
  }
  function change(next) {
    setPick(0);
    if (draft) { onDraft({ ...draft, expr: next }); return; }
    const said = next.replace(/^\s*=\s*/, "");
    if (/^\s*=/.test(next) && place) { setText(null); onDraft({ name: place.column, expr: said, was: formula ?? null }); return; }
    setText(next);
  }
  function key(e) {
    e.stopPropagation();
    if (draft && offers.length && (e.key === "ArrowDown" || e.key === "ArrowUp")) { e.preventDefault(); setPick((pick + (e.key === "ArrowDown" ? 1 : -1) + offers.length) % offers.length); return; }
    if (draft && offers.length && e.key === "Tab") { e.preventDefault(); take(offers[pick]); return; }
    if (e.key === "Enter") { e.preventDefault(); if (draft) onApply(); else if (text !== null) { onCommit(text); setText(null); } }
    if (e.key === "Escape") { e.preventDefault(); setText(null); if (draft) onCancel(); }
  }

  return (
    <div className="ng-formula" data-draft={draft ? "" : undefined}>
      {draft ? (
        <input className="ng-formula-name" aria-label={es ? "Nombre de la columna" : "Column name"} value={draft.name} size={Math.max(6, draft.name.length)} onKeyDown={key} onChange={(e) => onDraft({ ...draft, name: e.target.value })} />
      ) : <span className="ng-formula-place" title={place?.label}>{place?.label || ""}</span>}
      <span className="ng-formula-eq" aria-hidden="true">=</span>
      <input ref={input} className="ng-formula-text" spellCheck={false} aria-label={draft ? (es ? "Fórmula" : "Formula") : es ? "Valor de la celda" : "Cell value"} aria-invalid={!!error || undefined}
        value={draft ? shown : String(shown).replace(/^= /, "")} disabled={!draft && (!place || (readOnly && formula == null))} data-formula={draft || formula != null ? "" : undefined}
        placeholder={draft ? (es ? "cantidad * precio" : "quantity * price") : ""}
        onFocus={() => { setFocused(true); if (!draft && formula != null && place) onDraft({ name: place.column, expr: formula, was: formula }); }}
        onBlur={() => { setTimeout(() => setFocused(false), 150); if (text !== null) { onCommit(text); setText(null); } }}
        onChange={(e) => change(!draft && formula == null && /^\s*=/.test(e.target.value) ? e.target.value : e.target.value)} onKeyDown={key} />
      {draft && <>
        {error && <span className="ng-formula-error" role="alert" title={error}>{plainly(error, es)}</span>}
        <button type="button" className="h-btn h-btn-0 h-btn-s" onClick={onCancel}>{es ? "Cancelar" : "Cancel"}</button>
        <button type="button" className="h-btn h-btn-1 h-btn-s" disabled={busy || !!error || !draft.expr.trim() || !draft.name.trim()} onClick={onApply}>{draft.was != null ? (es ? "Cambiar" : "Change") : es ? "Aplicar" : "Apply"}</button>
      </>}
      {draft && focused && offers.length > 0 && (
        <div className="ng-offers h-suelto" role="listbox">
          {offers.map((o, i) => <button key={o.text} type="button" role="option" aria-selected={i === pick} className="h-fila" onPointerDown={(e) => { e.preventDefault(); take(o); }}><span className="h-crece">{o.text}</span><small>{o.note}</small></button>)}
        </div>
      )}
    </div>
  );
}
