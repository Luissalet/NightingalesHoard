import React, { useId } from "react";
import { useApp } from "../App.jsx";
import AggregationFields, { ColumnList, GroupColumnsField, SortField, parseGroupColumns } from "./AggregationFields.jsx";
import JoinKeyPairs from "./JoinKeyPairs.jsx";
import { w } from "../words.js";

/** Field specs per step op: keeps the toolbar a real form (not a raw JSON box)
 * for the common cases, while still covering every op type from the brief. */
const STEP_FIELDS = {
  filter: [{ name: "expr", label: "SQL condition", type: "text", placeholder: "amount > 0 AND region = 'Madrid'" }],
  select: [{ name: "columns", label: "Columns to keep (comma-separated)", type: "list" }],
  drop: [{ name: "columns", label: "Columns to drop (comma-separated)", type: "list" }],
  rename: [{ name: "mapping", label: "Renames (old:new, one per line)", type: "kv" }],
  cast: [
    { name: "column", label: "Column", type: "column" },
    { name: "to", label: "To type", type: "select", options: ["integer", "double", "decimal", "varchar", "date", "timestamp", "boolean"] },
    { name: "spanish_number", label: "Parse as Spanish number (1.234,56)", type: "bool" },
    { name: "date_format", label: "Date format (optional, e.g. %d/%m/%Y)", type: "text" },
  ],
  fill_null: [
    { name: "column", label: "Column", type: "column" },
    { name: "strategy", label: "Strategy", type: "select", options: ["value", "mean", "median", "mode", "forward"] },
    { name: "value", label: "Value (strategy=value)", type: "text" },
  ],
  drop_duplicates: [{ name: "subset", label: "Match on columns (comma-separated, empty = all)", type: "list" }],
  derive: [
    { name: "name", label: "New column name", type: "text" },
    { name: "expr", label: "SQL expression", type: "text", placeholder: "qty * price" },
  ],
  split_column: [
    { name: "column", label: "Column", type: "column" },
    { name: "delimiter", label: "Delimiter", type: "text", placeholder: "-" },
    { name: "into", label: "New column names (comma-separated)", type: "list" },
  ],
  text: [
    { name: "column", label: "Column", type: "column" },
    { name: "op", label: "Operation", type: "select", options: ["trim", "upper", "lower", "title", "strip_accents", "collapse_spaces"] },
    { name: "new_column", label: "New column (optional; blank = overwrite)", type: "text" },
  ],
  replace: [
    { name: "column", label: "Column", type: "column" },
    { name: "pattern", label: "Find", type: "text" },
    { name: "replacement", label: "Replace with", type: "text" },
    { name: "regex", label: "Treat find as regex", type: "bool" },
  ],
  bin: [
    { name: "column", label: "Column", type: "column" },
    { name: "bins", label: "Number of bins", type: "number", default: 5 },
    { name: "new_column", label: "New column name (optional)", type: "text" },
    { name: "edges", label: "Interval edges (optional JSON)", labelKey: "bin_edges", type: "json", placeholder: "[0, 10, 25]", helpKey: "bin_edges_help" },
    { name: "labels", label: "Interval labels (optional JSON)", labelKey: "bin_labels", type: "json", placeholder: '["Bajo", "Medio"]', helpKey: "bin_labels_help" },
  ],
  date_parts: [
    { name: "column", label: "Date/timestamp column", type: "column" },
    { name: "parts", label: "Parts (comma-separated)", type: "list", placeholder: "year,month,day" },
  ],
  group: [
    { name: "group_by", label: "Group by", type: "group_columns" },
    { name: "aggregations", label: "Aggregations", type: "aggregations" },
  ],
  pivot: [
    { name: "on", label: "Pivot column", type: "column" },
    { name: "value", label: "Value column", type: "column" },
    { name: "fn", label: "Aggregate", type: "select", options: ["sum", "avg", "count", "min", "max"] },
    { name: "group_by", label: "Group by (comma-separated, optional)", type: "list" },
  ],
  unpivot: [
    { name: "on", label: "Columns to unpivot (comma-separated)", type: "list" },
    { name: "name_col", label: "Key column name", type: "text", default: "key" },
    { name: "value_col", label: "Value column name", type: "text", default: "value" },
  ],
  join: [
    { name: "other_dataset", label: "Other dataset", labelKey: "join_other", type: "dataset" },
    { name: "on", label: "Join keys", type: "join_keys" },
    { name: "how", label: "Join type", labelKey: "join_kind", emptyLabelKey: "join_default_left", type: "select", options: ["left", "inner", "right", "full"] },
  ],
  union: [
    { name: "other_dataset", label: "Other dataset", type: "dataset" },
    { name: "distinct", label: "Remove duplicate rows", type: "bool" },
  ],
  sort: [{ name: "by", label: 'Sort by (JSON, e.g. [{"column":"amount","desc":true}])', type: "json" }],
  sample: [
    { name: "n", label: "Row count", type: "number" },
    { name: "seed", label: "Seed", type: "number", default: 42 },
  ],
  window: [
    { name: "fn", label: "Function", type: "select", options: ["lag", "lead", "rolling_mean", "rolling_sum", "row_number", "rank"] },
    { name: "column", label: "Column", type: "column" },
    { name: "offset", label: "Offset (rows)", labelKey: "window_offset", type: "number", placeholder: "1", functions: ["lag", "lead"], helpKey: "window_offset_help" },
    { name: "window_size", label: "Window size (rows)", labelKey: "window_size_label", type: "number", placeholder: "3", functions: ["rolling_mean", "rolling_sum"], helpKey: "window_size_help" },
    { name: "order_by", label: "Order by (comma-separated)", type: "list" },
    { name: "partition_by", label: "Partition by (comma-separated, optional)", type: "list" },
    { name: "new_column", label: "New column name (optional)", type: "text" },
  ],
  sql: [{ name: "sql", label: "SELECT over __prev__", type: "textarea", placeholder: "SELECT * FROM __prev__ WHERE amount > 0" }],
};

export const STEP_OPS = Object.keys(STEP_FIELDS);
export { STEP_FIELDS };

export function parseList(v) {
  return (v || "").split(",").map((s) => s.trim()).filter(Boolean);
}
function parseKv(v) {
  const out = {};
  (v || "").split("\n").forEach((line) => {
    const [k, val] = line.split(":").map((s) => s.trim());
    if (k && val) out[k] = val;
  });
  return out;
}

export function buildParams(op, values) {
  const fields = STEP_FIELDS[op] || [];
  const params = {};
  for (const f of fields) {
    const raw = values[f.name];
    if (f.type === "group_columns") {
      params[f.name] = parseGroupColumns(raw);
      continue;
    }
    if (raw === undefined || raw === "") continue;
    if (f.type === "list") params[f.name] = parseList(raw);
    else if (f.type === "kv") params[f.name] = parseKv(raw);
    else if (f.type === "bool") params[f.name] = !!raw;
    else if (f.type === "number") params[f.name] = Number(raw);
    else if (["json", "aggregations", "join_keys"].includes(f.type)) {
      try {
        params[f.name] = JSON.parse(raw);
      } catch {
        throw new Error(w("{}: must be valid JSON", w(f.label)));
      }
    } else params[f.name] = raw;
  }
  return params;
}

/** Reverses `buildParams`: turns an already-built params object (as stored on
 * a recorded step) back into the string/bool form the fields above edit.
 * Used by the Lab pipeline editor to open an existing step for editing. */
export function paramsToValues(op, params) {
  const fields = STEP_FIELDS[op] || [];
  const values = {};
  for (const f of fields) {
    const raw = params?.[f.name];
    if (raw === undefined) continue;
    if (f.type === "list") values[f.name] = Array.isArray(raw) ? raw.join(", ") : raw;
    else if (f.type === "kv") values[f.name] = raw && typeof raw === "object" ? Object.entries(raw).map(([k, v]) => `${k}:${v}`).join("\n") : raw;
    else if (["json", "aggregations", "group_columns", "join_keys"].includes(f.type)) values[f.name] = JSON.stringify(raw);
    else values[f.name] = raw;
  }
  return values;
}

const ES = {
  "filter.expr": "Condición", "select.columns": "Columnas que se quedan", "drop.columns": "Columnas que se quitan", "rename.mapping": "Nombres, uno por línea (antes:ahora)",
  column: "Columna", "cast.to": "Pasa a", "cast.spanish_number": "Leer 1.234,56 como número", "cast.date_format": "Formato de la fecha", "fill_null.strategy": "Con", "fill_null.value": "Valor",
  "drop_duplicates.subset": "Columnas que cuentan (vacío: todas)", "derive.name": "Nombre", "derive.expr": "Fórmula", "split_column.delimiter": "Separador", "split_column.into": "Columnas nuevas, separadas por comas",
  "text.op": "Arreglo", new_column: "Columna nueva (vacío: la misma)", "replace.pattern": "Buscar", "replace.replacement": "Cambiar por", "replace.regex": "Es una expresión regular", "bin.bins": "Número de tramos",
  "date_parts.parts": "Partes, separadas por comas", "pivot.on": "Cada valor de", "pivot.value": "Con el dato de", "pivot.fn": "Cálculo", "pivot.group_by": "Una fila por", "unpivot.on": "Columnas que pasan a filas",
  "unpivot.name_col": "Columna con el nombre", "unpivot.value_col": "Columna con el valor", "union.other_dataset": "Tabla", "union.distinct": "Quitar repetidas", "sort.by": "Orden", "sample.n": "Filas", "sample.seed": "Semilla",
  "window.fn": "Cálculo", "window.order_by": "En el orden de", "window.partition_by": "Por separado para cada", "sql.sql": "SELECT sobre __prev__",
};
const ES_OPTIONS = { integer: "número entero", double: "número", decimal: "número exacto", varchar: "texto", date: "fecha", timestamp: "fecha y hora", boolean: "sí o no", value: "un valor", mean: "la media", median: "la mediana", mode: "el más repetido", forward: "el de la fila anterior",
  trim: "quitar espacios de los lados", upper: "mayúsculas", lower: "minúsculas", title: "inicial en mayúscula", strip_accents: "quitar acentos", collapse_spaces: "quitar espacios de más", sum: "suma", avg: "media", count: "número de filas", min: "mínimo", max: "máximo",
  lag: "valor de la fila anterior", lead: "valor de la fila siguiente", rolling_mean: "media móvil", rolling_sum: "suma móvil", row_number: "número de fila", rank: "puesto", left: "todas las de esta tabla", inner: "solo las que casan", right: "todas las de la otra", full: "todas" };
const EN_OPTIONS = { varchar: "text", double: "number", decimal: "exact number", mode: "most frequent", forward: "previous row" };
const COLUMN_LISTS = new Set(["select.columns", "drop.columns", "drop_duplicates.subset", "pivot.group_by", "unpivot.on", "window.order_by", "window.partition_by"]);
const opOf = new WeakMap(Object.entries(STEP_FIELDS).flatMap(([op, fields]) => fields.map((f) => [f, op])));
export const fieldLabel = (f, lang, t) => (f.labelKey ? t(f.labelKey) : (lang === "es" && (ES[`${opOf.get(f)}.${f.name}`] || ES[f.name])) || f.label);
export const optionLabel = (o, lang) => (lang === "es" ? ES_OPTIONS : EN_OPTIONS)[o] || String(o).replaceAll("_", " ");

/** The op-specific field grid shared by the dataset Recipe's step toolbar and
 * the Lab pipeline node editor, so both edit the exact same step shapes. */
export function StepFieldsGrid({ fields, values, setField, columnNames, datasets = [], t }) {
  const id = useId();
  const lang = useApp()?.lang || "en";
  const rightColumnNames = (datasets.find((item) => item.name === values.other_dataset)?.columns || []).map((column) => column.name);
  return (
    <div className="ng-fields">
      {fields.filter((f) => !f.functions || f.functions.includes(values.fn)).map((f) => f.type === "group_columns" ? (
        <GroupColumnsField key={f.name} value={values[f.name]} columnNames={columnNames} onChange={(value) => setField(f.name, value)} t={t} />
      ) : f.type === "aggregations" ? (
        <AggregationFields key={f.name} value={values[f.name]} columnNames={columnNames} onChange={(value) => setField(f.name, value)} t={t} />
      ) : COLUMN_LISTS.has(`${opOf.get(f)}.${f.name}`) ? (
        <ColumnList key={f.name} label={fieldLabel(f, lang, t)} selected={parseList(values[f.name])} columnNames={columnNames} onChange={(next) => setField(f.name, next.join(", "))} t={t} />
      ) : opOf.get(f) === "sort" ? (
        <SortField key={f.name} label={fieldLabel(f, lang, t)} value={values[f.name]} columnNames={columnNames} onChange={(value) => setField(f.name, value)} t={t} />
      ) : f.type === "join_keys" ? (
        <JoinKeyPairs key={f.name} value={values[f.name]} columnNames={columnNames} rightColumnNames={rightColumnNames} onChange={(value) => setField(f.name, value)} t={t} />
      ) : (
        <div key={f.name} className={f.type === "textarea" || f.type === "json" || f.type === "kv" ? "md:col-span-2" : ""}>
          <label className="label" htmlFor={`${id}-${f.name}`}>{fieldLabel(f, lang, t)}</label>
          {f.type === "dataset" ? (
            <select id={`${id}-${f.name}`} className="field" value={values[f.name] ?? ""} onChange={(event) => setField(f.name, event.target.value)}>
              <option value="">—</option>
              {[...new Set([...datasets.map((item) => item.name), ...(values[f.name] ? [values[f.name]] : [])])].map((name) => <option key={name} value={name}>{name}</option>)}
            </select>
          ) : f.type === "select" ? (
            <select id={`${id}-${f.name}`} className="field" value={values[f.name] ?? ""} onChange={(e) => setField(f.name, e.target.value)}>
              <option value="">{f.emptyLabelKey ? t(f.emptyLabelKey) : "—"}</option>
              {f.options.map((o) => (
                <option key={o} value={o}>{optionLabel(o, lang)}</option>
              ))}
            </select>
          ) : f.type === "column" ? (
            <select id={`${id}-${f.name}`} className="field" value={values[f.name] ?? ""} onChange={(e) => setField(f.name, e.target.value)}>
              <option value="">—</option>
              {columnNames.map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
          ) : f.type === "bool" ? (
            <input id={`${id}-${f.name}`} type="checkbox" checked={!!values[f.name]} onChange={(e) => setField(f.name, e.target.checked)} />
          ) : f.type === "textarea" || f.type === "json" || f.type === "kv" ? (
            <textarea id={`${id}-${f.name}`} className="field" rows={3} placeholder={f.placeholder} value={values[f.name] ?? ""}
                      aria-describedby={f.helpKey ? `${id}-${f.name}-help` : undefined}
                      onChange={(e) => setField(f.name, e.target.value)} />
          ) : (
            <input id={`${id}-${f.name}`} className="field" type={f.type === "number" ? "number" : "text"} placeholder={f.placeholder}
                   aria-describedby={f.helpKey ? `${id}-${f.name}-help` : undefined}
                   value={values[f.name] ?? f.default ?? ""} onChange={(e) => setField(f.name, e.target.value)} />
          )}
          {f.helpKey && <p id={`${id}-${f.name}-help`} className="help mt-1">{t(f.helpKey)}</p>}
        </div>
      ))}
    </div>
  );
}
