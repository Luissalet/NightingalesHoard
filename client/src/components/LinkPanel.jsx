// A table that lives in another app: where, what changed here and the way to send it back.
import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import LinkedText from "./LinkedText.jsx";

export default function LinkPanel({ dataset, version, stamp, lang }) {
  const es = lang === "es";
  const [link, setLink] = useState(null);
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(null);
  const [error, setError] = useState(null);
  const [again, setAgain] = useState(0);

  useEffect(() => {
    let current = true;
    api.tableLink(dataset).then((value) => { if (current) setLink(value); }, () => {});
    return () => { current = false; };
  }, [dataset, version, stamp, again]);

  if (!link?.linked) return null;

  async function send() {
    setBusy(true);
    setError(null);
    try {
      setSent(await api.tableReturn(dataset));
      setAgain((n) => n + 1);
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy(false);
    }
  }

  const counts = link.sent?.status !== "withdrawn" && link.sent?.counts;
  const answered = counts ? [
    counts.kept > 0 && `${counts.kept} ${es ? "conservados" : "kept"}`,
    counts.discarded > 0 && `${counts.discarded} ${es ? "descartados" : "discarded"}`,
    counts.pending > 0 && `${counts.pending} ${es ? "por decidir" : "to decide"}`,
  ].filter(Boolean).join(", ") : "";
  const app = link.app.charAt(0).toUpperCase() + link.app.slice(1);

  return (
    <section className="panel flex min-w-0 flex-col gap-2 text-[13px]" data-testid="link-panel">
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <span className="font-semibold">{es ? "Vive en" : "Lives in"} {app}</span>
        <span className="break-words">{link.title}</span>
        <LinkedText lang={lang} text={link.uri} className="break-all" />
        <button type="button" className="btn btn-sm btn-primary ml-auto" disabled={busy || !link.changes || !!link.cannot} onClick={send} data-testid="table-return">
          {es ? "Devolver los cambios" : "Send changes back"}
        </button>
      </div>
      <p className="help break-words">
        {link.cannot ? (es ? "La tabla ya no tiene una fila por id: no puede volver a su sitio" : "The table no longer has one row per id: it cannot go back")
          : link.changes > 0 ? `${es ? "Cambiado aquí" : "Changed here"}: ${link.summary}` : (es ? "Sin cambios que devolver" : "Nothing to send back")}
        {answered && ` · ${es ? "Enviado" : "Sent"}: ${answered}`}
        {link.new_columns.length > 0 && link.changes > 0 && ` · ${es ? "Se quedan aquí" : "Stay here"}: ${link.new_columns.join(", ")}`}
      </p>
      {sent && <p role="status" className="help">{sent.changes} {es ? "cambios enviados como propuesta" : "changes sent as a proposal"} · <LinkedText lang={lang} text={sent.uri} /></p>}
      {error && <p role="alert" className="help" style={{ color: "var(--danger-ink)" }}>{error}</p>}
    </section>
  );
}
