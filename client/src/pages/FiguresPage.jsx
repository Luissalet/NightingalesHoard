import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { useApp } from "../App.jsx";
import { familyTarget } from "../components/FamilyArrival.jsx";
import VegaChart from "../components/VegaChart.jsx";
import FigureSend from "../components/FigureSend.jsx";

export default function FiguresPage({ param }) {
  const { lang } = useApp();
  const es = lang === "es";
  const [response, setResponse] = useState(null);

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
            <a className="btn-link break-words" href={`#/figures/${item.id}`}>{item.title}</a>
            <p className="help">{item.source.name} · {item.selection_count} {es ? "filas" : "rows"}</p>
          </li>)}
        </ul>
      ) : <p className="help">{es ? "Puedes publicar una figura desde Gráficos." : "Publish a figure from Charts."}</p>)}
      {figure && (
        <section className="panel flex min-w-0 flex-col gap-3" {...familyTarget(figure.id, figure.title)}>
          <h2 className="font-semibold break-words">{figure.title}</h2>
          <p className="help break-words">{figure.source.name} · v{figure.source.version} · {figure.selection_count} {es ? "filas conservadas" : "saved rows"}</p>
          <VegaChart spec={figure.vega_lite} />
          <label className="flex min-w-0 flex-col gap-1">
            <span>{es ? "Dirección de familia" : "Family address"}</span>
            <input className="field max-w-xl" value={figure.ref.uri} readOnly onFocus={(event) => event.target.select()} />
          </label>
          <FigureSend key={figure.id} figure={figure} lang={lang} />
        </section>
      )}
    </div>
  );
}
