import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import LinkedText from "./LinkedText.jsx";

const DESTINATIONS = {
  cicero: ["Presentación", "Presentation"],
  writer: ["Borrador", "Draft"],
  coase: ["Expediente", "Case"],
  mercator: ["Publicación", "Publication"],
};

function ReferenceFields({ title, name, es }) {
  return (
    <fieldset className="flex min-w-0 flex-col gap-2">
      <legend>{title}</legend>
      <label className="flex min-w-0 flex-col gap-1">
        <span className="help">{es ? "Dirección de familia" : "Family address"}</span>
        <input className="field" name={name} required />
      </label>
      <label className="flex min-w-0 flex-col gap-1">
        <span className="help">{es ? "Revisión" : "Revision"}</span>
        <input className="field" name={name + "Revision"} required />
      </label>
    </fieldset>
  );
}

export default function FigureSend({ figure, lang }) {
  const es = lang === "es";
  const [destination, setDestination] = useState("cicero");
  const [receipts, setReceipts] = useState([]);
  const [projects, setProjects] = useState(null);
  const [selected, setSelected] = useState("");
  const project = projects?.projects.find((item) => item.ref.uri === selected);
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
    const ref = (name) => ({ uri: fields.get(name).trim(), revision: fields.get(name + "Revision").trim() });
    const body = { figure_id: figure.id, destination, project: project?.ref || ref("project"), lang };
    if (project) body.scope = project.scope;
    if (destination !== "cicero") body.target = ref("target");
    if (hasPeriod) body.period = { from: new Date(fields.get("from")).toISOString(), until: new Date(fields.get("until")).toISOString() };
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
      <details onToggle={loadProjects}>
        <summary className="cursor-pointer font-semibold">{es ? "Enviar figura" : "Send figure"}</summary>
        <form className="mt-3 flex max-w-xl flex-col gap-3" onSubmit={send}>
          <label className="flex flex-col gap-1">
            <span>{es ? "Destino" : "Destination"}</span>
            <select className="field" value={destination} onChange={(event) => setDestination(event.target.value)}>
              {Object.entries(DESTINATIONS).map(([id, names]) => <option key={id} value={id}>{names[es ? 0 : 1]}</option>)}
            </select>
          </label>
          {projects?.status === "loading" && <span className="help" role="status">{es ? "Cargando proyectos…" : "Loading projects…"}</span>}
          {!!projects?.projects.length && (
            <label className="flex flex-col gap-1">
              <span>{es ? "Proyecto en Atlas" : "Atlas project"}</span>
              <select className="field" value={selected} onChange={(event) => setSelected(event.target.value)}>
                <option value="">{es ? "Introducir dirección" : "Enter an address"}</option>
                {projects.projects.map((item) => <option key={item.ref.uri} value={item.ref.uri}>{item.name}</option>)}
              </select>
            </label>
          )}
          {!project && <ReferenceFields title={es ? "Proyecto en Atlas" : "Atlas project"} name="project" es={es} />}
          {destination !== "cicero" && <ReferenceFields key={destination} title={DESTINATIONS[destination][es ? 0 : 1]} name="target" es={es} />}
          {hasPeriod && (
            <div className="grid gap-2 sm:grid-cols-2">
              <label className="flex min-w-0 flex-col gap-1">
                <span>{es ? "Desde" : "From"}</span>
                <input className="field" type="datetime-local" name="from" required />
              </label>
              <label className="flex min-w-0 flex-col gap-1">
                <span>{es ? "Hasta" : "Until"}</span>
                <input className="field" type="datetime-local" name="until" required />
              </label>
            </div>
          )}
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
              <span>{DESTINATIONS[item.destination]?.[es ? 0 : 1]}</span>
              {item.result?.uri && <LinkedText lang={lang} text={item.result.uri + (item.result.locator ? "#" + item.result.locator : "")} />}
              {item.status === "pending" && <span className="help">{es ? "Pendiente. Vuelve a pulsar Enviar para comprobarlo." : "Pending. Press Send again to check."}</span>}
              {item.status === "failed" && <span className="help">{es ? "No se ha podido enviar." : "Could not send."} {item.detail || item.code}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
