import React, { useEffect, useRef, useState } from "react";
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
  const [entries, setEntries] = useState([]);
  const [q, setQ] = useState("");
  const [assistantOnly, setAssistantOnly] = useState(false);
  const [openId, setOpenId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [error, setError] = useState(null);

  const load = async () => {
    try {
      const params = { limit: 100 };
      if (q) params.q = q;
      if (assistantOnly) params.source = "agent";
      const r = await api.log(params);
      setEntries(r.entries);
      setError(null);
    } catch (e) {
      setError(e.message);
    }
  };
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assistantOnly]);

  useCopilotActive("log-entry", openId);
  useCopilotRefresh(load); // new agent operations land in the log

  const openEntry = async (id) => {
    if (openId === id) {
      setOpenId(null);
      return;
    }
    setOpenId(id);
    setDetail(null);
    try {
      setDetail(await api.logGet(id));
    } catch (e) {
      setError(e.message);
    }
  };

  const queryInput = detail?.op === "query" ? JSON.parse(detail.input_json ?? "{}") : {};
  // Before complete SQL was logged, an entry of exactly 500 characters could be a truncated query.
  const reuseSql = queryInput.sql && (queryInput.limit !== undefined || queryInput.sql.length < 500)
    ? queryInput.sql : null;

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <h1 className="text-lg font-semibold">{t("log_title")}</h1>
      <QueryWorkbench datasets={datasets} lang={lang} sql={sql} setSql={setSql} editorRef={editorRef} onRun={load} />

      <div className="flex flex-wrap items-center gap-3">
        <input className="field" style={{ width: "auto", minWidth: 220 }} placeholder={t("common_search")} value={q}
               onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === "Enter" && load()} />
        <button type="button" className="btn btn-sm" onClick={load}>{t("common_search")}</button>
        <label className="flex items-center gap-2 text-[13px]">
          <input type="checkbox" checked={assistantOnly} onChange={(e) => setAssistantOnly(e.target.checked)} />
          {t("log_assistant_only")}
        </label>
      </div>

      {error && <div className="help" style={{ color: "var(--danger-ink)" }}>{error}</div>}

      {entries.length === 0 ? (
        <EmptyState>{t("log_empty")}</EmptyState>
      ) : (
        <div className="panel-white divide-y" style={{ borderColor: "var(--line)" }} data-testid="log-entries">
          {entries.map((e) => (
            <div key={e.op_id}>
              <div className="row cursor-pointer flex-wrap" onClick={() => openEntry(e.op_id)}>
                <span className="mono help">{e.op_id}</span>
                <Chip tone={e.source === "agent" ? "accent" : undefined}>{e.source}</Chip>
                <span className="chip">{e.op}</span>
                <span className="truncate">{e.dataset || ""}</span>
                <Chip tone={e.ok ? "ok" : "danger"}>{e.ok ? "ok" : "error"}</Chip>
                <span className="help ml-auto shrink-0 num">{e.elapsed_ms ? `${Math.round(e.elapsed_ms)} ms` : ""}</span>
              </div>
              {openId === e.op_id && detail?.op_id === e.op_id && (
                <div className="min-w-0 p-3" style={{ background: "var(--soft)" }}>
                  {reuseSql && (
                    <button type="button" className="btn btn-sm mb-2" onClick={() => {
                      setSql(reuseSql);
                      editorRef.current.focus();
                    }}>
                      {es ? "Cargar consulta en el editor" : "Load query into editor"}
                    </button>
                  )}
                  <pre className="mono overflow-auto text-[11px]">{JSON.stringify(detail, null, 2)}</pre>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
