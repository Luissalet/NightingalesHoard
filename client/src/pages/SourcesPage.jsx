import React, { useEffect, useState } from "react";
import { familyTarget } from "../components/FamilyArrival.jsx";
import { api } from "../api.js";
import { useApp } from "../App.jsx";
import { EmptyState } from "../components/ui.jsx";
import LinkedText from "../components/LinkedText.jsx";
import { displaySource } from "../format.js";
import { useCopilotRefresh } from "../copilot-hooks.js";
import OpenTable from "../components/OpenTable.jsx";
import { w } from "../words.js";

const KINDS = ["file", "folder", "url", "paste", "hoard"];

export default function SourcesPage() {
  const { t, act, lang } = useApp();
  const [sources, setSources] = useState([]);
  const [received, setReceived] = useState([]);
  const [kind, setKind] = useState("file");
  const [path, setPath] = useState("");
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [text, setText] = useState("");
  const [glob, setGlob] = useState("*.csv");
  const [fmt, setFmt] = useState("csv");
  const [optionsRaw, setOptionsRaw] = useState("");
  const [busy, setBusy] = useState(false);
  const [presets, setPresets] = useState([]);
  const [preset, setPreset] = useState("");
  const [hoardApp, setHoardApp] = useState("");
  const [hoardTool, setHoardTool] = useState("");
  const [hoardArgs, setHoardArgs] = useState("");
  const [listPath, setListPath] = useState("");
  const [imported, setImported] = useState(null);

  const load = async () => {
    const [{ sources }, revisions] = await Promise.all([
      api.sources(),
      api.receivedRevisions().catch(() => null),
    ]);
    setSources(sources);
    if (revisions) setReceived(revisions.receipts);
  };
  useEffect(() => {
    load();
  }, []);
  useCopilotRefresh(() => load().catch(() => {})); // the agent may have ingested a source
  useEffect(() => {
    api.hoardPresets(lang).then((r) => setPresets(r.presets || [])).catch(() => setPresets([]));
  }, [lang]);

  const submit = async (e) => {
    e.preventDefault();
    let options = {};
    if (optionsRaw.trim()) {
      try {
        options = JSON.parse(optionsRaw);
      } catch {
        act(() => Promise.reject(new Error(w("Options must be valid JSON"))));
        return;
      }
    }
    const body = { kind, name: name || undefined, options };
    if (kind === "hoard") {
      if (preset) body.preset = preset;
      else {
        body.app = hoardApp.trim();
        body.tool = hoardTool.trim();
        if (hoardArgs.trim()) {
          try {
            body.args = JSON.parse(hoardArgs);
          } catch {
            act(() => Promise.reject(new Error(w("Arguments must be valid JSON"))));
            return;
          }
        }
        if (listPath.trim()) body.list_path = listPath.trim();
      }
    }
    if (kind === "file" || kind === "folder") body.path = path;
    if (kind === "folder") body.glob = glob;
    if (kind === "url") {
      body.url = url;
      body.fmt = fmt;
    }
    if (kind === "paste") {
      body.text = text;
      body.fmt = fmt;
    }
    setBusy(true);
    setImported(null);
    try {
      const result = await act(() => api.ingest(body), lang === "es" ? "Datos importados" : "Data imported");
      setImported(result);
      setPath("");
      setName("");
      setUrl("");
      setText("");
      setPreset("");
      await load();
    } catch {
      /* the toast already shows the reason; the form keeps what was typed */
    } finally {
      setBusy(false);
    }
  };

  // A file let go anywhere on this page is kept in the data folder and read like any other source.
  const [over, setOver] = useState(false);
  const carries = (e) => e.dataTransfer.types.includes("Files");
  const dropped = async (e) => {
    if (!carries(e)) return;
    e.preventDefault();
    setOver(false);
    const file = e.dataTransfer.files[0];
    if (!file || busy) return;
    setBusy(true);
    setImported(null);
    try {
      const result = await act(() => api.sourceUpload(file, name.trim()), lang === "es" ? "Datos importados" : "Data imported");
      setImported(result.datasets?.[0] || result);
      setName("");
      await load();
    } catch {
      /* the toast already shows the reason */
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-6" style={over ? { outline: "1px dashed var(--hoard-accent)", outlineOffset: 6 } : undefined}
         onDragOver={(e) => { if (carries(e)) { e.preventDefault(); setOver(true); } }}
         onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOver(false); }} onDrop={dropped}>
      <div>
        <h1 className="text-lg font-semibold">{t("sources_title")}</h1>
        <p className="help mt-1">{w("CSV/TSV (incl. Spanish formats), XLSX/XLS, Parquet, JSON/NDJSON, SQLite, a folder glob, a URL, or pasted text.")}</p>
      </div>

      <form onSubmit={submit} className="panel flex flex-col gap-3" data-testid="ingest-form">
        <div className="seg" role="tablist" aria-label={t("sources_kind")}>
          {KINDS.map((k) => (
            <button key={k} type="button" aria-pressed={kind === k} onClick={() => setKind(k)}>
              {t(`sources_${k}`)}
            </button>
          ))}
        </div>

        {(kind === "file" || kind === "folder") && (
          <div>
            <label className="label" htmlFor="src-path">{t("sources_path")}</label>
            <input id="src-path" className="field" value={path} onChange={(e) => setPath(e.target.value)}
                   placeholder="/absolute/path/to/file-or-folder" required />
          </div>
        )}
        {kind === "folder" && (
          <div>
            <label className="label" htmlFor="src-glob">{w("Glob pattern")}</label>
            <input id="src-glob" className="field" value={glob} onChange={(e) => setGlob(e.target.value)} placeholder="*.csv" />
          </div>
        )}
        {kind === "url" && (
          <div>
            <label className="label" htmlFor="src-url">{t("sources_url")}</label>
            <input id="src-url" className="field" value={url} onChange={(e) => setUrl(e.target.value)}
                   placeholder="https://example.com/data.csv" required />
          </div>
        )}
        {kind === "paste" && (
          <div>
            <label className="label" htmlFor="src-text">{t("sources_paste")}</label>
            <textarea id="src-text" className="field" rows={6} value={text} onChange={(e) => setText(e.target.value)}
                      placeholder="a,b\n1,2" required />
          </div>
        )}
        {(kind === "url" || kind === "paste") && (
          <div>
            <label className="label" htmlFor="src-fmt">Format</label>
            <select id="src-fmt" className="field" value={fmt} onChange={(e) => setFmt(e.target.value)}>
              <option value="csv">CSV</option>
              <option value="json">JSON</option>
            </select>
          </div>
        )}
        {kind === "hoard" && (
          <div className="flex flex-col gap-3" data-testid="hoard-source">
            <p className="help">{t("sources_hoard_help")}</p>
            <div role="radiogroup" aria-label={t("sources_hoard_preset")} className="flex flex-col gap-2">
              {presets.map((p) => (
                <label key={p.id} className="row" style={{ cursor: "pointer", alignItems: "flex-start" }}>
                  <input type="radio" name="hoard-preset" value={p.id} checked={preset === p.id}
                         onChange={() => setPreset(p.id)} />
                  <span className="flex flex-col">
                    <span className="font-medium">
                      {p.title} <span className="chip">{p.app}.{p.tool}</span>
                      {!p.verified && <span className="chip">{t("sources_hoard_unverified")}</span>}
                    </span>
                    <span className="help">{p.description}</span>
                  </span>
                </label>
              ))}
              <label className="row" style={{ cursor: "pointer" }}>
                <input type="radio" name="hoard-preset" value="" checked={preset === ""} onChange={() => setPreset("")} />
                <span className="font-medium">{t("sources_hoard_custom")}</span>
              </label>
            </div>
            {preset === "" && (
              <div className="flex flex-col gap-3">
                <div>
                  <label className="label" htmlFor="src-hoard-app">{t("sources_hoard_app")}</label>
                  <input id="src-hoard-app" className="field" value={hoardApp} onChange={(e) => setHoardApp(e.target.value)}
                         placeholder="ledger" required />
                </div>
                <div>
                  <label className="label" htmlFor="src-hoard-tool">{t("sources_hoard_tool")}</label>
                  <input id="src-hoard-tool" className="field" value={hoardTool} onChange={(e) => setHoardTool(e.target.value)}
                         placeholder="list_entries" required />
                </div>
                <div>
                  <label className="label" htmlFor="src-hoard-args">{t("sources_hoard_args")}</label>
                  <textarea id="src-hoard-args" className="field" rows={2} value={hoardArgs} onChange={(e) => setHoardArgs(e.target.value)}
                            placeholder='{"limit": 200}' />
                </div>
                <div>
                  <label className="label" htmlFor="src-hoard-list">{t("sources_hoard_list_path")}</label>
                  <input id="src-hoard-list" className="field" value={listPath} onChange={(e) => setListPath(e.target.value)}
                         placeholder="items" />
                  <p className="help mt-1">{lang === "es"
                    ? "Déjalo en blanco para detectar la tabla y los nombres de sus columnas."
                    : "Leave blank to detect the table and its column names."}</p>
                </div>
              </div>
            )}
            <p className="help">{t("sources_hoard_rerun")}</p>
          </div>
        )}
        <div>
          <label className="label" htmlFor="src-name">{t("sources_name")}</label>
          <input id="src-name" className="field" value={name} onChange={(e) => setName(e.target.value)} placeholder={w("(derived from source if empty)")} />
        </div>
        <details>
          <summary className="help cursor-pointer">{w("Advanced options (JSON)")}</summary>
          <textarea className="field mt-2" rows={3} value={optionsRaw} onChange={(e) => setOptionsRaw(e.target.value)}
                    placeholder='{"delimiter": ";", "encoding": "latin-1"}' />
        </details>
        <div>
          <button type="submit" className="btn btn-primary" disabled={busy} data-testid="ingest-submit">
            {busy ? t("common_loading") : t("sources_ingest")}
          </button>
        </div>
      </form>

      <OpenTable />

      {received.length > 0 && (
        <section className="panel flex min-w-0 flex-col gap-2">
          <h2 className="font-semibold">{lang === "es" ? "Revisiones recibidas" : "Received revisions"}</h2>
          {received.map(({ request_id, details, result }) => (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 break-words" key={request_id}>
              <a className="btn-link" href={`#/open?${new URLSearchParams({ uri: result.uri, locator: result.locator || "" })}`}>{details.dataset}</a>
              <span className="help">v{details.version} · {details.row_count} {lang === "es" ? "filas" : "rows"}</span>
              <LinkedText lang={lang} text={details.source.uri} />
            </div>
          ))}
        </section>
      )}

      {imported?.name && (
        <div className="panel flex flex-wrap items-center gap-2" role="status">
          <a className="btn btn-sm" href={`#/datasets/${encodeURIComponent(imported.name)}`}>
            {lang === "es" ? "Abrir conjunto de datos" : "Open dataset"}
          </a>
          {imported.provenance?.uri && <LinkedText text={imported.provenance.uri} lang={lang} />}
          {imported.truncated && <span className="help">{lang === "es" ? "Se ha importado una parte de la tabla." : "Part of the table was imported."}</span>}
        </div>
      )}

      <div>
        <h2 className="mb-2 text-[13px] font-semibold uppercase tracking-wide" style={{ color: "var(--supporting-ink)" }}>
          {t("sources_title")}
        </h2>
        {sources.length === 0 ? (
          <EmptyState>{t("sources_empty")}</EmptyState>
        ) : (
          <div className="panel-white divide-y" style={{ borderColor: "var(--line)" }}>
            {sources.map((s) => (
              <div className="row min-w-0 flex-wrap" key={s.id} {...familyTarget(s.id, s.name)}>
                <span className="chip">{s.kind}</span>
                <span className="font-medium break-all">{s.name}</span>
                <span className="help truncate" title={s.path}>{displaySource(s.path)}</span>
                {s.last_refreshed_at && <span className="help ml-auto shrink-0">refreshed {s.last_refreshed_at}</span>}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
