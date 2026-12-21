import React from "react";
import { ByHand } from "./AggregationFields.jsx";

export default function JoinKeyPairs({ value, columnNames, rightColumnNames, onChange, t }) {
  let rows;
  try {
    const parsed = value?.trim() ? JSON.parse(value) : [];
    if (Array.isArray(parsed) && parsed.every((row) => row && typeof row === "object" && !Array.isArray(row)
      && Object.keys(row).every((key) => ["left", "right"].includes(key))
      && [row.left, row.right].every((name) => name === undefined || typeof name === "string"))) rows = parsed;
  } catch { /* Preserve incomplete or unsupported manual JSON. */ }
  const update = (index, side, next) => onChange(JSON.stringify(rows.map((row, i) => i === index ? { ...row, [side]: next } : row)));
  return <fieldset className="ng-pick">
    <legend className="label">{t("join_keys")}</legend>
    {rows?.map((row, index) => <div key={index} className="ng-key">
      {[["left", columnNames], ["right", rightColumnNames]].map(([side, names]) => (
        <select key={side} className="field" aria-label={`${t(`join_${side}_column`)} ${index + 1}`} value={row[side] || ""} onChange={(event) => update(index, side, event.target.value)}>
          <option value="">{t(`join_${side}_column`)}</option>
          {[...new Set([...names, ...(row[side] ? [row[side]] : [])])].map((name) => <option key={name} value={name}>{name}</option>)}
        </select>))}
      <button type="button" className="h-btn h-btn-0 h-btn-i" aria-label={`${t("join_remove_key")} ${index + 1}`} title={t("join_remove_key")} onClick={() => onChange(JSON.stringify(rows.filter((_, i) => i !== index)))}>×</button>
    </div>)}
    {rows && <button type="button" className="btn btn-sm" onClick={() => { const both = columnNames.filter((name) => rightColumnNames.includes(name) && !rows.some((row) => row.left === name)); onChange(JSON.stringify([...rows, { left: both[0] || "", right: both[0] || "" }])); }}>{t("join_add_key")}</button>}
    {!rows && <p className="help">{t("join_manual_only")}</p>}
    <ByHand t={t} value={value} onChange={onChange} placeholder='[{"left":"region_id","right":"id"}]' open={!rows} />
  </fieldset>;
}
