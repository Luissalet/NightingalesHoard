import React, { useId } from "react";

const FUNCTIONS = ["sum", "avg", "min", "max", "count", "count_distinct", "median", "stddev"];

export function parseGroupColumns(raw) {
  if (Array.isArray(raw)) return raw;
  const text = (raw || "").trim();
  if (text.startsWith("[")) return JSON.parse(text);
  return text.split(",").map((name) => name.trim()).filter(Boolean);
}

const cross = <svg className="h-ic" viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><path d="m4 4 8 8M12 4l-8 8" /></svg>;

/** Columns chosen one after another: what is in, in its order, and the rest to add. */
export function ColumnList({ label, selected, columnNames, onChange, t, manual }) {
  const rest = columnNames.filter((name) => !selected.includes(name));
  return (
    <fieldset className="ng-pick">
      <legend className="label">{label}</legend>
      {selected.map((name, i) => (
        <div key={name} className="ng-pick-row"><span className="h-crece">{name}</span>
          {i > 0 && <button type="button" className="h-btn h-btn-0 h-btn-i h-btn-s" aria-label={`${t("fields_up")} ${name}`} title={t("fields_up")} onClick={() => { const next = [...selected]; next.splice(i - 1, 0, next.splice(i, 1)[0]); onChange(next); }}>↑</button>}
          <button type="button" className="h-btn h-btn-0 h-btn-i h-btn-s" aria-label={`${t("aggregate_remove")} ${name}`} title={t("aggregate_remove")} onClick={() => onChange(selected.filter((x) => x !== name))}>{cross}</button></div>
      ))}
      {rest.length > 0 && <select className="field" value="" aria-label={`${label}: ${t("fields_add")}`} onChange={(e) => e.target.value && onChange([...selected, e.target.value])}>
        <option value="">{t("fields_add")}</option>{rest.map((name) => <option key={name} value={name}>{name}</option>)}</select>}
      {manual}
    </fieldset>
  );
}

/** The value as it is written, for what the form cannot say. Closed unless it cannot be read. */
export function ByHand({ t, value, onChange, placeholder, open }) {
  return <details className="ng-hand" open={open || undefined}><summary>{t("fields_by_hand")}</summary>
    <textarea className="field" rows={3} aria-label={t("fields_by_hand")} value={value ?? ""} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} spellCheck={false} /></details>;
}

export function GroupColumnsField({ value, columnNames, onChange, t }) {
  let selected;
  try {
    const parsed = parseGroupColumns(value);
    if (Array.isArray(parsed) && parsed.every((name) => typeof name === "string")) selected = parsed;
  } catch { /* Keep incomplete manual input editable. */ }
  return <ColumnList label={t("aggregate_group")} selected={selected || []} columnNames={selected ? columnNames : []} onChange={(next) => onChange(JSON.stringify(next))} t={t}
    manual={<ByHand t={t} value={value} onChange={onChange} placeholder='["region"]' open={!selected} />} />;
}

export default function AggregationFields({ value, columnNames, onChange, t }) {
  let rows;
  try {
    const parsed = value?.trim() ? JSON.parse(value) : [];
    if (Array.isArray(parsed) && parsed.every((row) => row && typeof row === "object" && !Array.isArray(row)
      && Object.keys(row).every((key) => ["fn", "column", "alias"].includes(key))
      && (row.fn === undefined || FUNCTIONS.includes(row.fn))
      && [row.column, row.alias].every((item) => item == null || typeof item === "string"))) rows = parsed;
  } catch { /* Never replace malformed or unsupported manual JSON. */ }
  const update = (index, key, next) => onChange(JSON.stringify(rows.map((row, i) => {
    if (i !== index) return row;
    const result = { ...row, [key]: next };
    if (!next && key !== "fn") delete result[key];
    return result;
  })));
  return (
    <fieldset className="ng-pick">
      <legend className="label">{t("aggregate_metrics")}</legend>
      {rows?.map((row, index) => (
        <div key={index} className="ng-metric">
          <select className="field" aria-label={`${t("aggregate_function")} ${index + 1}`} value={row.fn || "sum"} onChange={(e) => update(index, "fn", e.target.value)}>
            {FUNCTIONS.map((fn) => <option key={fn} value={fn}>{t(`aggregate_fn_${fn}`)}</option>)}</select>
          <select className="field" aria-label={`${t("aggregate_column")} ${index + 1}`} value={row.column || ""} onChange={(e) => update(index, "column", e.target.value)}>
            <option value="">{row.fn === "count" ? t("aggregate_all_rows") : "—"}</option>
            {[...new Set([...columnNames, ...(row.column ? [row.column] : [])])].map((name) => <option key={name} value={name}>{name}</option>)}</select>
          <button type="button" className="h-btn h-btn-0 h-btn-i" aria-label={`${t("aggregate_remove")} ${index + 1}`} title={t("aggregate_remove")} onClick={() => onChange(JSON.stringify(rows.filter((_, i) => i !== index)))}>{cross}</button>
          <input className="field" aria-label={`${t("aggregate_alias")} ${index + 1}`} value={row.alias ?? ""} placeholder={`${row.fn || "sum"}_${row.column || "rows"}`} onChange={(e) => update(index, "alias", e.target.value)} />
        </div>
      ))}
      {rows && <button type="button" className="btn btn-sm" onClick={() => onChange(JSON.stringify([...rows, { fn: "sum", ...(columnNames[0] ? { column: columnNames[0] } : {}) }]))}>{t("aggregate_add")}</button>}
      {!rows && <p className="help">{t("aggregate_manual_only")}</p>}
      <ByHand t={t} value={value} onChange={onChange} placeholder='[{"column":"amount","fn":"sum","alias":"total"}]' open={!rows} />
    </fieldset>
  );
}

/** An order: columns, each one up or down. */
export function SortField({ label, value, columnNames, onChange, t }) {
  let rows;
  try {
    const parsed = value?.trim() ? JSON.parse(value) : [];
    if (Array.isArray(parsed)) rows = parsed.map((row) => (typeof row === "string" ? { column: row } : row));
  } catch { /* what was typed by hand stays */ }
  const rest = columnNames.filter((name) => !rows?.some((row) => row.column === name));
  return (
    <fieldset className="ng-pick">
      <legend className="label">{label}</legend>
      {rows?.map((row, i) => (
        <div key={row.column} className="ng-pick-row"><span className="h-crece">{row.column}</span>
          <button type="button" className="h-btn h-btn-0 h-btn-s" onClick={() => onChange(JSON.stringify(rows.map((x, j) => (j === i ? { ...x, desc: !x.desc } : x))))}>{row.desc ? t("fields_desc") : t("fields_asc")}</button>
          <button type="button" className="h-btn h-btn-0 h-btn-i h-btn-s" aria-label={`${t("aggregate_remove")} ${row.column}`} title={t("aggregate_remove")} onClick={() => onChange(JSON.stringify(rows.filter((_, j) => j !== i)))}>{cross}</button></div>
      ))}
      {rows && rest.length > 0 && <select className="field" value="" aria-label={`${label}: ${t("fields_add")}`} onChange={(e) => e.target.value && onChange(JSON.stringify([...rows, { column: e.target.value }]))}>
        <option value="">{t("fields_add")}</option>{rest.map((name) => <option key={name} value={name}>{name}</option>)}</select>}
      <ByHand t={t} value={value} onChange={onChange} placeholder='[{"column":"amount","desc":true}]' open={!rows} />
    </fieldset>
  );
}
