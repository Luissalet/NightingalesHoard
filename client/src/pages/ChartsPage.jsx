import React, { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { useApp } from "../App.jsx";
import { EmptyState } from "../components/ui.jsx";
import VegaChart from "../components/VegaChart.jsx";
import ChartDownload from "../components/ChartDownload.jsx";
import { useCopilotActive, useCopilotForm, useCopilotRefresh } from "../copilot-hooks.js";

const CHART_KINDS = ["bar", "grouped_bar", "stacked_bar", "line", "area", "scatter", "histogram", "box", "heatmap", "pie", "donut"];
const AGGS = ["sum", "avg", "count", "min", "max", "median"];

export default function ChartsPage({ param }) {
  const { t, lang, datasets, notify } = useApp();
  const [active, setActive] = useState(null);
  const [kind, setKind] = useState("bar");
  const [x, setX] = useState("");
  const [y, setY] = useState("");
  const [agg, setAgg] = useState("sum");
  const [color, setColor] = useState("");
  const [title, setTitle] = useState("");
  const [filter, setFilter] = useState("");
  const [charts, setCharts] = useState([]);
  const [chartsLoaded, setChartsLoaded] = useState(false);
  // #/charts/<id> (a central-memory link): that chart is marked and brought into view
  const target = param && /^\d+$/.test(param) ? Number(param) : null;
  const targetCard = useRef(null);
  const [rendered, setRendered] = useState({});
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [baseChart, setBaseChart] = useState(null);
  const form = useRef(null);
  const titleInput = useRef(null);

  useEffect(() => {
    if (!active && datasets.length > 0) setActive(datasets[0].name);
  }, [datasets, active]);

  const view = async (chartId) => {
    try {
      const result = await api.chartGet(chartId);
      setRendered((r) => ({ ...r, [chartId]: result }));
    } catch (e) {
      setError(e.message);
    }
  };

  const loadCharts = async () => {
    try {
      const { charts } = await api.chartList();
      setCharts(charts);
      setChartsLoaded(true);
      // Render every saved chart right away: a hover-to-render pattern never
      // fires on a touch device, which would leave charts permanently blank
      // on mobile.
      charts.forEach((c) => view(c.id));
    } catch (e) {
      setError(e.message);
    }
  };
  // the charts above it grow as they render: bring it into view once they all have (or after 4 s), then leave the page alone
  const allRendered = chartsLoaded && charts.every((c) => rendered[c.id]);
  const shownFor = useRef(null);
  useEffect(() => {
    if (target === null || !chartsLoaded || shownFor.current === target) return undefined;
    const show = () => {
      if (!targetCard.current || shownFor.current === target) return;
      shownFor.current = target;
      targetCard.current.scrollIntoView({ block: "start" });
      targetCard.current.focus({ preventScroll: true });
    };
    const timer = setTimeout(show, allRendered ? 300 : 4000);
    return () => clearTimeout(timer);
  }, [target, chartsLoaded, allRendered]);
  useEffect(() => {
    loadCharts();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const dataset = datasets.find((d) => d.name === active);
  const columnNames = (dataset?.columns || []).map((c) => c.name);

  useCopilotActive("dataset", active);
  useCopilotRefresh(loadCharts); // the agent may have saved or deleted charts
  // the new-chart form: the copilot sees only what the user has changed from the defaults
  useCopilotForm("chart-draft", {
    initial: { dataset: datasets[0]?.name || "", kind: "bar", x: "", y: "", agg: "sum", color: "", title: "", filter: "", base_chart: null },
    current: { dataset: active || datasets[0]?.name || "", kind, x, y, agg, color, title: title.trim(), filter, base_chart: baseChart },
  });

  const useAsBase = (chart) => {
    const spec = rendered[chart.id].spec;
    setActive(spec.dataset); setKind(spec.kind); setX(spec.x ?? ""); setY(spec.y ?? "");
    setAgg(spec.agg); setColor(spec.color ?? ""); setFilter(spec.filter ?? ""); setTitle(spec.title);
    setBaseChart({ id: chart.id, name: chart.name }); setError(null);
    form.current?.scrollIntoView({ block: "start" });
    titleInput.current?.focus({ preventScroll: true });
  };

  const create = async (e) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const body = { dataset: active, kind, agg, title };
      if (x) body.x = x;
      if (y) body.y = y;
      if (color) body.color = color;
      if (filter.trim()) body.filter = filter.trim();
      const result = await api.chartCreate(body);
      setRendered((r) => ({ ...r, [result.chart_id]: result }));
      notify(`${t("charts_created")} · ID ${result.chart_id}`);
      await loadCharts();
    } catch (e2) {
      setError(e2.message);
    } finally {
      setBusy(false);
    }
  };

  const remove = async (chartId) => {
    try {
      await api.chartDelete(chartId);
      setRendered((r) => {
        const next = { ...r };
        delete next[chartId];
        return next;
      });
      await loadCharts();
    } catch (e) {
      setError(e.message);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-lg font-semibold">{t("charts_title")}</h1>
      <p className="help max-w-3xl">{t("charts_png_help")}</p>

      {error && <div className="help" style={{ color: "var(--danger-ink)" }}>{error}</div>}

      {datasets.length === 0 ? (
        <EmptyState>{t("datasets_empty")}</EmptyState>
      ) : (
        <form ref={form} onSubmit={create} className="panel flex flex-col gap-3" data-testid="chart-form">
          <div className="text-[13px] font-semibold">{t("charts_builder")}</div>
          {baseChart && <p className="help break-words" role="status">{t("charts_base_loaded")} {baseChart.name} · ID {baseChart.id}. {t("charts_base_help")}</p>}
          <div className="grid grid-cols-1 gap-2 md:grid-cols-3">
            <div>
              <label className="label" htmlFor="chart-dataset">{t("nav_datasets")}</label>
              <select id="chart-dataset" className="field" value={active || ""} onChange={(e) => setActive(e.target.value)}>
                {datasets.map((d) => (
                  <option key={d.name} value={d.name}>{d.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="label" htmlFor="chart-kind">{t("charts_kind")}</label>
              <select id="chart-kind" className="field" value={kind} onChange={(e) => setKind(e.target.value)}>
                {CHART_KINDS.map((k) => (
                  <option key={k} value={k}>{k}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="label" htmlFor="chart-agg">{t("charts_agg")}</label>
              <select id="chart-agg" className="field" value={agg} onChange={(e) => setAgg(e.target.value)}>
                {AGGS.map((a) => (
                  <option key={a} value={a}>{a}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="label" htmlFor="chart-x">{t("charts_x")}</label>
              <select id="chart-x" className="field" value={x} onChange={(e) => setX(e.target.value)}>
                <option value="">—</option>
                {columnNames.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="label" htmlFor="chart-y">{t("charts_y")}</label>
              <select id="chart-y" className="field" value={y} onChange={(e) => setY(e.target.value)}>
                <option value="">—</option>
                {columnNames.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="label" htmlFor="chart-color">{t("charts_color")}</label>
              <select id="chart-color" className="field" value={color} onChange={(e) => setColor(e.target.value)}>
                <option value="">—</option>
                {columnNames.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </div>
          </div>
          <div>
            <label className="label" htmlFor="chart-row-filter">{t("charts_filter_label")}</label>
            <input id="chart-row-filter" className="field font-mono" value={filter} onChange={(e) => setFilter(e.target.value)}
              aria-describedby="chart-row-filter-help" placeholder={t("charts_filter_example")} />
            <p id="chart-row-filter-help" className="help mt-1">{t("charts_filter_help")}</p>
          </div>
          <div>
            <label className="label" htmlFor="chart-title">{t("common_name")}</label>
            <input ref={titleInput} id="chart-title" className="field" value={title} onChange={(e) => setTitle(e.target.value)} placeholder={`${active}: ${kind}`} />
          </div>
          <div>
            <button type="submit" className="btn btn-primary" disabled={busy} data-testid="chart-save">{t("charts_save")}</button>
          </div>
        </form>
      )}

      {target !== null && chartsLoaded && !charts.some((c) => c.id === target) && (
        <div className="help" role="status" data-testid="chart-open-missing">{t("charts_open_missing").replace("{id}", String(target))}</div>
      )}
      {charts.length === 0 ? (
        <EmptyState>{t("charts_empty")}</EmptyState>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2" data-testid="chart-list">
          {charts.map((c) => (
            <div key={c.id} className="panel-white flex flex-col gap-2" data-chart-id={c.id}
                 ref={c.id === target ? targetCard : undefined} tabIndex={c.id === target ? -1 : undefined}
                 aria-current={c.id === target ? "true" : undefined}
                 style={c.id === target ? { outline: "2px solid var(--accent)", outlineOffset: 2, scrollMarginTop: "8rem" } : undefined}>
              <div className="flex items-center justify-between">
                <div className="font-medium">{c.name}</div>
                <button type="button" className="btn-link text-xs" onClick={() => remove(c.id)}>{t("common_delete")}</button>
              </div>
              {rendered[c.id] && <p className="help break-words">{t("charts_filter_saved")}: <code className="break-all">{rendered[c.id].spec.filter || t("charts_filter_none")}</code></p>}
              {rendered[c.id] ? <VegaChart spec={rendered[c.id].vega_lite} /> : <div className="help">{t("common_loading")}</div>}
              <button type="button" className="btn btn-sm self-start" disabled={!rendered[c.id]?.spec}
                aria-label={`${t("charts_use_base")} · ${c.name} · ID ${c.id}`} onClick={() => useAsBase(c)}>{t("charts_use_base")}</button>
              <ChartDownload key={`${c.id}:${lang}`} chart={c} dataset={rendered[c.id]?.spec?.dataset} lang={lang} t={t} />
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
