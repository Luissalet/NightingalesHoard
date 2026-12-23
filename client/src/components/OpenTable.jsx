// Open the table inside a thing of another app: the changes can go back to its place later.
import React, { useState } from "react";
import { api } from "../api.js";
import { useApp } from "../App.jsx";

export default function OpenTable() {
  const { lang, refreshDatasets } = useApp();
  const es = lang === "es";
  const [uri, setUri] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [opened, setOpened] = useState(null);

  async function open(path) {
    setBusy(true);
    setError(null);
    try {
      const out = await api.tableOpen(uri.trim(), path);
      await refreshDatasets();
      if (out.tables?.length > 1 && !path) setOpened(out);
      else window.location.hash = `#/datasets/${encodeURIComponent(out.name)}`;
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="panel flex min-w-0 flex-col gap-2" data-testid="open-table" onSubmit={(e) => { e.preventDefault(); setOpened(null); open(); }}>
      <div className="text-[13px] font-semibold">{es ? "Abrir una tabla de otra aplicación" : "Open a table from another app"}</div>
      <div className="flex flex-wrap items-end gap-2">
        <div className="min-w-0 grow">
          <label className="label" htmlFor="open-table-uri">{es ? "Dirección de la cosa" : "Address of the thing"}</label>
          <input id="open-table-uri" className="field" value={uri} onChange={(e) => setUri(e.target.value)} placeholder="hoard://…" required />
        </div>
        <button type="submit" className="btn btn-primary" disabled={busy || !uri.trim()} data-testid="open-table-go">{es ? "Abrir tabla" : "Open table"}</button>
      </div>
      {opened && (
        <div className="flex flex-wrap items-center gap-2">
          <a className="btn btn-sm" href={`#/datasets/${encodeURIComponent(opened.name)}`}>{opened.name}</a>
          <span className="help">{es ? "Otras tablas:" : "Other tables:"}</span>
          {opened.tables.filter((table) => table.path !== opened.link?.path).map((table) => (
            <button key={table.path} type="button" className="btn btn-sm" disabled={busy} onClick={() => open(table.path)}>{table.path} ({table.rows})</button>
          ))}
        </div>
      )}
      {error && <p role="alert" className="help break-words" style={{ color: "var(--danger-ink)" }}>{error}</p>}
    </form>
  );
}
