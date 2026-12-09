import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { useApp } from "../App.jsx";
import { EmptyState, Chip } from "../components/ui.jsx";
import QueryWorkbench from "../components/QueryWorkbench.jsx";
import { useCopilotActive, useCopilotRefresh } from "../copilot-hooks.js";

export default function LogPage() {
  const { t, lang, datasets } = useApp();
  const es = lang === "es";
  const [sql, setSql] = useState("");
  const editorRef = useRef(null);
  const latest = useRef(0);
  const [entries, setEntries] = useState([]);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [assistantOnly, setAssistantOnly] = useState(false);
  const [openId, setOpenId] = useState(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    const request = ++latest.current;
    setBusy(true);
    setError(null);
    try {
      const result = await api.log({ limit: 100, q: query, source: assistantOnly ? "agent" : undefined });
      if (request === latest.current) setEntries(result.entries);
    } catch (error) {
      if (request === latest.current) setError(error.message);
    } finally {
      if (request === latest.current) setBusy(false);
    }
  }, [assistantOnly, query]);

  useEffect(() => {
    load();
    return () => { latest.current++; };
  }, [load]);

  useCopilotActive("log-entry", openId);
  useCopilotRefresh(load);
  const detail = entries.find((entry) => entry.op_id === openId);
  const queryInput = detail?.op === "query" ? JSON.parse(detail.input_json ?? "{}") : {};
  // Before complete SQL was logged, an entry of exactly 500 characters could be a truncated query.
  const reuseSql = queryInput.sql && (queryInput.limit !== undefined || queryInput.sql.length < 500)
    ? queryInput.sql : null;

  function submitSearch(event) {
    event.preventDefault();
    const next = search.trim();
    if (next === query) load();
    else setQuery(next);
  }

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <h1 className="text-lg font-semibold">{t("log_title")}</h1>
      <QueryWorkbench datasets={datasets} lang={lang} sql={sql} setSql={setSql} editorRef={editorRef} onRun={load} />

      <form className="flex flex-wrap items-center gap-3" onSubmit={submitSearch}>
        <input className="field max-w-sm sm:w-auto" aria-label={t("common_search")} placeholder={t("common_search")}
          value={search} onChange={(event) => setSearch(event.target.value)} />
        <button type="submit" className="btn btn-sm">{t("common_search")}</button>
        <label className="flex items-center gap-2 text-[13px]">
          <input type="checkbox" checked={assistantOnly} onChange={(event) => setAssistantOnly(event.target.checked)} />
          {t("log_assistant_only")}
        </label>
      </form>

      {busy && <p className="help" role="status">{es ? "Cargando el registro…" : "Loading the log…"}</p>}
      {error && (
        <div className="flex flex-wrap items-center gap-2" role="alert" style={{ color: "var(--danger-ink)" }}>
          {error}
          <button type="button" className="btn btn-sm" onClick={load}>{es ? "Reintentar" : "Retry"}</button>
        </div>
      )}
      {!error && !busy && entries.length === 0 && (
        <EmptyState>{query || assistantOnly ? (es ? "No hay operaciones que coincidan." : "No matching operations.") : t("log_empty")}</EmptyState>
      )}

      {entries.length > 0 && (
        <div className="panel-white min-w-0 divide-y" style={{ borderColor: "var(--line)" }} data-testid="log-entries">
          {entries.map((entry) => {
            const expanded = entry.op_id === openId;
            return (
              <div key={entry.op_id} className="min-w-0">
                <button type="button" className="row w-full flex-wrap text-left" aria-expanded={expanded}
                  onClick={() => setOpenId(expanded ? null : entry.op_id)}>
                  <span className="mono help">{entry.op_id}</span>
                  <Chip tone={entry.source === "agent" ? "accent" : undefined}>{entry.source}</Chip>
                  <span className="chip">{entry.op}</span>
                  <span className="min-w-0 break-all">{entry.dataset || ""}</span>
                  <Chip tone={entry.ok ? "ok" : "danger"}>{entry.ok ? (es ? "Correcta" : "Succeeded") : "Error"}</Chip>
                  <span className="help ml-auto shrink-0 num">{entry.elapsed_ms ? `${Math.round(entry.elapsed_ms)} ms` : ""}</span>
                </button>
                {expanded && (
                  <div className="min-w-0 p-3" style={{ background: "var(--soft)" }}>
                    <div className="mb-2 flex flex-wrap gap-2">
                      {reuseSql && (
                        <button type="button" className="btn btn-sm" onClick={() => {
                          setSql(reuseSql);
                          editorRef.current.focus();
                        }}>
                          {es ? "Cargar consulta en el editor" : "Load query into editor"}
                        </button>
                      )}
                      {entry.dataset && (
                        <a className="btn btn-sm" href={`#/datasets/${encodeURIComponent(entry.dataset)}`}>
                          {es ? "Abrir conjunto de datos" : "Open dataset"}
                        </a>
                      )}
                    </div>
                    <pre className="mono overflow-auto text-[11px]">{JSON.stringify(entry, null, 2)}</pre>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
