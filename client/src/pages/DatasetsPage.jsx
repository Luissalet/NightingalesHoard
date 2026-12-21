import React, { useEffect, useState } from "react";
import { familyTarget } from "../components/FamilyArrival.jsx";
import { api } from "../api.js";
import { useApp } from "../App.jsx";
import DataGrid from "../components/DataGrid.jsx";
import TablePage from "./TablePage.jsx";

export default function DatasetsPage({ param, route }) {
  const revision = route?.query.get("revision");
  if (revision) return <main className="h-centro"><div className="h-rueda ng-page"><DatasetRevision key={param + ":" + revision} name={param} revision={revision} /></div></main>;
  return <TablePage param={param} />;
}

function RevisionChanges({ name, revision, lang }) {
  const es = lang === "es";
  const [offset, setOffset] = useState(0);
  const [result, setResult] = useState(null);

  useEffect(() => {
    let current = true;
    api.datasetRevisionChanges(name, revision, offset).then(
      (value) => { if (current) setResult({ offset, value }); },
      (error) => { if (current) setResult({ offset, error: error.message }); },
    );
    return () => { current = false; };
  }, [name, revision, offset]);

  if (result?.offset !== offset) return <p role="status">{es ? "Comparando revisiones…" : "Comparing revisions…"}</p>;
  if (result.error) return <p role="alert">{result.error}</p>;
  const value = result.value;
  if (value.status !== "compared") return <p role="status">{value.status === "row_key_changed"
    ? (es ? "La clave de fila ha cambiado entre revisiones." : "The row key changed between revisions.")
    : (es ? "Todavía no hay una revisión anterior con clave de fila." : "There is no earlier revision with a row key yet.")}</p>;
  const labels = es ? { added: "Altas", removed: "Bajas", changed: "Cambios" }
    : { added: "Added", removed: "Removed", changed: "Changed" };

  return <section className="flex min-w-0 flex-col gap-3">
    <div className="flex flex-wrap items-center gap-2">
      <a className="btn-link" href={`#/datasets/${encodeURIComponent(name)}?revision=${value.before.id}`}>v{value.before.version}</a>
      <span className="help">{es ? "comparada con" : "compared with"} v{value.after.version} · {value.row_key}</span>
    </div>
    <p role="status">{Object.entries(labels).map(([key, label]) => `${label} ${value.counts[key]}`).join(" · ")}</p>
    {!!value.schema_changes.length && <div>
      <p className="font-semibold">{es ? "Cambios de columnas" : "Column changes"}</p>
      <ul className="help">{value.schema_changes.map((col) =>
        <li key={col.column}>{col.column}: {col.before ?? "—"} → {col.after ?? "—"}</li>)}</ul>
    </div>}
    {!value.rows.length && <p className="help">{es ? "No hay diferencias en las filas comparables." : "There are no differences in comparable rows."}</p>}
    {!!value.rows.length && <ul className="divide-y">
      {value.rows.map((row) => <li className="py-2 break-all" key={row.key}>
        <strong>{row.key}</strong> <span className="help">{labels[row.status]}</span>
        <dl>{row.cells.map((cell) => <React.Fragment key={cell.column}>
          <dt className="mt-1 text-[13px]">{cell.column}</dt>
          <dd className="text-[13px]">{cell.before ?? "—"} → {cell.after ?? "—"}</dd>
        </React.Fragment>)}</dl>
      </li>)}
    </ul>}
    <div className="flex flex-wrap gap-2">
      {offset > 0 && <button className="btn btn-sm" onClick={() => setOffset(Math.max(0, offset - 50))}>{es ? "Anterior" : "Previous"}</button>}
      {value.next_offset !== null && <button className="btn btn-sm" onClick={() => setOffset(value.next_offset)}>{es ? "Siguiente" : "Next"}</button>}
    </div>
  </section>;
}

function DatasetRevision({ name, revision }) {
  const { lang } = useApp();
  const es = lang === "es";
  const [result, setResult] = useState(null);
  const [comparing, setComparing] = useState(false);

  useEffect(() => {
    let current = true;
    api.datasetRevision(name, revision).then(
      (value) => { if (current) setResult({ value }); },
      (error) => { if (current) setResult({ error: error.message }); },
    );
    return () => { current = false; };
  }, [name, revision]);

  const preview = result?.value;
  return (
    <section className="panel flex min-w-0 flex-col gap-3" {...(preview ? familyTarget(name, name) : {})}>
      <div className="flex flex-wrap gap-2">
        <h1 className="font-semibold break-words">{name}</h1>
        <a className="btn btn-sm" href={`#/datasets/${encodeURIComponent(name)}`}>{es ? "Abrir versión actual" : "Open current version"}</a>
      </div>
      {!result && <p role="status">{es ? "Cargando revisión…" : "Loading revision…"}</p>}
      {result?.error && <p role="alert">{result.error}</p>}
      {preview && <>
        <p className="help">v{preview.version} · {preview.row_count_total} {es ? "filas" : "rows"}</p>
        <button type="button" className="btn btn-sm self-start" aria-expanded={comparing} onClick={() => setComparing(!comparing)}>
          {comparing ? (es ? "Volver a las filas" : "Back to rows") : (es ? "Comparar con la anterior" : "Compare with previous")}
        </button>
        {comparing ? <RevisionChanges name={name} revision={revision} lang={lang} />
          : <DataGrid rows={preview.rows} columns={preview.columns} lang={lang} />}
      </>}
    </section>
  );
}
