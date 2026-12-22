import { useState } from "react";
import {
  Sigma, Database, Ruler, BarChart3, ScrollText, Bot, Settings as SettingsIcon, Menu,
} from "lucide-react";
import { useLang, useTheme } from "./hooks";
import { useCopilotContext } from "./copilot";
import type { DictKey } from "./i18n";
import { NotebookPage } from "./pages/NotebookPage";
import { DataPage } from "./pages/DataPage";
import { UnitsDatesPage } from "./pages/UnitsDatesPage";
import { StatisticsPage } from "./pages/StatisticsPage";
import { WorkLogPage } from "./pages/WorkLogPage";
import { ActivityPage } from "./pages/ActivityPage";
import { SettingsPage } from "./pages/SettingsPage";

type Tab = "notebook" | "data" | "units" | "stats" | "log" | "activity" | "settings";

const NAV: { id: Tab; icon: typeof Sigma; labelKey: DictKey }[] = [
  { id: "notebook", icon: Sigma, labelKey: "nav_notebook" },
  { id: "data", icon: Database, labelKey: "nav_data" },
  { id: "units", icon: Ruler, labelKey: "nav_units" },
  { id: "stats", icon: BarChart3, labelKey: "nav_stats" },
  { id: "log", icon: ScrollText, labelKey: "nav_log" },
  { id: "activity", icon: Bot, labelKey: "nav_activity" },
  { id: "settings", icon: SettingsIcon, labelKey: "nav_settings" },
];

export default function App() {
  const [lang, setLang, t] = useLang();
  const [theme, setTheme] = useTheme();
  const [tab, setTab] = useState<Tab>("notebook");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  useCopilotContext(tab, lang, theme);

  const activeLabel = t(NAV.find((n) => n.id === tab)!.labelKey);

  return (
    <div className="h-app" data-sin="inspector" data-ve={sidebarOpen ? "lateral" : undefined}>
      <header className="h-barra h-arriba">
        <button className="h-btn h-btn-0 h-btn-i menu-btn" onClick={() => setSidebarOpen((s) => !s)} aria-label={lang === "es" ? "Secciones" : "Sections"} aria-expanded={sidebarOpen}><Menu size={18} /></button>
        <a className="ng-brand" href="/calculation/"><i className="h-canal" /><b>Nightingale</b></a>
        <nav className="ng-modules" aria-label={lang === "es" ? "Funciones" : "Modules"}>
          <a href="/data/">{lang === "es" ? "Datos" : "Data"}</a><a href="/calculation/" aria-current="true">{lang === "es" ? "Cálculo" : "Calculation"}</a><a href="/functions">{lang === "es" ? "Funciones" : "Functions"}</a>
        </nav>
      </header>
      <aside className="h-lateral h-panel" id="sections">
        {NAV.map((item) => (
          <button key={item.id} className="h-fila" aria-current={tab === item.id ? "true" : undefined} onClick={() => { setTab(item.id); setSidebarOpen(false); }}>
            <item.icon size={15} /><span className="h-crece">{t(item.labelKey)}</span>
          </button>
        ))}
      </aside>
      <main className="h-centro">
        <div className="h-rueda content">
          <h1 className="page-title">{activeLabel}</h1>
          {tab === "notebook" && <NotebookPage t={t} />}
          {tab === "data" && <DataPage t={t} />}
          {tab === "units" && <UnitsDatesPage t={t} />}
          {tab === "stats" && <StatisticsPage t={t} />}
          {tab === "log" && <WorkLogPage t={t} />}
          {tab === "activity" && <ActivityPage t={t} />}
          {tab === "settings" && (
            <SettingsPage t={t} lang={lang} setLang={setLang} theme={theme} setTheme={setTheme} />
          )}
        </div>
      </main>
    </div>
  );
}
