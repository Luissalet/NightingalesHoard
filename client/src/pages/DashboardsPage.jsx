import React, { useEffect, useState } from "react";
import { familyTarget } from "../components/FamilyArrival.jsx";
import { api } from "../api.js";
import { useApp } from "../App.jsx";
import { Ask } from "../components/ui.jsx";
import Menu from "../sheet/Menu.jsx";
import VegaChart from "../components/VegaChart.jsx";
import LinkedText from "../components/LinkedText.jsx";
import { formatNumber } from "../format.js";
import { useCopilotActive, useCopilotRefresh } from "../copilot-hooks.js";
import { w } from "../words.js";

export default function DashboardsPage({ param }) {
  const { t, lang, datasets, notify } = useApp();
  const [dashboards, setDashboards] = useState([]);
  const [active, setActive] = useState(param ? Number(param) : null);
  const [detail, setDetail] = useState(null);
  const [adding, setAdding] = useState(false);
  const [menu, setMenu] = useState(null);
  const [ask, setAsk] = useState(null);
  const [charts, setCharts] = useState([]);
  const [kpiDataset, setKpiDataset] = useState("");
  const [kpiExpr, setKpiExpr] = useState("COUNT(*)");
  const [kpiLabel, setKpiLabel] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (param) setActive(Number(param));
  }, [param]);

  const loadList = async () => {
    try {
      const { dashboards } = await api.dashboardList();
      setDashboards(dashboards);
      if (!active && dashboards.length > 0) setActive(dashboards[0].id);
    } catch (e) {
      setError(e.message);
    }
  };
  const loadCharts = async () => {
    try {
      const { charts } = await api.chartList();
      setCharts(charts);
    } catch {
      /* charts optional */
    }
  };
  useEffect(() => {
    loadList();
    loadCharts();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const loadDetail = async (isCurrent = () => true) => {
    if (!active) return setDetail(null);
    try {
      const next = await api.dashboardGet(active);
      if (isCurrent()) {
        setDetail(next);
        setError(null);
      }
    } catch (e) {
      setError(e.message);
    }
  };
  useEffect(() => {
    let current = true;
    loadDetail(() => current);
    return () => { current = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  // the agent may have created, edited (typed actions) or undone dashboard changes: reload the list, charts and open one
  useCopilotRefresh(() => { loadList(); loadCharts(); loadDetail(); });
  useCopilotActive("dashboard", active);

  const create = async (name) => {
    setBusy(true);
    try {
      const r = await api.dashboardCreate({ name });
      notify(lang === "es" ? "Panel creado" : "Dashboard created");
      await loadList();
      setActive(r.dashboard_id);
    } catch (e2) {
      setError(e2.message);
    } finally {
      setBusy(false);
    }
  };

  // every edit below is one typed action (the same ones the MCP tool uses), so it lands in the history and can be undone
  const [history, setHistory] = useState(null);
  const loadHistory = async () => {
    if (!active) return setHistory(null);
    try {
      setHistory(await api.dashboardHistory(active));
    } catch {
      setHistory(null);
    }
  };
  useEffect(() => {
    loadHistory();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, detail]);

  const act = async (fn) => {
    try {
      await fn();
      await loadList();
      await loadDetail();
    } catch (e) {
      setError(e.message);
    }
  };
  const doAction = (action) => act(() => api.dashboardAction(active, action));
  const move = (item, delta, index) => doAction({ type: "move_item", item_id: item.id, to_index: index + delta });
  const editExpr = (item) => {
    setAsk({ title: t("dash_edit_expr"), value: item.expr, mono: true, save: lang === "es" ? "Guardar" : "Save", onSave: (expr) => doAction({ type: "update_item", item_id: item.id, set: { expr } }) });
  };
  const renameDashboard = () => {
    setAsk({ title: t("dash_rename"), value: detail?.name || "", save: lang === "es" ? "Guardar" : "Save", onSave: (name) => doAction({ type: "set_name", name }) });
  };

  const columns = detail?.layout?.columns || 3;

  const addChartItem = async (id) => {
    if (!active) return;
    try {
      await api.dashboardAddItem(active, { type: "chart", chart_id: Number(id) });
      await loadDetail();
    } catch (e) {
      setError(e.message);
    }
  };

  const addKpiItem = async () => {
    if (!active || !kpiDataset || !kpiExpr) return;
    try {
      await api.dashboardAddItem(active, { type: "kpi", dataset: kpiDataset, expr: kpiExpr, label: kpiLabel || kpiExpr });
      setKpiExpr("COUNT(*)");
      setKpiLabel("");
      await loadDetail();
    } catch (e) {
      setError(e.message);
    }
  };

  const es = lang === "es";
  const itemMenu = (item, i, e) => { const b = e.currentTarget.getBoundingClientRect(); setMenu({ x: b.right - 200, y: b.bottom + 4, label: item.title || item.label, items: [
    { label: t("dash_up"), disabled: i === 0, run: () => move(item, -1, i) }, { label: t("dash_down"), disabled: i === detail.items.length - 1, run: () => move(item, 1, i) },
    ...[1, 2, 3, 4].filter((n) => n <= columns).map((n) => ({ label: `${es ? "Ancho" : "Width"} ${n}`, detail: Math.min(item.span || (item.type === "kpi" ? 1 : 2), columns) === n ? "✓" : "", run: () => doAction({ type: "update_item", item_id: item.id, set: { span: n } }) })),
    item.type === "kpi" && { label: t("dash_edit_expr"), run: () => editExpr(item) }, "-", { label: t("dash_remove"), danger: true, run: () => doAction({ type: "remove_item", item_id: item.id }) }] }); };
  return <>
    <main className="h-centro">
      <div className="h-herr ng-tools" data-testid="dashboard-toolbar" {...(detail ? familyTarget(detail.dashboard_id, detail.name) : {})}>
        {dashboards.length > 0 && <select className="h-sel ng-which" aria-label={t("dashboards_title")} value={active || ""} onChange={(e) => setActive(Number(e.target.value))}>{dashboards.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select>}
        {detail && <button type="button" className="h-btn h-btn-0" onClick={renameDashboard} data-testid="dashboard-rename">{t("dash_rename")}</button>}
        <span className="h-crece" />
        {detail && <>
          <div className="h-seg" role="group" aria-label={es ? "Columnas" : "Columns"} data-testid="dashboard-columns">{[1, 2, 3, 4].map((n) => <button key={n} type="button" aria-pressed={columns === n} onClick={() => doAction({ type: "set_layout", columns: n })}>{n}</button>)}</div>
          <button type="button" className="h-btn h-btn-0" disabled={!detail.can_undo} onClick={() => act(() => api.dashboardUndo(active))} data-testid="dashboard-undo">{t("dash_undo")}</button>
          <button type="button" className="h-btn h-btn-0" disabled={!detail.can_redo} onClick={() => act(() => api.dashboardRedo(active))} data-testid="dashboard-redo">{t("dash_redo")}</button>
          <button type="button" className="h-btn" aria-pressed={adding} onClick={() => setAdding(!adding)} data-testid="dashboard-add">{t("dashboards_add_item")}</button></>}
        <a href="#/dashboards-code" className="h-btn" data-testid="dashboards-code-tab">{t("dashboards_code_tab")}</a>
        <button type="button" className={`h-btn${dashboards.length ? "" : " h-btn-1"}`} disabled={busy} onClick={() => setAsk({ title: es ? "Nuevo panel" : "New dashboard", label: t("common_name"), save: t("common_create"), onSave: create })} data-testid="dashboard-create">{es ? "Nuevo panel" : "New dashboard"}</button>
      </div>
      {error && <div className="h-aviso ng-wrong" role="alert"><span className="h-crece">{error}</span><button type="button" className="h-btn h-btn-0 h-btn-s" onClick={() => setError(null)}>{es ? "Cerrar" : "Close"}</button></div>}
      <div className="h-rueda ng-page">
        {dashboards.length === 0 && <div className="h-vacio"><b>{t("dashboards_empty")}</b></div>}
        {detail && <div className="ng-board" data-testid="dashboard-grid" style={{ "--cols": columns }}>
          {(detail.items || []).map((item, i) => (
            <section key={item.id || i} className="ng-tile" data-kind={item.type} data-testid={item.type === "kpi" ? "dashboard-kpi" : "dashboard-chart"} style={{ "--span": Math.min(item.span || (item.type === "kpi" ? 1 : 2), columns) }}
              {...(item.type === "chart" ? { "data-hoard-thing": `hoard://nightingale/chart/${item.chart_id}`, "data-hoard-type": "image", "data-hoard-title": item.chart?.name, tabIndex: 0 } : {})}>
              <header><LinkedText as="b" text={item.title || item.label || item.chart?.name || item.expr} lang={lang} />
                <button type="button" className="h-btn h-btn-0 h-btn-i h-btn-s" aria-label={`${es ? "Acciones de" : "Actions for"} ${item.title || item.label || item.chart?.name}`} onClick={(e) => itemMenu(item, i, e)} data-testid="dashboard-item-controls">…</button></header>
              {item.type === "kpi" ? <div className="stat-number" title={item.expr}>{item.error ? "—" : formatNumber(item.value, lang)}</div> : item.chart ? <VegaChart spec={item.chart.vega_lite} /> : <p className="help">{es ? "El gráfico ya no existe" : "The chart is gone"}</p>}
            </section>))}
          {!detail.items?.length && <div className="h-vacio"><b>{es ? "El panel está vacío" : "The dashboard is empty"}</b><button type="button" className="h-btn h-btn-1" onClick={() => setAdding(true)}>{t("dashboards_add_item")}</button></div>}
        </div>}
      </div>
    </main>
    {adding && detail && <aside className="h-inspector h-panel" data-open="" data-shown="">
      <div className="h-panel-cab"><span className="h-crece">{t("dashboards_add_item")}</span><button type="button" className="h-btn h-btn-0 h-btn-s" onClick={() => setAdding(false)}>{es ? "Cerrar" : "Close"}</button></div>
      <div className="h-rueda ng-form">
        <h3>{es ? "Gráfico guardado" : "Saved chart"}</h3>
        {charts.length ? charts.map((c) => <button key={c.id} type="button" className="h-fila" onClick={() => addChartItem(c.id)} data-testid="dashboard-add-chart"><span className="h-crece">{c.name}</span><small>{es ? "Añadir" : "Add"}</small></button>) : <a className="h-btn" href="#/charts">{es ? "Hacer un gráfico" : "Make a chart"}</a>}
        <h3>{es ? "Cifra" : "Figure"}</h3>
        <label className="ng-line"><span>{es ? "Tabla" : "Table"}</span><select className="field" value={kpiDataset} onChange={(e) => setKpiDataset(e.target.value)}><option value="" />{datasets.map((d) => <option key={d.name} value={d.name}>{d.name}</option>)}</select></label>
        <label className="ng-line"><span>{es ? "Cálculo" : "Calculation"}</span><input className="field mono" placeholder="sum(importe)" value={kpiExpr} onChange={(e) => setKpiExpr(e.target.value)} spellCheck={false} /></label>
        <label className="ng-line"><span>{t("common_name")}</span><input className="field" value={kpiLabel} onChange={(e) => setKpiLabel(e.target.value)} /></label>
        <div className="h-pie"><button type="button" className="h-btn h-btn-1" disabled={!kpiDataset || !kpiExpr.trim()} onClick={addKpiItem} data-testid="dashboard-add-kpi">{es ? "Añadir cifra" : "Add figure"}</button></div>
        <h3>{t("dash_history")}</h3>
        <div data-testid="dashboard-history">{(!history || history.actions.length === 0) && <p className="help">{t("dash_history_empty")}</p>}
          {history && [...history.actions].reverse().map((a) => <p key={a.action_id} className="help" data-undone={a.undone || undefined}>{a.summary}</p>)}</div>
      </div>
    </aside>}
    {menu && <Menu {...menu} onClose={() => setMenu(null)} />}
    {ask && <Ask {...ask} onClose={() => setAsk(null)} />}
  </>;
}
