import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { formatCellValue, formatNumber } from "../format.js";
import { typeName } from "./Sheet.jsx";

/** What a column holds: its figures, its values by how often they appear, and what can be done with it. */
export default function ColumnPanel({ dataset, version, column, entry, lang, badge, formula, onStep, onFormula, onFilter, onAsk }) {
  const es = lang === "es";
  const [values, setValues] = useState(null);
  const [error, setError] = useState(null);
  const [more, setMore] = useState(false);
  useEffect(() => {
    if (!column) return undefined;
    let mine = true;
    setValues(null); setError(null); setMore(false);
    api.frequencies(dataset, column.name, version, 0, 12).then((r) => mine && setValues(r), (e) => mine && setError(e.message));
    return () => { mine = false; };
  }, [dataset, version, column?.name]);
  if (!column) return <div className="h-vacio"><b>{es ? "Ninguna columna elegida" : "No column selected"}</b></div>;
  const e = entry || {};
  const number = (v) => (typeof v === "number" ? formatNumber(v, lang, { maximumFractionDigits: 3 }) : formatCellValue(v, column.type, lang).text ?? "");
  const facts = [
    [es ? "Huecos" : "Empty", e.nulls_pct !== undefined ? `${formatNumber(e.nulls_pct, lang)} %` : ""], [es ? "Distintos" : "Distinct", values?.value_count ?? e.distinct_approx],
    [es ? "Mínimo" : "Min", e.min], [es ? "Máximo" : "Max", e.max], [es ? "Media" : "Mean", e.mean], [es ? "Mediana" : "Median", e.median], [es ? "Desviación" : "Std dev", e.sd],
    [es ? "Atípicos" : "Outliers", e.outliers_iqr],
  ].filter(([, v]) => v !== undefined && v !== null && v !== "");
  const top = Math.max(...(e.histogram || [0]), 1);
  const most = values?.rows?.[0]?.count || 1;
  async function all() {
    try { const next = await api.frequencies(dataset, column.name, version, values.rows.length, 50); setValues({ ...next, rows: [...values.rows, ...next.rows] }); setMore(true); } catch (err) { setError(err.message); }
  }
  return (
    <div className="ng-column" data-testid="column-panel">
      <div className="ng-column-head"><b>{column.name}</b>{badge}<small>{typeName(column.type, lang)}</small></div>
      {formula && <button type="button" className="ng-column-formula" onClick={onFormula} title={es ? "Cambiar la fórmula" : "Change the formula"}>= {formula}</button>}
      <div className="ng-column-acts">
        <button type="button" className="h-btn h-btn-s" onClick={() => onStep("filter", { expr: `"${column.name}" ` })}>{es ? "Filtrar" : "Filter"}</button>
        <button type="button" className="h-btn h-btn-s" onClick={() => onStep("cast", { column: column.name })}>{es ? "Cambiar tipo" : "Change type"}</button>
        <button type="button" className="h-btn h-btn-s" onClick={() => onStep("fill_null", { column: column.name, strategy: "value" })} disabled={!e.nulls_pct}>{es ? "Rellenar" : "Fill"}</button>
        <button type="button" className="h-btn h-btn-s" onClick={() => onStep("replace", { column: column.name })}>{es ? "Buscar y cambiar" : "Replace"}</button>
      </div>
      {e.histogram && <div className="ng-hist" data-look="data" aria-hidden="true">{e.histogram.map((v, i) => <i key={i} style={{ height: `${Math.max(2, (v / top) * 100)}%` }} />)}</div>}
      <dl>{facts.map(([k, v]) => <React.Fragment key={k}><dt>{k}</dt><dd>{number(v)}</dd></React.Fragment>)}</dl>
      <div className="ng-values" data-testid="column-values">
        {error && <p className="h-error">{error}</p>}
        {values?.rows?.map((r) => {
          const text = r.value === null ? (es ? "vacío" : "empty") : formatCellValue(r.value, column.type, lang).text ?? String(r.value);
          return <button key={String(r.value)} type="button" className="h-fila" title={es ? "Ver solo estas filas" : "See only these rows"} onClick={() => onFilter(column.name, r.value)}>
            {most > 1 && <i style={{ width: `${(r.count / most) * 100}%` }} data-look="data" />}<span className="h-crece" data-empty={r.value === null || undefined}>{text}</span><small>{formatNumber(r.count, lang)}</small></button>;
        })}
        {values?.next_offset !== null && values?.next_offset !== undefined && <button type="button" className="h-btn h-btn-0 h-btn-s" onClick={all}>{more ? (es ? "Más" : "More") : `${es ? "Ver los" : "All"} ${formatNumber(values.value_count, lang)} ${es ? "valores" : "values"}`}</button>}
      </div>
      {onAsk}
    </div>
  );
}
