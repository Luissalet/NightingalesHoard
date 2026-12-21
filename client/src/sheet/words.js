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

/** Names of functions worth suggesting in a formula, with what they give. */
export const FUNCTIONS = [
  ["round(x, 2)", "redondea", "rounds"], ["abs(x)", "sin signo", "absolute value"], ["ceil(x)", "hacia arriba", "rounds up"], ["floor(x)", "hacia abajo", "rounds down"],
  ["coalesce(x, 0)", "el primero que no esté vacío", "first that is not empty"], ["CASE WHEN x THEN 'a' ELSE 'b' END", "según una condición", "by a condition"],
  ["upper(x)", "en mayúsculas", "upper case"], ["lower(x)", "en minúsculas", "lower case"], ["trim(x)", "sin espacios alrededor", "without spaces around"],
  ["concat(x, ' ', y)", "une textos", "joins texts"], ["length(x)", "número de letras", "number of letters"], ["left(x, 3)", "las primeras letras", "first letters"],
  ["replace(x, 'a', 'b')", "cambia un texto por otro", "replaces a text"], ["year(x)", "año", "year"], ["month(x)", "mes", "month"], ["day(x)", "día", "day"],
  ["date_diff('day', x, y)", "días entre dos fechas", "days between two dates"], ["strftime(x, '%d/%m/%Y')", "fecha como texto", "date as text"],
  ["sum(x) OVER (PARTITION BY y)", "total de su grupo", "total of its group"], ["row_number() OVER (ORDER BY x)", "número de orden", "position"], ["x / sum(x) OVER ()", "parte del total", "share of the total"],
];
export const quoted = (name) => (/^[a-z_][a-z0-9_]*$/i.test(name) ? name : `"${name.replaceAll('"', '""')}"`);
