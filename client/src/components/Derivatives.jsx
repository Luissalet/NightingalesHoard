// What was made from a table and whether the current data still supports it.
import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import LinkedText from "./LinkedText.jsx";

const STATES = {
  current: ["Al día", "Up to date"],
  unaffected: ["Al día: el cambio no le afecta", "Up to date: the change does not affect it"],
  outdated: ["Desfasada", "Out of date"],
  missing: ["Ya no se puede rehacer", "Can no longer be redrawn"],
  unknown: ["Sin versión registrada", "No recorded version"],
};
const KINDS = { figure: ["Figura", "Figure"], story: ["Relato", "Story"], model: ["Modelo", "Model"] };
const APPS = { writer: "Writer", cicero: "Cicero", coase: "Coase", mercator: "Mercator" };

export const isOutdated = (item) => item.state === "outdated" || item.state === "missing";

export function StateChip({ item, lang }) {
  const label = (STATES[item.state] || STATES.unknown)[lang === "es" ? 0 : 1];
  return <span className={`chip ${isOutdated(item) ? "chip-accent" : ""}`} data-state={item.state}>{label}</span>;
}

function path(uri) {
  const [, kind, id] = uri.match(/^hoard:\/\/nightingale\/([a-z]+)\/(.+)$/) || [];
  return { figure: `#/figures/${id}`, story: `#/story/${id}`, model: `#/models/${id}` }[kind];
}

function changes(item, es) {
  if (!item.added && !item.removed) return "";
  return es ? `${item.added} filas nuevas y ${item.removed} retiradas en su selección`
    : `${item.added} rows added and ${item.removed} removed in its selection`;
}

function SentTo({ sent, lang }) {
  const es = lang === "es";
  if (!sent?.length) return null;
  return <p className="help break-words">{es ? "Enviada a" : "Sent to"}{" "}
    {sent.map((entry, index) => <React.Fragment key={entry.ref.uri}>{index > 0 && ", "}
      {APPS[entry.app] || entry.app} <LinkedText lang={lang} text={entry.ref.uri} />
    </React.Fragment>)}</p>;
}

/** The chapters that still hold an earlier version of this figure, and the button that puts this one in its place. */
function StaleChapters({ figure, lang }) {
  const es = lang === "es";
  const [chapters, setChapters] = useState(figure.status.chapters || []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const old = chapters.filter((item) => !item.current);
  if (figure.status.replaced_by || !old.length) return null;

  async function update() {
    setBusy(true);
    setError(null);
    try {
      const result = await api.figureChapters(figure.id);
      const failed = result.chapters.find((item) => item.status === "failed" || item.status === "pending");
      if (failed) setError(failed.detail || failed.code || failed.status);
      setChapters((items) => items.map((item) => ({ ...item, current: item.current || result.chapters.some((row) => row.uri === item.uri && row.status === "done") })));
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy(false);
    }
  }

  return <div className="flex min-w-0 flex-wrap items-center gap-2" data-testid="stale-chapters">
    <span className="break-words">{es ? "Con la versión anterior:" : "With the earlier version:"} {old.map((item, index) => <React.Fragment key={item.uri}>
      {index > 0 && ", "}«{item.title}» <LinkedText lang={lang} text={item.uri} /></React.Fragment>)}</span>
    <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={update}>
      {busy ? (es ? "Actualizando…" : "Updating…") : old.length === 1 ? (es ? "Actualizar el capítulo" : "Update the chapter") : (es ? "Actualizar los capítulos" : "Update the chapters")}
    </button>
    {error && <span role="alert" className="help">{error}</span>}
  </div>;
}

export function FigureStatus({ figure, lang }) {
  const es = lang === "es";
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const status = figure.status;
  if (!status) return null;

  async function refresh() {
    setBusy(true);
    setError(null);
    try {
      const updated = await api.refreshFigure(figure.id);
      window.location.hash = `#/figures/${updated.id}`;
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy(false);
    }
  }

  return <div className="flex min-w-0 flex-col gap-2" data-testid="figure-status">
    <div className="flex flex-wrap items-center gap-2">
      <StateChip item={status} lang={lang} />
      {status.now && status.state !== "current" && <span className="help">
        {es ? "La tabla va por la" : "The table is at"} v{status.now.version}{changes(status, es) && ` · ${changes(status, es)}`}
      </span>}
      {status.state === "outdated" && !status.replaced_by && <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={refresh}>
        {busy ? (es ? "Actualizando…" : "Updating…") : (es ? "Publicar con los datos actuales" : "Publish with current data")}
      </button>}
      {status.replaced_by && <a className="btn btn-sm" href={path(status.replaced_by)}>{es ? "Ver la figura que la sustituye" : "Open its replacement"}</a>}
      {figure.replaces && <a className="btn btn-sm" href={path(figure.replaces.uri)}>{es ? "Ver la figura anterior" : "Open the earlier figure"}</a>}
    </div>
    <SentTo sent={status.sent} lang={lang} />
    <StaleChapters figure={figure} lang={lang} />
    {error && <p role="alert" className="help">{error}</p>}
  </div>;
}

export default function DatasetDerivatives({ dataset, lang }) {
  const es = lang === "es";
  const [loaded, setLoaded] = useState(null);

  useEffect(() => {
    let current = true;
    api.datasetDerivatives(dataset).then(
      (value) => { if (current) setLoaded(value.datasets[0] || { items: [] }); },
      () => { if (current) setLoaded({ items: [] }); },
    );
    return () => { current = false; };
  }, [dataset]);

  if (!loaded?.items.length) return null;
  const items = [...loaded.items].sort((a, b) => isOutdated(b) - isOutdated(a));
  return <details className="panel" open={loaded.outdated > 0} data-testid="dataset-derivatives">
    <summary className="cursor-pointer text-[13px] font-semibold">
      {es ? "Hecho con esta tabla" : "Made from this table"} ({items.length})
      {loaded.outdated > 0 && <span className="chip chip-accent ml-2">{loaded.outdated} {es ? "sin actualizar" : "out of date"}</span>}
    </summary>
    <ul className="mt-2 divide-y">
      {items.map((item) => <li key={item.ref.uri} className="flex min-w-0 flex-col gap-1 py-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <a className="btn-link break-words" href={path(item.ref.uri)}>{item.title}</a>
          <StateChip item={item} lang={lang} />
          {item.replaced_by && <a className="btn-link text-xs" href={path(item.replaced_by)}>{es ? "sustituida" : "replaced"}</a>}
        </div>
        <p className="help">{KINDS[item.kind][es ? 0 : 1]} · v{item.version}{changes(item, es) && ` · ${changes(item, es)}`}</p>
        <SentTo sent={item.sent} lang={lang} />
      </li>)}
    </ul>
  </details>;
}
