import React, { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api.js";

// Business terms from the family's central memory, shown as suggestions next to a dataset's columns.
// Everything comes from GET /data/api/datasets/{name}/ontology; nothing here writes to the central memory.

/** The ontology block of a dataset version: { state: "loading" | "ok" | "off" | "unavailable" | "error", block }. */
export function useOntology(dataset, version) {
  const [result, setResult] = useState({ key: null, state: "loading", block: null });
  const key = `${dataset}:${version}`;
  useEffect(() => {
    if (!dataset) return undefined;
    let alive = true;
    setResult({ key, state: "loading", block: null });
    api.datasetOntology(dataset, version)
      .then((block) => { if (alive) setResult({ key, state: block?.status || "error", block }); })
      .catch((error) => { if (alive) setResult({ key, state: "error", block: { reason: error.message } }); });
    return () => { alive = false; };
  }, [dataset, version, key]);
  return result.key === key ? result : { key, state: "loading", block: null };
}

/** column name -> its annotation, for the columns the ontology recognised. */
export function termsByColumn(ontology) {
  const out = {};
  if (ontology.state !== "ok") return out;
  for (const hint of ontology.block?.columns || []) if (!out[hint.column]) out[hint.column] = hint;
  return out;
}

function termLabel(hint, lang) {
  return (lang === "es" && hint.name_es) || hint.term;
}

/** A discreet chip with the term; its short definition shows on hover or keyboard focus (Escape hides it). */
export function TermBadge({ hint, lang, t }) {
  const id = useId();
  const ref = useRef(null);
  const [tip, setTip] = useState(null);
  if (!hint) return null;
  const label = termLabel(hint, lang);
  const definition = hint.definition || t("onto_no_definition");
  const extra = [hint.unit && `${t("onto_unit")}: ${hint.unit}`, `${t("onto_match")}: ${t(`onto_match_${hint.match}`)}`]
    .filter(Boolean).join(" · ");
  const show = () => {
    const box = ref.current?.getBoundingClientRect();
    if (!box) return;
    const width = Math.min(280, window.innerWidth - 16);
    const left = Math.max(8, Math.min(box.left, window.innerWidth - width - 8));
    setTip({ left, top: box.bottom + 6, width });
  };
  const hide = () => setTip(null);
  return (
    <>
      <span
        ref={ref}
        className="term-badge"
        tabIndex={0}
        aria-describedby={`${id}-def`}
        data-testid="term-badge"
        data-column={hint.column}
        onMouseEnter={show}
        onMouseLeave={hide}
        onFocus={show}
        onBlur={hide}
        onClick={(event) => event.stopPropagation()}
        onKeyDown={(event) => {
          if (event.key === "Escape") hide();
          if (event.key === "Enter" || event.key === " ") event.stopPropagation();
        }}
      >
        {label}
        <span id={`${id}-def`} className="sr-only">{extra ? `${definition.replace(/[.\s]+$/, "")}. ${extra}` : definition}</span>
      </span>
      {tip && createPortal(
        <div className="term-tip" aria-hidden="true" data-testid="term-tip" style={{ left: tip.left, top: tip.top, width: tip.width }}>
          <div className="font-semibold">{label}{label !== hint.term ? <span className="help"> · {hint.term}</span> : null}</div>
          <div className="mt-1">{definition}</div>
          <div className="help mt-1">{extra}</div>
        </div>,
        document.body,
      )}
    </>
  );
}

/** The folding panel: status of the lookup, suggested joins and applicable metrics. Nothing when the setting is off. */
export function OntologyPanel({ ontology, lang, t }) {
  if (ontology.state === "off") return null;
  const block = ontology.block || {};
  const joins = block.joins || [];
  const metrics = block.metrics || [];
  const recognised = (block.columns || []).length;
  // the terms behind a metric, in the interface's language when the ontology words them so
  const local = {};
  for (const hint of [...(block.columns || []), ...(block.dataset || [])]) local[hint.term] = termLabel(hint, lang);
  let status;
  if (ontology.state === "loading") status = <span className="help">{t("common_loading")}</span>;
  else if (ontology.state === "ok") status = <span className="chip chip-accent">{recognised} {t("onto_recognised")}</span>;
  else status = <span className="chip chip-warn">{t("onto_unavailable")}</span>;
  return (
    <details className="panel" data-testid="ontology-panel">
      <summary className="cursor-pointer font-semibold">
        {t("onto_title")} {status}
      </summary>
      <div className="mt-3 flex flex-col gap-4 text-[13px]" aria-live="polite">
        {(ontology.state === "unavailable" || ontology.state === "error") && (
          <p className="help" data-testid="ontology-unavailable">
            {t("onto_unavailable_body")}{block.reason ? ` (${block.reason})` : ""}
          </p>
        )}
        {ontology.state === "ok" && (
          <>
            <p className="help">{t("onto_note")}</p>
            {(block.dataset || []).length > 0 && (
              <p className="help">
                {t("onto_looks_like")}: {block.dataset.map((m) => `${m.source}.${m.table}`).join(", ")}
              </p>
            )}
            <details open={joins.length > 0} data-testid="ontology-joins">
              <summary className="cursor-pointer font-semibold">{t("onto_joins")} ({joins.length})</summary>
              {joins.length === 0 ? <p className="help mt-1">{t("onto_none")}</p> : (
                <ul className="mt-2 flex flex-col gap-2">
                  {joins.map((join) => (
                    <li key={`${join.ontology_join}:${join.column}`} className="min-w-0 break-words text-[12.5px]">
                      <span className="mono">{join.column}</span> → <span className="mono">{join.joins_to.source}.{join.joins_to.table}.{join.joins_to.column}</span>
                      <div className="help">
                        {join.local_datasets?.length
                          ? `${t("onto_local_partner")}: ${join.local_datasets.join(", ")}`
                          : t("onto_no_local_partner")}
                        {join.matched_rows ? ` · ${join.matched_rows} ${t("onto_matched_rows")}` : ""}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </details>
            <details open={metrics.length > 0} data-testid="ontology-metrics">
              <summary className="cursor-pointer font-semibold">{t("onto_metrics")} ({metrics.length})</summary>
              {metrics.length === 0 ? <p className="help mt-1">{t("onto_none")}</p> : (
                <ul className="mt-2 flex flex-col gap-3">
                  {metrics.map((metric) => (
                    <li key={metric.ontology_sql} className="min-w-0">
                      <div className="font-medium">{metric.question}</div>
                      <div className="help">{t("onto_because")}: {(metric.because || []).map((name) => local[name] || name).join(", ")}</div>
                      <pre className="mono mt-1 overflow-auto whitespace-pre-wrap break-words text-[11px]" style={{ background: "var(--soft)", padding: 8, borderRadius: 6 }}>{metric.local_sql || metric.sql}</pre>
                      <div className="help">{metric.local_sql ? t("onto_local_sql") : t("onto_central_sql")}</div>
                    </li>
                  ))}
                </ul>
              )}
            </details>
          </>
        )}
      </div>
    </details>
  );
}
