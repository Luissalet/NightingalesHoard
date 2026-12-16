import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { useApp } from "../App.jsx";
import { familyTarget } from "../components/FamilyArrival.jsx";
import VegaChart from "../components/VegaChart.jsx";
import FigureSend from "../components/FigureSend.jsx";
import DataGrid from "../components/DataGrid.jsx";
import { FigureStatus, StateChip } from "../components/Derivatives.jsx";

const VIEW_LABELS = {
  figure: ["Figura", "Figure"], query: ["Cálculo", "Calculation"], rows: ["Filas seleccionadas", "Selected rows"],
};

function Selection({ id, lang }) {
  const es = lang === "es";
  const [offset, setOffset] = useState(0);
  const [loaded, setLoaded] = useState(null);

  useEffect(() => {
    let current = true;
    api.figureRows(id, offset).then(
      (value) => { if (current) setLoaded({ offset, value }); },
      (error) => { if (current) setLoaded({ offset, error: error.message }); },
    );
    return () => { current = false; };
  }, [id, offset]);

  if (loaded?.offset !== offset) return <p role="status">{es ? "Cargando filas…" : "Loading rows…"}</p>;
  if (loaded.error) return <p role="alert">{loaded.error}</p>;
  const page = loaded.value;
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <DataGrid key={offset} rows={page.rows} columns={page.columns} lang={lang} />
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className="btn btn-sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))}>
          {es ? "Anterior" : "Previous"}
        </button>
        <span className="help" role="status">{offset + 1}–{offset + page.row_count} / {page.total}</span>
        <button type="button" className="btn btn-sm" disabled={!page.truncated} onClick={() => setOffset(offset + page.row_count)}>
          {es ? "Siguiente" : "Next"}
        </button>
      </div>
    </div>
  );
}

function FigureMemory({ id, lang }) {
  const es = lang === "es";
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);

  async function publish() {
    setBusy(true);
    setResult(null);
    try {
      setResult(await api.publishFigureToMemory(id));
    } catch (error) {
      setResult({ error: error.message });
    } finally {
      setBusy(false);
    }
  }

  return <div className="flex flex-wrap items-center gap-2">
    <button type="button" className="btn btn-sm" disabled={busy} onClick={publish}>
      {busy ? (es ? "Publicando…" : "Publishing…")
        : (es ? "Publicar en la memoria central" : "Publish to central memory")}
    </button>
    {result?.ok && <span className="help" role="status">{result.linked
      ? (es ? "Figura publicada con su revisión de origen." : "Figure published with its source revision.")
      : (es ? "Ficha publicada. Puedes reintentar el enlace a la revisión de origen." : "Card published. You can retry linking its source revision.")}</span>}
    {result?.queued && <span className="help" role="status">{es ? "Publicación en cola." : "Publication queued."}</span>}
    {result && !result.ok && !result.queued && <span className="help break-words" role="alert">
      {es ? "No se ha podido publicar la figura." : "The figure could not be published."} {result.error}
    </span>}
  </div>;
}

export default function FiguresPage({ param, route }) {
  const { lang } = useApp();
  const es = lang === "es";
  const [response, setResponse] = useState(null);
  const [copied, setCopied] = useState(null);
  const requested = route?.query.get("view");
  const view = requested === "query" || requested === "rows" ? requested : "figure";

  useEffect(() => {
    let current = true;
    const pending = param ? api.figure(param) : api.figures();
    pending.then(
      (value) => { if (current) setResponse({ param, value }); },
      (error) => { if (current) setResponse({ param, error: error.message }); },
    );
    return () => { current = false; };
  }, [param]);

  const result = response?.param === param ? response : null;
  const figure = param ? result?.value : null;
  const list = result?.value?.figures;

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-lg font-semibold">{es ? "Figuras publicadas" : "Published figures"}</h1>
        <a className="btn btn-sm" href={param ? "#/figures" : "#/charts"}>
          {param ? (es ? "Ver figuras" : "View figures") : (es ? "Volver a gráficos" : "Back to charts")}
        </a>
      </div>
      {!result && <p className="help" role="status">{es ? "Cargando…" : "Loading…"}</p>}
      {result?.error && <p role="alert" className="help">{result.error}</p>}
      {list && (list.length ? (
        <ul className="panel divide-y">
          {list.map((item) => <li className="p-2" key={item.id}>
            <a className="btn-link break-words" href={`#/figures/${item.id}`}>{item.title}</a>{" "}
            {item.replaced_by ? <span className="chip">{es ? "Sustituida" : "Replaced"}</span> : <StateChip item={item} lang={lang} />}
            <p className="help">{item.source.name} · v{item.source.version} · {item.selection_count} {es ? "filas" : "rows"}</p>
          </li>)}
        </ul>
      ) : <p className="help">{es ? "Puedes publicar una figura desde Gráficos." : "Publish a figure from Charts."}</p>)}
      {figure && (
        <section className="panel flex min-w-0 flex-col gap-3" {...familyTarget(figure.id, figure.title)}>
          <h2 className="font-semibold break-words">{figure.title}</h2>
          <p className="help break-words">{figure.source.name} · v{figure.source.version} · {figure.selection_count} {es ? "filas conservadas" : "saved rows"}</p>
          <FigureStatus key={figure.id} figure={figure} lang={lang} />
          <nav className="flex flex-wrap items-center gap-2" aria-label={es ? "Detalle de la figura" : "Figure detail"}>
            {Object.entries(VIEW_LABELS).map(([name, labels]) => (
              <a className="btn btn-sm" key={name} aria-current={view === name ? "page" : undefined}
                href={`#/figures/${figure.id}${name === "figure" ? "" : "?view=" + name}`}>{labels[es ? 0 : 1]}</a>
            ))}
            <button type="button" className="btn btn-sm" onClick={async () => {
              const address = figure.ref.uri + (view === "figure" ? "" : "#" + view);
              try {
                await navigator.clipboard.writeText(address);
                setCopied({ view, id: figure.id, address, ok: true });
              } catch {
                setCopied({ view, id: figure.id, address, ok: false });
              }
            }}>{es ? "Copiar dirección" : "Copy address"}</button>
          </nav>
          {copied?.view === view && copied.id === figure.id && (copied.ok
            ? <p role="status" className="help">{es ? "Dirección copiada" : "Address copied"}</p>
            : <input className="field max-w-xl" value={copied.address} aria-label={es ? "Dirección de familia" : "Family address"}
                readOnly onFocus={(event) => event.target.select()} />)}
          {view === "figure" && <>
            <VegaChart spec={figure.vega_lite} />
            <FigureMemory key={figure.id} id={figure.id} lang={lang} />
            <FigureSend key={figure.id} figure={figure} lang={lang} />
          </>}
          {view === "query" && (
            <div className="flex min-w-0 flex-col gap-3">
              <h3 className="font-semibold">{es ? "Consulta del gráfico" : "Chart query"}</h3>
              <pre className="max-w-full overflow-x-auto">{figure.query}</pre>
              <h3 className="font-semibold">{es ? "Consulta de selección" : "Row selection query"}</h3>
              <pre className="max-w-full overflow-x-auto">{figure.selection_query}</pre>
              <a className="btn-link self-start" href={`#/open?${new URLSearchParams({ uri: figure.source.uri, locator: "revision:" + figure.source.revision })}`}>
                {es ? "Abrir revisión del conjunto" : "Open dataset revision"}
              </a>
            </div>
          )}
          {view === "rows" && <Selection key={figure.id} id={figure.id} lang={lang} />}
        </section>
      )}
    </div>
  );
}
