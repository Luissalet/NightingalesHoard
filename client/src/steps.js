/** What each step is called and does, in the person's words. The server has the same in `recipes.sentence`. */
const NAMES = {
  es: { filter: "Filtrar filas", select: "Dejar columnas", drop: "Quitar columnas", rename: "Cambiar nombres", cast: "Cambiar de tipo", fill_null: "Rellenar huecos", drop_duplicates: "Quitar repetidas",
    derive: "Fórmula", split_column: "Partir columna", text: "Arreglar texto", replace: "Buscar y cambiar", bin: "Hacer tramos", date_parts: "Partes de la fecha", group: "Agrupar", pivot: "Pasar a columnas",
    unpivot: "Pasar a filas", join: "Cruzar con otra tabla", union: "Añadir otra tabla debajo", sort: "Ordenar", sample: "Tomar una muestra", window: "Cálculo por ventana", sql: "SQL", edit: "A mano", ingest: "Datos de partida" },
  en: { filter: "Filter rows", select: "Keep columns", drop: "Drop columns", rename: "Rename", cast: "Change type", fill_null: "Fill gaps", drop_duplicates: "Drop repeated rows", derive: "Formula", split_column: "Split column",
    text: "Clean text", replace: "Find and replace", bin: "Make bins", date_parts: "Date parts", group: "Group", pivot: "Pivot", unpivot: "Unpivot", join: "Join another table", union: "Append another table", sort: "Sort",
    sample: "Take a sample", window: "Window calculation", sql: "SQL", edit: "By hand", ingest: "Starting data" },
};
export const stepName = (op, lang) => NAMES[lang === "es" ? "es" : "en"][op] || op.replaceAll("_", " ");
/** The steps offered, by what they touch. */
export const STEP_GROUPS = [
  { es: "Columnas", en: "Columns", ops: ["derive", "cast", "text", "replace", "fill_null", "split_column", "date_parts", "bin", "window", "rename", "select", "drop"] },
  { es: "Filas", en: "Rows", ops: ["filter", "drop_duplicates", "sort", "sample"] },
  { es: "Forma", en: "Shape", ops: ["group", "pivot", "unpivot", "join", "union", "sql"] },
];

const list = (v) => (Array.isArray(v) ? v : []).map((x) => (typeof x === "object" && x ? x.column : x)).join(", ");
const FN = { sum: "suma", avg: "media", min: "mínimo", max: "máximo", count: "número", count_distinct: "distintos", median: "mediana", stddev: "desviación" };
/** The detail of a step: the formula, the condition, the columns. */
export function stepDetail(op, p, lang) {
  const es = lang === "es";
  switch (op) {
    case "filter": return p.expr;
    case "derive": return `${p.name} = ${p.expr}`;
    case "select": case "drop": return list(p.columns);
    case "rename": return Object.entries(p.mapping || {}).map(([a, b]) => `${a} → ${b}`).join(", ");
    case "cast": return `${p.column}, ${p.to}`;
    case "fill_null": return `${p.column}${p.strategy && p.strategy !== "value" ? `, ${p.strategy}` : `, ${p.value}`}`;
    case "drop_duplicates": return p.subset?.length ? list(p.subset) : es ? "toda la fila" : "whole row";
    case "split_column": return `${p.column} → ${list(p.into)}`;
    case "text": return `${p.column}, ${p.op}`;
    case "replace": return `${p.column}: ${p.pattern} → ${p.replacement || (es ? "nada" : "nothing")}`;
    case "bin": case "date_parts": return `${p.column}${p.parts ? `, ${list(p.parts)}` : ""}`;
    case "group": return `${list(p.group_by)}: ${(p.aggregations || []).map((a) => `${(es ? FN[a.fn || "sum"] : a.fn) || a.fn} ${a.column || ""}`.trim()).join(", ")}`;
    case "pivot": return `${p.on}, ${p.value}`;
    case "unpivot": return list(p.on);
    case "join": case "union": return p.other_dataset;
    case "sort": return (p.by || []).map((b) => (typeof b === "string" ? b : `${b.column}${b.desc ? " ↓" : ""}`)).join(", ");
    case "sample": return p.n ? `${p.n}` : `${p.frac}`;
    case "window": return `${p.fn} ${p.column || ""}`;
    case "sql": return p.sql;
    case "edit": {
      const n = (p.cells || []).length, i = (p.insert || []).length, d = (p.delete || []).length;
      return [n && `${n} ${es ? (n === 1 ? "celda" : "celdas") : n === 1 ? "cell" : "cells"}`, i && `${i} ${es ? (i === 1 ? "fila nueva" : "filas nuevas") : "new"}`, d && `${d} ${es ? (d === 1 ? "fila fuera" : "filas fuera") : "out"}`].filter(Boolean).join(", ");
    }
    default: return "";
  }
}

/** The Spanish of the fields of a step, by step and field, and of their options. */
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
export const fieldLabel = (op, field, lang) => (lang === "es" && (ES[`${op}.${field.name}`] || ES[field.name])) || field.label;
export const optionLabel = (option, lang) => (lang === "es" ? ES_OPTIONS : EN_OPTIONS)[option] || String(option).replaceAll("_", " ");
