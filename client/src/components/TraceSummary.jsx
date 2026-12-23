// What a table would be with other steps: how much changes and the first rows that do, before anything is written.
import React from "react";
import { formatCellValue, formatNumber } from "../format.js";

export default function TraceSummary({ trace, lang }) {
  const es = lang === "es";
  if (!trace) return null;
  if (trace.ok === false || trace.error) return <p role="alert" className="help break-words" style={{ color: "var(--danger-ink)" }}>{trace.error}</p>;
  if (!trace.mapped) {
    return <p className="help" data-testid="trace-summary">{es ? "Quedarían" : "It would be"} {formatNumber(trace.total, lang)} {es ? "filas y" : "rows and"} {trace.columns.length} {es ? "columnas" : "columns"}</p>;
  }
  const changed = Object.values(trace.changed).reduce((a, b) => a + b, 0);
  const gone = trace.rows.filter(([, , will]) => !will).length;
  const said = [
    changed > 0 && `${formatNumber(changed, lang)} ${es ? (changed === 1 ? "celda cambia" : "celdas cambian") : (changed === 1 ? "cell changes" : "cells change")}`,
    trace.added.length > 0 && `${es ? "Columnas nuevas" : "New columns"}: ${trace.added.join(", ")}`,
    trace.removed.length > 0 && `${es ? "Columnas que se quitan" : "Columns dropped"}: ${trace.removed.join(", ")}`,
    gone > 0 && (es ? "Hay filas que se quitan" : "Some rows are removed"),
  ].filter(Boolean);
  const show = (value, column) => formatCellValue(value, column?.type, lang).text ?? "null";
  const before = trace.columns_before;
  const lines = trace.rows.slice(0, 8).map(([pos, was, will]) => {
    if (!was) return [pos, es ? "fila nueva" : "new row"];
    if (!will) return [pos, es ? "se quita" : "removed"];
    return [pos, trace.columns.map((c, i) => {
      const at = before.findIndex((b) => b.name === c.name);
      if (at < 0) return `${c.name}: ${show(will[i], c)}`;
      return JSON.stringify(was[at]) === JSON.stringify(will[i]) ? null : `${c.name}: ${show(was[at], before[at])} → ${show(will[i], c)}`;
    }).filter(Boolean).join(" · ")];
  }).filter(([, text]) => text);
  return (
    <div className="flex min-w-0 flex-col gap-1" data-testid="trace-summary">
      <p className="help">{said.length ? said.join(" · ") : (es ? "No cambia nada" : "Nothing changes")}</p>
      {said.length > 0 && <ul className="help">{lines.map(([pos, text]) => <li key={pos} className="break-words">{es ? "Fila" : "Row"} {pos} · {text}</li>)}</ul>}
    </div>
  );
}
