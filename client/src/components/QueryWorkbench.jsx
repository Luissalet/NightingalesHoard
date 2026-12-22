import React, { useState } from "react";
import { api } from "../api.js";
import DataGrid from "./DataGrid.jsx";

export default function QueryWorkbench({ datasets, lang, sql, setSql, editorRef, onRun }) {
  const es = lang === "es";
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState(null);
  const current = outcome?.sql === sql ? outcome : null;
  const result = current?.result;

  async function run(event) {
    event.preventDefault();
    setBusy(true);
    setOutcome(null);
    try {
      const result = await api.query(sql, 200);
      setOutcome({ sql, result });
      onRun();
    } catch (error) {
      setOutcome({ sql, error: error.message });
      onRun();
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel flex min-w-0 flex-col gap-3" aria-labelledby="query-workbench-title">
      <h2 className="font-semibold" id="query-workbench-title">{es ? "Consultar datos con SQL" : "Query data with SQL"}</h2>
      <form className="flex flex-col gap-3" onSubmit={run} aria-busy={busy}>
        {datasets.length > 0 && (
          <label className="flex flex-col gap-1">
            <span>{es ? "Empezar con un conjunto" : "Start with a dataset"}</span>
            <select className="field max-w-sm" value="" disabled={busy} onChange={(event) => {
              const name = event.target.value.replaceAll('"', '""');
              setSql(`SELECT * FROM "${name}"`);
              editorRef.current.focus();
            }}>
              <option value="">{es ? "Elegir conjunto de datos" : "Choose a dataset"}</option>
              {datasets.map(({ name }) => <option key={name}>{name}</option>)}
            </select>
          </label>
        )}
        <label className="flex flex-col gap-1">
          <span>{es ? "Consulta SQL" : "SQL query"}</span>
          <textarea className="field mono min-w-0 resize-y" rows={5} value={sql} ref={editorRef}
            onChange={(event) => setSql(event.target.value)} placeholder="SELECT …" spellCheck={false} />
        </label>
        <div>
          <button type="submit" className="btn btn-primary" disabled={busy || !sql.trim()}>
            {busy ? (es ? "Ejecutando…" : "Running…") : (es ? "Ejecutar consulta" : "Run query")}
          </button>
        </div>
      </form>
      {busy && <p className="help" role="status">{es ? "Consultando los datos…" : "Querying the data…"}</p>}
      {current?.error && <p className="break-words" role="alert" style={{ color: "var(--danger-ink)" }}>{current.error}</p>}
      {result && (
        <>
          <p className="help" role="status">
            {result.row_count === 0
              ? (es ? "La consulta no ha devuelto filas." : "The query returned no rows.")
              : (es ? `Filas mostradas: ${result.row_count}` : `Rows shown: ${result.row_count}`)}
            {result.truncated && (es ? " · Hay más filas." : " · More rows are available.")}
          </p>
          {result.row_count > 0 && (
            <DataGrid key={result.log_id} columns={result.columns} rows={result.rows} lang={lang}
              height={Math.min(360, 38 + 30 * result.row_count)} />
          )}
        </>
      )}
    </section>
  );
}
