import React, { useEffect, useId, useState } from "react";
import { api } from "../api.js";
import LinkedText from "./LinkedText.jsx";

const DESTINATIONS = {
  writer: ["Un texto de Writer", "A Writer text"],
  cicero: ["Una presentación nueva", "A new presentation"],
  mercator: ["Una publicación", "A post"],
  coase: ["Un expediente", "A case"],
};
const KINDS = { writing: ["Capítulo", "Chapter"], project: ["Capítulo nuevo en este libro", "New chapter in this book"], post: ["Publicación", "Post"], case: ["Expediente", "Case"] };
const DAY = 864e5;
const local = (at) => { const d = new Date(at); return new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); };

/** What the figure goes into, chosen from what the other app has; an address by hand only when it cannot be listed. */
function TargetPicker({ destination, value, onChange, es }) {
  const [query, setQuery] = useState("");
  const [found, setFound] = useState(null);
  const name = useId();

  useEffect(() => {
    let current = true;
    const timer = setTimeout(() => api.figureTargets(destination, query.trim()).then(
      (answer) => { if (current) setFound(answer); },
      () => { if (current) setFound({ status: "unavailable", targets: [] }); },
    ), query ? 200 : 0);
    return () => { current = false; clearTimeout(timer); };
  }, [destination, query]);

  if (found?.status === "unavailable") {
    return <label className="flex min-w-0 flex-col gap-1">
      <span>{es ? "Dirección" : "Address"}</span>
      <input className="field" value={value} placeholder={`hoard://${destination}/…`} onChange={(event) => onChange(event.target.value.trim())} required />
      <span className="help">{es ? "El Hub no contesta: pega la dirección del destino." : "The Hub is not answering: paste the destination's address."}</span>
    </label>;
  }
  return <fieldset className="flex min-w-0 flex-col gap-1">
    <legend className="mb-1">{es ? "Dónde" : "Where"}</legend>
    <input className="field" type="search" value={query} aria-label={es ? "Buscar" : "Search"} placeholder={es ? "Buscar" : "Search"} onChange={(event) => setQuery(event.target.value)} />
    <div className="figure-targets" role="radiogroup" aria-busy={!found}>
      {found?.targets.map((item) => <label className="figure-target" key={item.uri} data-chosen={value === item.uri || undefined}>
        <input type="radio" name={name} value={item.uri} checked={value === item.uri} onChange={() => onChange(item.uri)} />
        <span className="min-w-0 flex-1 truncate">{item.title}</span>
        <small className="help truncate">{[KINDS[item.kind]?.[es ? 0 : 1], item.kind === "writing" && item.detail].filter(Boolean).join(" · ")}</small>
      </label>)}
      {found && !found.targets.length && <p className="help p-2">{es ? "No hay nada con ese nombre." : "Nothing with that name."}</p>}
    </div>
  </fieldset>;
}

export default function FigureSend({ figure, lang }) {
  const es = lang === "es";
  const [destination, setDestination] = useState("writer");
  const [target, setTarget] = useState("");
  const [receipts, setReceipts] = useState([]);
  const [projects, setProjects] = useState(null);
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const hasPeriod = destination === "coase" || destination === "mercator";

  useEffect(() => {
    let current = true;
    api.figureDeliveries(figure.id).then(
      (value) => { if (current) setReceipts(value.receipts); },
      (error) => { if (current) setError(error.message); },
    );
    return () => { current = false; };
  }, [figure.id]);

  async function loadProjects(event) {
    if (!event.currentTarget.open || projects?.status === "ready" || projects?.status === "loading") return;
    setProjects({ status: "loading", projects: [] });
    try {
      setProjects(await api.figureProjects());
    } catch {
      setProjects({ status: "unavailable", projects: [] });
    }
  }

  async function send(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const project = projects?.projects.find((item) => item.ref.uri === selected);
    const body = { figure_id: figure.id, destination, lang };
    if (project) Object.assign(body, { project: project.ref, scope: project.scope });
    if (destination !== "cicero") {
      if (!target) { setError(es ? "Elige dónde va." : "Choose where it goes."); return; }
      body.target = { uri: target };
    }
    if (hasPeriod) body.period = { from: new Date(`${fields.get("from")}T00:00`).toISOString(), until: new Date(`${fields.get("until")}T23:59:59`).toISOString() };
    setBusy(true);
    setError(null);
    try {
      const result = await api.sendFigure(body);
      setReceipts((items) => [result, ...items.filter((item) => item.request_id !== result.request_id)]);
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-w-0 flex-col gap-3">
      <details>
        <summary className="cursor-pointer font-semibold">{es ? "Enviar figura" : "Send figure"}</summary>
        <form className="mt-3 flex max-w-xl flex-col gap-3" onSubmit={send}>
          <select className="field" value={destination} aria-label={es ? "Destino" : "Destination"} onChange={(event) => { setDestination(event.target.value); setTarget(""); setError(null); }}>
            {Object.entries(DESTINATIONS).map(([id, names]) => <option key={id} value={id}>{names[es ? 0 : 1]}</option>)}
          </select>
          {destination !== "cicero" && <TargetPicker key={destination} destination={destination} value={target} onChange={setTarget} es={es} />}
          {hasPeriod && (
            <div className="grid gap-2 sm:grid-cols-2">
              <label className="flex min-w-0 flex-col gap-1"><span>{es ? "Desde" : "From"}</span>
                <input className="field" type="date" name="from" defaultValue={local(Date.now() - 30 * DAY)} required /></label>
              <label className="flex min-w-0 flex-col gap-1"><span>{es ? "Hasta" : "Until"}</span>
                <input className="field" type="date" name="until" defaultValue={local(Date.now())} required /></label>
            </div>
          )}
          <details onToggle={loadProjects}>
            <summary className="help cursor-pointer">{es ? "Guardar el archivo en otro proyecto de Atlas" : "Keep the file in another Atlas project"}</summary>
            <select className="field mt-2" value={selected} aria-label={es ? "Proyecto de Atlas" : "Atlas project"} onChange={(event) => setSelected(event.target.value)}>
              <option value="">{projects?.status === "loading" ? (es ? "Cargando…" : "Loading…") : (es ? "El de siempre" : "The usual one")}</option>
              {projects?.projects.map((item) => <option key={item.ref.uri} value={item.ref.uri}>{item.name}</option>)}
            </select>
          </details>
          <button type="submit" className="btn btn-primary self-start" disabled={busy}>
            {busy ? (es ? "Enviando…" : "Sending…") : (es ? "Enviar" : "Send")}
          </button>
        </form>
      </details>
      {error && <p className="help break-words" role="alert">{error}</p>}
      {receipts.length > 0 && (
        <ul className="flex flex-col gap-2" aria-live="polite">
          {receipts.map((item) => (
            <li className="flex flex-wrap gap-2 break-words" key={item.request_id}>
              <span>{item.details?.title || DESTINATIONS[item.destination]?.[es ? 0 : 1]}</span>
              {item.result?.uri && <LinkedText lang={lang} text={item.details?.writing_id ? `hoard://writer/writing/${item.details.writing_id}` : item.result.uri + (item.result.locator ? "#" + item.result.locator : "")} />}
              {item.status === "pending" && <span className="help">{es ? "Pendiente. Vuelve a pulsar Enviar para comprobarlo." : "Pending. Press Send again to check."}</span>}
              {item.status === "failed" && <span className="help">{es ? "No se ha podido enviar." : "Could not send."} {item.detail || item.code}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
