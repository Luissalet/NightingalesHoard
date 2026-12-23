// What an agent proposes to change in this table: keep or discard each change, or all of them.
import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import TraceSummary from "./TraceSummary.jsx";

const words = (value, es) => (value === null || value === undefined || value === "" ? (es ? "vacío" : "empty")
  : typeof value === "object" ? JSON.stringify(value) : String(value));

export default function Proposals({ uri, dataset, stamp, onChanged, lang }) {
  const es = lang === "es";
  const [found, setFound] = useState(null);
  const [last, setLast] = useState(null);   // the proposal just decided on, to undo
  const [traces, setTraces] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const seen = useRef("");

  const load = useCallback(async () => {
    try {
      const { proposals } = await api.proposals(uri);
      const next = proposals.find((p) => p.counts.pending > 0);
      const mark = JSON.stringify(proposals.map((p) => [p.id, p.status, p.counts, p.updated_at]));
      if (mark === seen.current) return;
      seen.current = mark;
      setFound(next ? await api.proposal(next.id) : null);
      setTraces({});
    } catch { /* the table works without proposals */ }
  }, [uri]);

  useEffect(() => { seen.current = ""; setFound(null); setLast(null); }, [uri]);
  useEffect(() => {
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, 5000);
    return () => clearInterval(timer);
  }, [load, stamp]);

  async function act(id, verb, body) {
    setBusy(true);
    setError(null);
    try {
      const answer = await api.proposalAct(id, verb, body);
      if (answer.failed?.length) setError(answer.failed[0].error || answer.failed[0].message);
      setLast(verb === "undo" ? null : id);
      seen.current = "";
      await load();
      await onChanged();
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy(false);
    }
  }
  async function see(change) {
    const value = await api.trace(dataset, { proposal: found.id, changes: [change.id], changed_only: true }).catch((problem) => ({ error: problem.message }));
    setTraces((old) => ({ ...old, [change.id]: value }));
  }

  const pending = (found?.changes || []).filter((c) => c.status === "pending");
  if (!pending.length && !last && !error) return null;
  return (
    <section className="panel flex min-w-0 flex-col gap-2 text-[13px]" data-testid="proposals">
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <span className="font-semibold">{es ? "Cambios propuestos" : "Proposed changes"}{pending.length > 0 && ` (${pending.length})`}</span>
        {pending.length > 0 && <span className="help break-words">{found.summary || found.request}</span>}
        <div className="ml-auto flex flex-wrap gap-2">
          {last && <button type="button" className="btn btn-sm" disabled={busy} onClick={() => act(last, "undo", {})} data-testid="proposal-undo">{es ? "Deshacer" : "Undo"}</button>}
          {pending.length > 0 && <>
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => act(found.id, "decide", { discard: "all" })}>{es ? "Descartar todo" : "Discard all"}</button>
            <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => act(found.id, "decide", { keep: "all" })}>{es ? "Conservar todo" : "Keep all"}</button>
          </>}
        </div>
      </div>
      {error && <p role="alert" className="help" style={{ color: "var(--danger-ink)" }}>{error}</p>}
      {pending.length > 0 && <ul className="divide-y overflow-auto" style={{ maxHeight: 320 }}>
        {pending.map((change) => (
          <li key={change.id} className="flex min-w-0 flex-col gap-1 py-2" data-change={change.id}>
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <span className="font-medium break-words">{change.label}</span>
              <span className="help break-all">
                {change.op === "delete" ? (es ? "Se quita" : "Removed")
                  : change.op === "set" || change.op === undefined ? `${words(change.before, es)} → ${words(change.after, es)}`
                  : change.op === "insert" ? words(change.after, es) : ""}
              </span>
              <div className="ml-auto flex gap-2">
                {String(change.path).startsWith("steps/") && <button type="button" className="btn-link text-xs" onClick={() => see(change)}>{es ? "Ver cómo quedaría" : "See how it would look"}</button>}
                <button type="button" className="btn btn-sm" disabled={busy} onClick={() => act(found.id, "decide", { discard: [change.id] })}>{es ? "Descartar" : "Discard"}</button>
                <button type="button" className="btn btn-sm" disabled={busy} onClick={() => act(found.id, "decide", { keep: [change.id] })}>{es ? "Conservar" : "Keep"}</button>
              </div>
            </div>
            {change.reason && <p className="help break-words">{change.reason}</p>}
            {traces[change.id] && <TraceSummary trace={traces[change.id]} lang={lang} />}
          </li>
        ))}
      </ul>}
    </section>
  );
}
