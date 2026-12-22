import React, { useEffect, useMemo, useState } from "react";
import { useApp } from "./App.jsx";
import { formatNumber } from "./format.js";
import { Icon } from "./components/ui.jsx";

const GROUPS = [
  { es: "Trabajo", en: "Work", pages: ["sources", "quality", "charts", "dashboards", "story"] },
  { es: "Análisis", en: "Analysis", pages: ["lab", "models", "workbooks", "reconcile", "experiments", "scenarios", "process", "fabquote", "migrate"] },
];

/** The window: who we are and the modules on top, tables and sections on the left, the page in the middle. */
export default function Shell({ page, route, pages, children }) {
  const { t, lang, datasets } = useApp();
  const es = lang === "es";
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState("");
  const [modules, setModules] = useState(null);
  useEffect(() => { fetch("/api/modules").then((r) => r.json()).then((d) => setModules(d.modules), () => {}); }, []);
  useEffect(() => { setOpen(false); }, [route.page, route.param]);
  const calculation = !modules || modules.some((m) => m.id === "calculation" && m.enabled);
  const byPath = useMemo(() => Object.fromEntries(pages.map((p) => [p.path, p])), [pages]);
  const shown = datasets.filter((d) => d.name.toLowerCase().includes(filter.trim().toLowerCase()));
  const active = page.path === "datasets" ? route.param || datasets[0]?.name : null;
  const link = (path) => { const p = byPath[path]; return <a key={path} className="h-fila" href={`#/${path}`} aria-current={page.path === path ? "true" : undefined}><Icon d={p.icon} size={15} /><span className="h-crece">{t(p.labelKey)}</span></a>; };
  return (
    <div className="h-app" data-sin={page.own ? "" : "inspector"} data-ve={open ? "lateral" : undefined}>
      <header className="h-barra h-arriba">
        <button type="button" className="h-btn h-btn-0 h-btn-i ng-burger" aria-expanded={open} aria-label={es ? "Tablas y secciones" : "Tables and sections"} onClick={() => setOpen(!open)}><Icon d="M4 7h16M4 12h16M4 17h16" size={18} /></button>
        <a className="ng-brand" href="/data/"><i className="h-canal" /><b>Nightingale</b></a>
        <nav className="ng-modules" aria-label={es ? "Funciones" : "Modules"}>
          <a aria-current="true" href="/data/">{es ? "Datos" : "Data"}</a>
          {calculation && <a href="/calculation/">{es ? "Cálculo" : "Calculation"}</a>}
          <a href="/functions">{es ? "Funciones" : "Functions"}</a>
        </nav>
        <span className="h-crece" />
        <button type="button" className="ng-find" onClick={() => window.hoardGestures?.palette?.({})}><Icon d="M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13zM20 20l-4.6-4.6" size={15} /><span className="h-crece">{es ? "Buscar o hacer" : "Search or do"}</span><kbd className="h-tecl">Ctrl K</kbd></button>
        <span className="h-crece" />
      </header>
      <aside className="h-lateral h-panel" data-look="nav">
        <div className="ng-side-head"><span>{es ? "Tablas" : "Tables"}</span><a className="h-btn h-btn-0 h-btn-i h-btn-s" href="#/sources" aria-label={es ? "Traer datos" : "Bring data"} title={es ? "Traer datos" : "Bring data"}><Icon d="M12 5v14M5 12h14" size={15} /></a></div>
        {datasets.length > 12 && <input className="h-campo ng-side-filter" type="search" placeholder={es ? "Filtrar" : "Filter"} value={filter} onChange={(e) => setFilter(e.target.value)} />}
        <nav className="ng-tables" aria-label={es ? "Tablas" : "Tables"}>
          {shown.map((d) => (
            <a key={d.id} className="h-fila" href={`#/datasets/${encodeURIComponent(d.name)}`} aria-current={active === d.name ? "true" : undefined} data-testid={`table-${d.name}`}
              data-hoard-thing={`hoard://nightingale/dataset/${d.id}`} data-hoard-type="table" data-hoard-title={d.name} title={d.name}><span className="h-crece">{d.name}</span><small>{formatNumber(d.row_count, lang)}</small></a>
          ))}
          {!shown.length && <p className="ng-side-none">{datasets.length ? (es ? "Ninguna con ese nombre" : "None with that name") : es ? "Aún no hay tablas" : "No tables yet"}</p>}
        </nav>
        <nav className="ng-sections" aria-label={t("nav_sections")}>
          {GROUPS.map((g) => <React.Fragment key={g.en}><div className="ng-side-head"><span>{g[es ? "es" : "en"]}</span></div>{g.pages.map(link)}</React.Fragment>)}
          <hr />{["log", "settings"].map(link)}
          <div className="ng-phone"><hr />{calculation && <a className="h-fila" href="/calculation/"><span className="h-crece">{es ? "Cálculo" : "Calculation"}</span></a>}<a className="h-fila" href="/functions"><span className="h-crece">{es ? "Funciones" : "Functions"}</span></a></div>
        </nav>
      </aside>
      {children}
    </div>
  );
}
