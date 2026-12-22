import React, { useEffect, useRef, useState } from "react";
import { familyTarget } from "../components/FamilyArrival.jsx";
import { api } from "../api.js";
import { useApp } from "../App.jsx";
import VegaChart from "../components/VegaChart.jsx";
import { useCopilotActive, useCopilotForm, useCopilotRefresh } from "../copilot-hooks.js";
import { plainly } from "../sheet/FormulaBar.jsx";
import Menu from "../sheet/Menu.jsx";

const KINDS = { bar: ["Barras", "Bars"], grouped_bar: ["Barras agrupadas", "Grouped bars"], stacked_bar: ["Barras apiladas", "Stacked bars"], line: ["Líneas", "Lines"], area: ["Área", "Area"], scatter: ["Dispersión", "Scatter"],
  histogram: ["Histograma", "Histogram"], box: ["Caja", "Box"], heatmap: ["Mapa de calor", "Heat map"], pie: ["Tarta", "Pie"], donut: ["Anillo", "Donut"] };
const AGGS = { sum: ["Suma", "Sum"], avg: ["Media", "Mean"], count: ["Número de filas", "Number of rows"], min: ["Mínimo", "Min"], max: ["Máximo", "Max"], median: ["Mediana", "Median"] };
const EMPTY = { kind: "bar", x: "", y: "", agg: "sum", color: "", title: "", filter: "" };

/** Saved charts on the page and the one being made beside them, drawn as it is chosen. */
export default function ChartsPage({ param, route }) {
  const { t, lang, datasets, notify } = useApp();
  const es = lang === "es", say = (pair) => pair[es ? 0 : 1];
  // #/charts/<id> (a family address): that chart is marked and brought into view
  const target = param && /^\d+$/.test(param) ? Number(param) : null;
  const fromFamily = route?.query.get("from") === "family", asked = route?.query.get("dataset");
  const [draft, setDraft] = useState(asked ? { ...EMPTY, dataset: asked } : null);
  const [base, setBase] = useState(null);
  const [preview, setPreview] = useState(null);
  const [charts, setCharts] = useState([]);
  const [loaded, setLoaded] = useState(false);
  const [drawn, setDrawn] = useState({});
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [menu, setMenu] = useState(null);
  const [picked, setPicked] = useState(target);
  const nameInput = useRef(null);

  useEffect(() => { if (asked) setDraft((d) => (d?.dataset === asked ? d : { ...EMPTY, dataset: asked })); }, [asked]);
  const view = async (id) => { try { const got = await api.chartGet(id); setDrawn((all) => ({ ...all, [id]: got })); } catch (e) { setDrawn((all) => ({ ...all, [id]: { failed: e.message } })); } };
  const load = async () => {
    try {
      const { charts: found } = await api.chartList();
      setCharts(found); setLoaded(true);
      found.filter((c) => !fromFamily || c.id === target).forEach((c) => view(c.id));
    } catch (e) { setError(e.message); }
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, [fromFamily, target]);

  const dataset = datasets.find((d) => d.name === draft?.dataset) || (draft ? datasets[0] : null);
  const columns = dataset?.columns || [];
  const now = draft && { ...draft, dataset: dataset?.name || "" };
  useCopilotActive("dataset", now?.dataset);
  useCopilotRefresh(load); // the agent may have saved or deleted charts
  useCopilotForm(draft ? "chart-draft" : null, { initial: { ...EMPTY, dataset: datasets[0]?.name || "", base_chart: null }, current: { ...EMPTY, ...now, title: (now?.title || "").trim(), base_chart: base } });

  // Drawn while it is chosen: what is missing is said, not failed.
  const needs = now && !now.x && now.kind !== "histogram" ? (es ? "Elige la columna del eje horizontal" : "Choose the column of the horizontal axis")
    : now && ["scatter", "heatmap"].includes(now.kind) && !now.y ? (es ? "Falta la columna del eje vertical" : "The vertical axis needs a column") : now?.kind === "histogram" && !now.x ? (es ? "Elige una columna con números" : "Choose a column with numbers") : null;
  const body = now && Object.fromEntries(Object.entries({ dataset: now.dataset, kind: now.kind, agg: now.agg, title: now.title.trim(), x: now.x, y: now.y, color: now.color, filter: now.filter.trim() }).filter(([, v]) => v));
  const stamp = JSON.stringify([body, dataset?.current_version, needs]);
  useEffect(() => {
    if (!body || needs) { setPreview(null); return undefined; }
    let mine = true;
    const timer = setTimeout(() => api.chartPreview(body).then((got) => mine && setPreview(got.error ? { error: got.error } : got), (e) => mine && setPreview({ error: e.message })), 250);
    return () => { mine = false; clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stamp]);

  const start = (chart) => {
    if (!chart) { setDraft({ ...EMPTY, dataset: datasets[0]?.name }); setBase(null); return; }
    const spec = drawn[chart.id]?.spec;
    if (!spec) return;
    setDraft({ dataset: spec.dataset, kind: spec.kind, x: spec.x ?? "", y: spec.y ?? "", agg: spec.agg, color: spec.color ?? "", filter: spec.filter ?? "", title: spec.title });
    setBase({ id: chart.id, name: chart.name });
    requestAnimationFrame(() => nameInput.current?.focus());
  };
  const save = async (event) => {
    event.preventDefault();
    setBusy(true); setError(null);
    try {
      const got = await api.chartCreate(body);
      setDrawn((all) => ({ ...all, [got.chart_id]: got }));
      setDraft(null); setBase(null); setPicked(got.chart_id);
      notify(t("charts_created"));
      await load();
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const publish = async (id, asSaved = false) => {
    setBusy(true); setError(null);
    try { location.hash = `#/figures/${(await api.chartPublish(id, asSaved)).id}`; } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const download = async (chart) => {
    try {
      const got = await api.chartGet(chart.id, true, lang);
      const url = URL.createObjectURL(new Blob([Uint8Array.from(atob(got.image_base64), (c) => c.charCodeAt(0))], { type: "image/png" }));
      const link = document.createElement("a");
      link.href = url; link.download = `${chart.name.replace(/[^\p{L}\p{N}_. -]/gu, "_")}.png`; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      notify(`${es ? "Descargado" : "Downloaded"} ${link.download}`);
    } catch (e) { setError(e.message); }
  };
  const remove = async (chart) => {
    const spec = drawn[chart.id]?.spec;
    try {
      await api.chartDelete(chart.id);
      await load();
      notify(`${es ? "Eliminado" : "Deleted"} ${chart.name}`, spec && { label: es ? "Deshacer" : "Undo", run: async () => { await api.chartCreate({ ...Object.fromEntries(Object.entries(spec).filter(([, v]) => v !== null && v !== "")), name: chart.name }); await load(); } });
    } catch (e) { setError(e.message); }
  };
  const actions = (chart, x, y) => {
    const got = drawn[chart.id];
    setPicked(chart.id);
    setMenu({ x, y, label: chart.name, items: [
      { label: t("charts_use_base"), disabled: !got?.spec, run: () => start(chart) }, { label: es ? "Descargar PNG" : "Download PNG", run: () => download(chart) },
      { label: es ? "Publicar figura" : "Publish figure", disabled: !got?.spec, run: () => publish(chart.id) },
      got?.saved_version && { label: `${es ? "Publicar con los datos de" : "Publish with the data of"} v${got.saved_version.version}`, run: () => publish(chart.id, true) },
      got?.spec && { label: es ? "Abrir la tabla" : "Open the table", run: () => { location.hash = `#/datasets/${encodeURIComponent(got.spec.dataset)}`; } }, "-",
      { label: t("common_delete"), danger: true, run: () => remove(chart) }] });
  };
  useEffect(() => {
    const g = window.hoardGestures = window.hoardGestures || {};
    g.actions = [{ id: "ng-new-chart", title: { es: "Nuevo gráfico", en: "New chart" }, icon: "chart", run: () => start(null) }];
    return () => { g.actions = []; };
  });

  const shown = fromFamily ? charts.filter((c) => c.id === target) : charts;
  const set = (key) => (e) => setDraft({ ...now, [key]: e.target.value });
  const pick = (key, label, empty = "") => (
    <label className="ng-line"><span>{label}</span><select className="field" id={`chart-${key}`} value={now[key]} onChange={set(key)}><option value="">{empty}</option>{columns.map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}</select></label>);
  return <>
    <main className="h-centro">
      <div className="h-herr ng-tools">
        <h1 className="ng-h1">{t("charts_title")}</h1><span className="h-crece" />
        {fromFamily && <a className="h-btn h-btn-0" href="#/charts">{t("open_to_list")}</a>}
        <a className="h-btn" href="#/figures">{es ? "Figuras publicadas" : "Published figures"}</a>
        <button type="button" className={`h-btn${draft ? "" : " h-btn-1"}`} disabled={!datasets.length} onClick={() => start(null)} data-testid="chart-new">{es ? "Nuevo gráfico" : "New chart"}</button>
      </div>
      {error && <div className="h-aviso ng-wrong" role="alert"><span className="h-crece">{plainly(error, es)}</span><button type="button" className="h-btn h-btn-0 h-btn-s" onClick={() => setError(null)}>{es ? "Cerrar" : "Close"}</button></div>}
      <div className="h-rueda ng-page">
        {draft && <section className="ng-chart-draft" data-testid="chart-preview" aria-live="polite">
          <div className="ng-chart-stage">{needs ? <p className="ng-empty">{needs}</p> : preview?.error ? <p className="h-error">{plainly(preview.error, es)}</p> : preview ? <VegaChart spec={preview.vega_lite} height={340} /> : <span className="h-carga">{t("common_loading")}</span>}</div>
        </section>}
        {target !== null && loaded && !charts.some((c) => c.id === target) && <div className="ng-empty" role="status" data-testid="chart-open-missing">{t("charts_open_missing").replace("{id}", String(target))}</div>}
        {loaded && !charts.length && !draft && <div className="h-vacio"><b>{t("charts_empty")}</b><button type="button" className="h-btn h-btn-1" disabled={!datasets.length} onClick={() => start(null)}>{es ? "Nuevo gráfico" : "New chart"}</button></div>}
        <div className="ng-charts" data-testid="chart-list">
          {shown.map((c) => {
            const got = drawn[c.id];
            return (
              <article key={c.id} className="ng-chart" data-chart-id={c.id} {...familyTarget(c.id, c.name)} tabIndex={0} aria-selected={picked === c.id} onFocus={() => setPicked(c.id)} onClick={() => setPicked(c.id)}
                data-hoard-thing={`hoard://nightingale/chart/${c.id}`} data-hoard-type="image" data-hoard-title={c.name} onContextMenu={(e) => { e.preventDefault(); actions(c, e.clientX, e.clientY); }}>
                <header><b>{c.name}</b><small>{got?.spec ? `${got.spec.dataset}${got.spec.filter ? `, ${got.spec.filter}` : ""}` : ""}</small>
                  <button type="button" className="h-btn h-btn-0 h-btn-i h-btn-s" aria-label={`${es ? "Acciones de" : "Actions for"} ${c.name}`} onClick={(e) => { const b = e.currentTarget.getBoundingClientRect(); actions(c, b.right - 210, b.bottom + 4); }}>…</button></header>
                {got?.failed ? <p className="h-error">{plainly(got.failed, es)}</p> : got ? <VegaChart spec={got.vega_lite} height={230} /> : <span className="h-carga">{t("common_loading")}</span>}
              </article>
            );
          })}
        </div>
      </div>
    </main>
    {draft && <aside className="h-inspector h-panel" data-open="" data-shown="">
      <div className="h-panel-cab"><span className="h-crece">{base ? `${es ? "A partir de" : "From"} ${base.name}` : es ? "Nuevo gráfico" : "New chart"}</span></div>
      <form className="h-rueda ng-form" onSubmit={save} data-testid="chart-form">
        <label className="ng-line"><span>{es ? "Tabla" : "Table"}</span><select className="field" id="chart-dataset" value={now.dataset} onChange={(e) => setDraft({ ...now, dataset: e.target.value, x: "", y: "", color: "", filter: "" })}>{datasets.map((d) => <option key={d.name} value={d.name}>{d.name}</option>)}</select></label>
        <label className="ng-line"><span>{t("charts_kind")}</span><select className="field" id="chart-kind" value={now.kind} onChange={set("kind")}>{Object.entries(KINDS).map(([k, v]) => <option key={k} value={k}>{say(v)}</option>)}</select></label>
        {pick("x", es ? "Horizontal" : "Horizontal")}
        {now.kind !== "histogram" && pick("y", es ? "Vertical" : "Vertical", es ? "número de filas" : "number of rows")}
        {!["histogram", "scatter", "box"].includes(now.kind) && <label className="ng-line"><span>{t("charts_agg")}</span><select className="field" id="chart-agg" value={now.agg} onChange={set("agg")}>{Object.entries(AGGS).map(([k, v]) => <option key={k} value={k}>{say(v)}</option>)}</select></label>}
        {!["histogram", "pie", "donut"].includes(now.kind) && pick("color", es ? "Color" : "Color", es ? "uno solo" : "just one")}
        <label className="ng-line"><span>{es ? "Solo si" : "Only if"}</span><input className="field mono" id="chart-row-filter" value={now.filter} onChange={set("filter")} placeholder={t("charts_filter_example")} spellCheck={false} /></label>
        <label className="ng-line"><span>{t("common_name")}</span><input ref={nameInput} className="field" id="chart-title" value={now.title} onChange={set("title")} placeholder={`${now.dataset}: ${say(KINDS[now.kind]).toLowerCase()}`} /></label>
        <div className="h-pie"><button type="button" className="h-btn h-btn-0" onClick={() => { setDraft(null); setBase(null); if (asked) location.hash = "#/charts"; }}>{t("common_cancel")}</button>
          <button type="submit" className="h-btn h-btn-1" disabled={busy || !!needs || !preview || !!preview.error} data-testid="chart-save">{t("charts_save")}</button></div>
      </form>
    </aside>}
    {!draft && <span className="ng-no-side" />}
    {menu && <Menu {...menu} onClose={() => setMenu(null)} />}
  </>;
}
