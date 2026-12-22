import React, { useEffect, useRef, useState } from "react";
import { familyTarget } from "../components/FamilyArrival.jsx";
import { api } from "../api.js";
import { useApp } from "../App.jsx";
import LinkedText from "../components/LinkedText.jsx";
import { displaySource, formatNumber } from "../format.js";
import { useCopilotRefresh } from "../copilot-hooks.js";
import { w } from "../words.js";

const KINDS = ["file", "folder", "url", "paste", "hoard"];
const NAMES = { csv: "CSV", tsv: "TSV", txt: ["Texto", "Text"], parquet: "Parquet", json: "JSON", ndjson: "JSON", jsonl: "JSON", xlsx: "Excel", xls: "Excel", xlsm: "Excel", sqlite: "SQLite", db: "SQLite", folder: ["Carpeta", "Folder"],
  paste_csv: ["Pegado", "Pasted"], paste_json: ["Pegado", "Pasted"], url_csv: ["Dirección web", "Web address"], url_json: ["Dirección web", "Web address"], hoard: ["Otra app", "Another app"], table: ["Tabla de otra app", "Table of another app"], family_revision: ["Otra app", "Another app"] };

/** Where data comes in, and what every table was read from. */
export default function SourcesPage() {
  const { t, act, lang, datasets, notify } = useApp();
  const es = lang === "es";
  const [sources, setSources] = useState(null);
  const [received, setReceived] = useState([]);
  const [kind, setKind] = useState("file");
  const [form, setForm] = useState({ path: "", name: "", url: "", text: "", glob: "*.csv", fmt: "csv", options: "", preset: "", app: "", tool: "", args: "", list: "" });
  const [busy, setBusy] = useState(false);
  const [presets, setPresets] = useState([]);
  const [over, setOver] = useState(false);
  const picker = useRef(null);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });

  const load = async () => {
    const [got, revisions] = await Promise.all([api.sources(), api.receivedRevisions().catch(() => null)]);
    setSources(got.sources);
    if (revisions) setReceived(revisions.receipts);
  };
  useEffect(() => { load().catch(() => setSources([])); }, []);
  useCopilotRefresh(() => load().catch(() => {})); // the agent may have ingested a source
  useEffect(() => { api.hoardPresets(lang).then((r) => setPresets(r.presets || [])).catch(() => setPresets([])); }, [lang]);

  const opened = async (work) => {
    setBusy(true);
    try {
      const got = await act(work);
      const first = got.datasets?.[0] || got;
      await load();
      setForm((f) => ({ ...f, path: "", name: "", url: "", text: "", preset: "" }));
      notify(`${first.name}, ${formatNumber(first.row_count, lang)} ${es ? "filas" : "rows"}${got.truncated ? (es ? ", solo una parte" : ", only a part") : ""}`);
      if (first.name) location.hash = `#/datasets/${encodeURIComponent(first.name)}`;
    } catch { /* the notice says why; the form keeps what was typed */ } finally { setBusy(false); }
  };
  const readJson = (text, what) => { if (!text.trim()) return undefined; try { return JSON.parse(text); } catch { throw new Error(es ? `${what}: no es un JSON válido` : `${what}: not valid JSON`); } };
  const submit = (event) => {
    event.preventDefault();
    opened(async () => {
      const body = { kind, name: form.name.trim() || undefined, options: readJson(form.options, es ? "Opciones" : "Options") || {} };
      if (kind === "hoard") {
        if (form.preset) body.preset = form.preset;
        else Object.assign(body, { app: form.app.trim(), tool: form.tool.trim(), args: readJson(form.args, es ? "Argumentos" : "Arguments"), list_path: form.list.trim() || undefined });
      }
      if (kind === "file" || kind === "folder") body.path = form.path;
      if (kind === "folder") body.glob = form.glob;
      if (kind === "url") Object.assign(body, { url: form.url, fmt: form.fmt });
      if (kind === "paste") Object.assign(body, { text: form.text, fmt: form.fmt });
      return api.ingest(body);
    });
  };
  const send = (files) => { const file = files?.[0]; if (file) opened(() => api.sourceUpload(file, form.name.trim())); };
  const line = (id, label, input) => <label className="ng-line" htmlFor={id}><span>{label}</span>{input}</label>;
  const kindName = (k) => { const n = NAMES[k] || k; return Array.isArray(n) ? n[es ? 0 : 1] : n; };

  return (
    <div className="ng-sources" data-over={over || undefined} onDragOver={(e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setOver(true); } }} onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOver(false); }}
      onDrop={(e) => { if (!e.dataTransfer.files.length) return; e.preventDefault(); setOver(false); send(e.dataTransfer.files); }}>
      <form onSubmit={submit} className="ng-in" data-testid="ingest-form">
        <div className="h-tabs" role="tablist" aria-label={t("sources_kind")}>
          {KINDS.map((k) => <button key={k} type="button" role="tab" aria-selected={kind === k} onClick={() => setKind(k)}>{t(`sources_${k}`)}</button>)}
        </div>
        {kind === "file" && <>
          <div className="ng-drop"><button type="button" className="h-btn h-btn-1" disabled={busy} onClick={() => picker.current.click()}>{es ? "Elegir archivo" : "Choose file"}</button><span>{es ? "o suéltalo aquí" : "or drop it here"}</span>
            <input ref={picker} type="file" hidden accept=".csv,.tsv,.txt,.xlsx,.xlsm,.xls,.parquet,.json,.ndjson,.jsonl,.sqlite,.db" onChange={(e) => { send(e.target.files); e.target.value = ""; }} data-testid="source-file" /></div>
          {line("src-path", t("sources_path"), <input id="src-path" className="field" value={form.path} onChange={set("path")} placeholder={es ? "D:\\datos\\gastos.xlsx" : "D:\\data\\expenses.xlsx"} />)}
        </>}
        {kind === "folder" && <>{line("src-path", t("sources_path"), <input id="src-path" className="field" value={form.path} onChange={set("path")} required />)}{line("src-glob", es ? "Archivos" : "Files", <input id="src-glob" className="field" value={form.glob} onChange={set("glob")} placeholder="*.csv" />)}</>}
        {kind === "url" && line("src-url", t("sources_url"), <input id="src-url" className="field" type="url" value={form.url} onChange={set("url")} placeholder="https://…/datos.csv" required />)}
        {kind === "paste" && <textarea id="src-text" className="field mono" aria-label={t("sources_paste")} rows={8} value={form.text} onChange={set("text")} placeholder={es ? "fecha,importe\n2026-12-01,42" : "date,amount\n2026-12-01,42"} required spellCheck={false} />}
        {(kind === "url" || kind === "paste") && line("src-fmt", es ? "Formato" : "Format", <select id="src-fmt" className="field" value={form.fmt} onChange={set("fmt")}><option value="csv">CSV</option><option value="json">JSON</option></select>)}
        {kind === "hoard" && <div className="ng-fields" data-testid="hoard-source" style={{ gridTemplateColumns: "1fr" }}>
          <div role="radiogroup" aria-label={t("sources_hoard_preset")}>
            {presets.map((p) => <label key={p.id} className="ng-choice" title={p.description}><input type="radio" name="hoard-preset" value={p.id} checked={form.preset === p.id} onChange={set("preset")} /><span className="h-crece">{p.title}</span><small>{p.app}{p.verified ? "" : `, ${t("sources_hoard_unverified").toLowerCase()}`}</small></label>)}
            <label className="ng-choice"><input type="radio" name="hoard-preset" value="" checked={form.preset === ""} onChange={set("preset")} /><span className="h-crece">{t("sources_hoard_custom")}</span></label>
          </div>
          {form.preset === "" && <>
            {line("src-hoard-app", t("sources_hoard_app"), <input id="src-hoard-app" className="field" value={form.app} onChange={set("app")} placeholder="ledger" required />)}
            {line("src-hoard-tool", t("sources_hoard_tool"), <input id="src-hoard-tool" className="field" value={form.tool} onChange={set("tool")} placeholder="list_entries" required />)}
            {line("src-hoard-args", t("sources_hoard_args"), <input id="src-hoard-args" className="field mono" value={form.args} onChange={set("args")} placeholder='{"limit": 200}' />)}
            {line("src-hoard-list", t("sources_hoard_list_path"), <input id="src-hoard-list" className="field" value={form.list} onChange={set("list")} placeholder={es ? "se detecta sola" : "found by itself"} />)}
          </>}
        </div>}
        {line("src-name", t("sources_name"), <input id="src-name" className="field" value={form.name} onChange={set("name")} placeholder={es ? "el de la fuente" : "the source's"} />)}
        <details><summary>{es ? "Opciones de lectura" : "Reading options"}</summary><textarea className="field mono" aria-label={es ? "Opciones de lectura" : "Reading options"} rows={3} value={form.options} onChange={set("options")} placeholder='{"delimiter": ";", "encoding": "latin-1"}' spellCheck={false} /></details>
        <div className="h-pie"><button type="submit" className={`h-btn${kind === "file" ? "" : " h-btn-1"}`} disabled={busy || (kind === "file" && !form.path)} data-testid="ingest-submit">{busy ? t("common_loading") : t("sources_ingest")}</button></div>
      </form>

      <section className="ng-out">
        {received.length > 0 && <>
          <h2>{es ? "Revisiones recibidas" : "Received revisions"}</h2>
          {received.map(({ request_id, details, result }) => (
            <div className="row" key={request_id}><a className="btn-link" href={`#/open?${new URLSearchParams({ uri: result.uri, locator: result.locator || "" })}`}>{details.dataset}</a>
              <span className="help">v{details.version}, {formatNumber(details.row_count, lang)} {es ? "filas" : "rows"}</span><LinkedText lang={lang} text={details.source.uri} /></div>))}
        </>}
        {sources?.length === 0 && <p className="ng-empty">{t("sources_empty")}</p>}
        {sources?.length > 0 && <table className="h-tabla"><thead><tr><th>{es ? "Fuente" : "Source"}</th><th>{es ? "Sale de" : "From"}</th><th>{es ? "Tipo" : "Kind"}</th><th>{es ? "Leída" : "Read"}</th></tr></thead>
          <tbody>{[...sources].reverse().map((s) => {
            const mine = datasets.find((d) => d.source_id === s.id);
            return <tr key={s.id} {...familyTarget(s.id, s.name)}><td>{mine ? <a className="btn-link" href={`#/datasets/${encodeURIComponent(mine.name)}`}>{mine.name}</a> : <span className="help">{s.name}</span>}</td>
              <td title={s.path}>{s.path.startsWith("hoard://") ? <LinkedText lang={lang} text={s.path} /> : displaySource(s.path)}</td><td>{kindName(s.kind)}</td><td className="num">{when(s.last_refreshed_at || s.created_at, lang)}</td></tr>;
          })}</tbody></table>}
      </section>
    </div>
  );
}

export function when(iso, lang) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const today = new Date().toDateString() === date.toDateString();
  return new Intl.DateTimeFormat(lang === "es" ? "es-ES" : "en-GB", today ? { hour: "2-digit", minute: "2-digit" } : { weekday: "short", day: "numeric", month: "short", ...(date.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" }) }).format(date).replace(",", "");
}
