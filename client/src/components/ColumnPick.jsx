import React from "react";

/** Columns chosen one after another: what is in, in its order, and the rest to add. With `rows` each one goes up or down (an order). */
export default function ColumnPick({ label, chosen, columnNames, onChange, onFlip, t }) {
  const names = chosen.map((item) => item.column);
  const rest = columnNames.filter((name) => !names.includes(name));
  return (
    <fieldset className="flex min-w-0 flex-col gap-2 md:col-span-2">
      <legend className="label">{label}</legend>
      {chosen.map((item, i) => (
        <div key={item.column} className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="min-w-0 flex-1" style={{ overflowWrap: "anywhere" }}>{item.column}</span>
          {onFlip && <button type="button" className="btn btn-sm" onClick={() => onFlip(i)}>{item.desc ? t("fields_desc") : t("fields_asc")}</button>}
          {i > 0 && <button type="button" className="btn btn-sm" aria-label={`${t("fields_up")} ${item.column}`} onClick={() => { const next = [...chosen]; next.splice(i - 1, 0, next.splice(i, 1)[0]); onChange(next); }}>{t("fields_up")}</button>}
          <button type="button" className="btn btn-sm" aria-label={`${t("fields_remove")} ${item.column}`} onClick={() => onChange(chosen.filter((_, j) => j !== i))}>{t("fields_remove")}</button>
        </div>
      ))}
      {rest.length > 0 && (
        <select className="field" value="" aria-label={`${label}: ${t("fields_add")}`} onChange={(event) => event.target.value && onChange([...chosen, { column: event.target.value }])}>
          <option value="">{t("fields_add")}</option>
          {rest.map((name) => <option key={name} value={name}>{name}</option>)}
        </select>
      )}
    </fieldset>
  );
}

/** An order kept as JSON: [{"column":"amount","desc":true}]. What cannot be read is left to be written by hand. */
export function SortPick({ label, value, columnNames, onChange, t }) {
  let rows = null;
  try {
    const parsed = value?.trim() ? JSON.parse(value) : [];
    if (Array.isArray(parsed)) rows = parsed.map((row) => (typeof row === "string" ? { column: row } : row));
  } catch { /* written by hand */ }
  if (!rows) return <label className="md:col-span-2"><span className="label">{label}</span><textarea className="field" rows={3} value={value} onChange={(event) => onChange(event.target.value)} /></label>;
  const save = (next) => onChange(next.length ? JSON.stringify(next) : "");
  return <ColumnPick label={label} chosen={rows} columnNames={columnNames} onChange={save} onFlip={(i) => save(rows.map((row, j) => (j === i ? { ...row, desc: !row.desc } : row)))} t={t} />;
}
