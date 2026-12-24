import React, { useEffect, useMemo, useRef, useState } from "react";
import { familyTarget } from "../components/FamilyArrival.jsx";
import { api } from "../api.js";
import { useApp } from "../App.jsx";
import { EmptyState, Modal } from "../components/ui.jsx";
import DataGrid from "../components/DataGrid.jsx";
import ColumnProfilePopover from "../components/ColumnProfilePopover.jsx";
import StepToolbar from "../components/StepToolbar.jsx";
import RecipePanel from "../components/RecipePanel.jsx";
import TableFix from "../components/TableFix.jsx";
import LinkPanel from "../components/LinkPanel.jsx";
import Proposals from "../components/Proposals.jsx";
import VersionComparison from "../components/VersionComparison.jsx";
import DatasetExport from "../components/DatasetExport.jsx";
import WorkbookExport from "../components/WorkbookExport.jsx";
import ColumnFrequencies from "../components/ColumnFrequencies.jsx";
import { OntologyPanel, TermBadge, termsByColumn, useOntology } from "../components/OntologyHints.jsx";
import DatasetDerivatives from "../components/Derivatives.jsx";
import FamilyRelated, { showsRelated } from "../components/FamilyRelated.jsx";
import { formatNumber } from "../format.js";
import { useCopilotActive, useCopilotRefresh } from "../copilot-hooks.js";

export default function DatasetsPage({ param, route }) {
  const revision = route?.query.get("revision");
  if (revision) return <DatasetRevision key={param + ":" + revision} name={param} revision={revision} />;
  return <LiveDatasetPage param={param} />;
}

function RevisionChanges({ name, revision, lang }) {
  const es = lang === "es";
  const [offset, setOffset] = useState(0);
  const [result, setResult] = useState(null);

  useEffect(() => {
    let current = true;
    api.datasetRevisionChanges(name, revision, offset).then(
      (value) => { if (current) setResult({ offset, value }); },
      (error) => { if (current) setResult({ offset, error: error.message }); },
    );
    return () => { current = false; };
  }, [name, revision, offset]);

  if (result?.offset !== offset) return <p role="status">{es ? "Comparando revisiones…" : "Comparing revisions…"}</p>;
  if (result.error) return <p role="alert">{result.error}</p>;
  const value = result.value;
  if (value.status !== "compared") return <p role="status">{value.status === "row_key_changed"
    ? (es ? "La clave de fila ha cambiado entre revisiones." : "The row key changed between revisions.")
    : (es ? "Todavía no hay una revisión anterior con clave de fila." : "There is no earlier revision with a row key yet.")}</p>;
  const labels = es ? { added: "Altas", removed: "Bajas", changed: "Cambios" }
    : { added: "Added", removed: "Removed", changed: "Changed" };

  return <section className="flex min-w-0 flex-col gap-3">
    <div className="flex flex-wrap items-center gap-2">
      <a className="btn-link" href={`#/datasets/${encodeURIComponent(name)}?revision=${value.before.id}`}>v{value.before.version}</a>
      <span className="help">{es ? "comparada con" : "compared with"} v{value.after.version} · {value.row_key}</span>
    </div>
    <p role="status">{Object.entries(labels).map(([key, label]) => `${label} ${value.counts[key]}`).join(" · ")}</p>
    {!!value.schema_changes.length && <div>
      <p className="font-semibold">{es ? "Cambios de columnas" : "Column changes"}</p>
      <ul className="help">{value.schema_changes.map((col) =>
        <li key={col.column}>{col.column}: {col.before ?? "—"} → {col.after ?? "—"}</li>)}</ul>
    </div>}
    {!value.rows.length && <p className="help">{es ? "No hay diferencias en las filas comparables." : "There are no differences in comparable rows."}</p>}
    {!!value.rows.length && <ul className="divide-y">
      {value.rows.map((row) => <li className="py-2 break-all" key={row.key}>
        <strong>{row.key}</strong> <span className="help">{labels[row.status]}</span>
        <dl>{row.cells.map((cell) => <React.Fragment key={cell.column}>
          <dt className="mt-1 text-[13px]">{cell.column}</dt>
          <dd className="text-[13px]">{cell.before ?? "—"} → {cell.after ?? "—"}</dd>
        </React.Fragment>)}</dl>
      </li>)}
    </ul>}
    <div className="flex flex-wrap gap-2">
      {offset > 0 && <button className="btn btn-sm" onClick={() => setOffset(Math.max(0, offset - 50))}>{es ? "Anterior" : "Previous"}</button>}
      {value.next_offset !== null && <button className="btn btn-sm" onClick={() => setOffset(value.next_offset)}>{es ? "Siguiente" : "Next"}</button>}
    </div>
  </section>;
}

function DatasetRevision({ name, revision }) {
  const { lang } = useApp();
  const es = lang === "es";
  const [result, setResult] = useState(null);
  const [comparing, setComparing] = useState(false);

  useEffect(() => {
    let current = true;
    api.datasetRevision(name, revision).then(
      (value) => { if (current) setResult({ value }); },
      (error) => { if (current) setResult({ error: error.message }); },
    );
    return () => { current = false; };
  }, [name, revision]);

  const preview = result?.value;
  return (
    <section className="panel flex min-w-0 flex-col gap-3" {...(preview ? familyTarget(name, name) : {})}>
      <div className="flex flex-wrap gap-2">
        <h1 className="font-semibold break-words">{name}</h1>
        <a className="btn btn-sm" href={`#/datasets/${encodeURIComponent(name)}`}>{es ? "Abrir versión actual" : "Open current version"}</a>
      </div>
      {!result && <p role="status">{es ? "Cargando revisión…" : "Loading revision…"}</p>}
      {result?.error && <p role="alert">{result.error}</p>}
      {preview && <>
        <p className="help">v{preview.version} · {preview.row_count_total} {es ? "filas" : "rows"}</p>
        <button type="button" className="btn btn-sm self-start" aria-expanded={comparing} onClick={() => setComparing(!comparing)}>
          {comparing ? (es ? "Volver a las filas" : "Back to rows") : (es ? "Comparar con la anterior" : "Compare with previous")}
        </button>
        {comparing ? <RevisionChanges name={name} revision={revision} lang={lang} />
          : <DataGrid rows={preview.rows} columns={preview.columns} lang={lang} />}
      </>}
    </section>
  );
}

function LiveDatasetPage({ param }) {
  const { t, lang, datasets, refreshDatasets, notify } = useApp();
  const relatedJump = useRef(null);
  const [active, setActive] = useState(param || null);
  const [tab, setTab] = useState("preview");
  const [preview, setPreview] = useState(null);
  const [profile, setProfile] = useState(null);
  const [profileColumn, setProfileColumn] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [deleteDeps, setDeleteDeps] = useState(null);
  const [deleting, setDeleting] = useState(false);
  const [refreshQuality, setRefreshQuality] = useState(null);
  const [stamp, setStamp] = useState(0); // a cell written can leave the version number as it was

  useEffect(() => {
    if (!active && datasets.length > 0) setActive(datasets[0].name);
  }, [datasets, active]);
  useEffect(() => {
    if (param) setActive(param);
  }, [param]);

  const dataset = datasets.find((d) => d.name === active);

  const loadPreview = async () => {
    if (!active) return;
    setBusy(true);
    try {
      const p = await api.preview(active, undefined, 200);
      setPreview(p);
      setError(null);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  const loadProfile = async () => {
    if (!active) return;
    try {
      const p = await api.profile(active);
      setProfile(p);
    } catch (e) {
      setError(e.message);
    }
  };

  useEffect(() => {
    setPreview(null);
    setProfile(null);
    setProfileColumn(null);
    if (active) {
      loadPreview();
      loadProfile();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, dataset?.current_version]);

  useEffect(() => setRefreshQuality(null), [active]);
  useCopilotActive("dataset", active);
  // an agent turn may have changed the rows or the profile: reload them in place (the dataset list reloads in App)
  useCopilotRefresh(() => { if (active && !busy) { loadPreview(); loadProfile(); } });

  const onTableChanged = async () => {
    await refreshDatasets();
    setStamp((n) => n + 1);
    await loadPreview();
    await loadProfile();
  };

  const onStepApplied = async () => {
    await refreshDatasets();
    notify("Step applied");
  };

  const openDeleteConfirm = async () => {
    if (!active) return;
    try {
      const deps = await api.datasetDependents(active);
      setDeleteDeps(deps);
    } catch (e) {
      setError(e.message);
    }
  };

  const confirmDelete = async () => {
    if (!active) return;
    setDeleting(true);
    try {
      await api.datasetDelete(active, true);
      setDeleteDeps(null);
      setActive(null);
      await refreshDatasets();
      notify(t("datasets_deleted"));
    } catch (e) {
      setError(e.message);
    } finally {
      setDeleting(false);
    }
  };

  const refreshSource = async () => {
    if (!active || busy) return;
    setBusy(true);
    setRefreshQuality(null);
    try {
      const result = await api.refresh(active);
      await refreshDatasets();
      setRefreshQuality(result.quality || null);
      setStamp((n) => n + 1);
      await loadPreview();
      notify(lang === "es" ? "Datos actualizados" : "Data refreshed");
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const columnList = useMemo(() => dataset?.columns || [], [dataset]);
  const ontology = useOntology(active, dataset?.current_version);
  const terms = useMemo(() => termsByColumn(ontology), [ontology]);
  const badges = useMemo(() => Object.fromEntries(Object.entries(terms).map(([column, hint]) => [
    column, <TermBadge key={column} hint={hint} lang={lang} t={t} />,
  ])), [terms, lang, t]);

  if (datasets.length === 0) {
    return (
      <div className="flex flex-col gap-4">
        <h1 className="text-lg font-semibold">{t("datasets_title")}</h1>
        <EmptyState>{t("datasets_empty")}</EmptyState>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex min-w-0 flex-wrap items-center gap-3" {...(dataset ? familyTarget(dataset.name, dataset.name) : {})}>
        <h1 className="text-lg font-semibold">{t("datasets_title")}</h1>
        <select className="field max-w-full" style={{ width: "auto" }} value={active || ""} onChange={(e) => setActive(e.target.value)} data-testid="dataset-select">
          {datasets.map((d) => (
            <option key={d.name} value={d.name}>{d.name}</option>
          ))}
        </select>
        {dataset && (
          <span className="help" data-hoard-thing={`hoard://nightingale/dataset/${dataset.id}`} data-hoard-type="table" data-hoard-title={dataset.name}>
            <span className="chip chip-accent">v{dataset.current_version}</span>{" "}
            <span className="num">{formatNumber(dataset.row_count, lang)}</span> {t("common_rows")} ·{" "}
            <span className="num">{dataset.columns?.length}</span> {t("common_columns")}
          </span>
        )}
        <div ref={relatedJump} />
        {active && (
          <a className="btn btn-sm ml-auto" href={`#/lab/explore/${encodeURIComponent(active)}`} data-testid="dataset-open-in-lab">
            {t("lab_open_in_lab")}
          </a>
        )}
        <button type="button" className="btn btn-sm" disabled={busy} onClick={refreshSource}
                data-testid="dataset-refresh-source">
          {t("common_refresh")}
        </button>
        <button type="button" className="btn btn-sm" onClick={openDeleteConfirm} data-testid="dataset-delete-open">
          {t("datasets_delete")}
        </button>
      </div>

      {dataset && <LinkPanel key={`link:${active}`} dataset={active} version={dataset.current_version} stamp={stamp} lang={lang} />}
      {dataset && <Proposals key={`proposals:${active}`} uri={`hoard://nightingale/dataset/${dataset.id}`} dataset={active} stamp={stamp} onChanged={onTableChanged} lang={lang} />}
      {dataset && <DatasetDerivatives key={`derivatives:${active}:${dataset.current_version}`} dataset={active} lang={lang} />}
      {dataset && <DatasetExport key={`${active}:${dataset.current_version}`} dataset={active} version={dataset.current_version} rowCount={dataset.row_count} lang={lang} />}
      {dataset && <WorkbookExport key={`workbook:${active}:${dataset.current_version}`} dataset={active} version={dataset.current_version} lang={lang} />}

      {refreshQuality && (
        <section className="panel text-[13px]" aria-live="polite" data-testid="dataset-refresh-quality">
          {refreshQuality.error ? (
            <p>{lang === "es" ? "Datos actualizados; no se pudieron ejecutar las reglas:" : "Data refreshed; quality rules could not run:"} {refreshQuality.error}</p>
          ) : (
            <>
              <strong>{lang === "es" ? "Calidad tras actualizar" : "Quality after refresh"}: {refreshQuality.passed_rules}/{refreshQuality.checked_rules}</strong>
              {refreshQuality.failed_rules.map((rule) => (
                <p key={rule.rule_id} className="mt-2">
                  {rule.name}: {formatNumber(rule.failed, lang)} {lang === "es" ? "filas fallidas" : "failing rows"}
                  {rule.sample?.[0] && <span className="help"> · {JSON.stringify(rule.sample[0])}</span>}
                </p>
              ))}
            </>
          )}
        </section>
      )}

      {deleteDeps && (
        <Modal title={t("datasets_delete_confirm_title")} onClose={() => setDeleteDeps(null)}>
          <p className="help mb-3">{t("datasets_delete_confirm_body")}</p>
          {deleteDeps.has_dependents && (
            <div className="mb-3 rounded-md border p-3 text-[13px]" style={{ background: "var(--danger-bg)", color: "var(--danger-ink)", borderColor: "var(--danger-line)" }}>
              <div className="mb-1 font-semibold">{t("datasets_delete_dependents_warning")}</div>
              <ul className="list-disc pl-4">
                {deleteDeps.charts.length > 0 && <li>{deleteDeps.charts.length} {t("datasets_delete_dependents_charts")}: {deleteDeps.charts.map((c) => c.name).join(", ")}</li>}
                {deleteDeps.dashboards.length > 0 && <li>{deleteDeps.dashboards.length} {t("datasets_delete_dependents_dashboards")}: {deleteDeps.dashboards.map((d) => d.name).join(", ")}</li>}
                {deleteDeps.models.length > 0 && <li>{deleteDeps.models.length} {t("datasets_delete_dependents_models")}: {deleteDeps.models.map((m) => m.name).join(", ")}</li>}
              </ul>
            </div>
          )}
          <div className="flex justify-end gap-2">
            <button type="button" className="btn btn-sm" onClick={() => setDeleteDeps(null)}>{t("common_cancel")}</button>
            <button type="button" className="btn btn-sm btn-danger" disabled={deleting} onClick={confirmDelete} data-testid="dataset-delete-confirm">
              {t("datasets_delete_confirm_button")}
            </button>
          </div>
        </Modal>
      )}

      {error && <div className="help" style={{ color: "var(--danger-ink)" }}>{error}</div>}

      {dataset && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_300px]">
          <div className="flex min-w-0 flex-col gap-4">
            <StepToolbar dataset={active} columns={columnList} datasets={datasets} onApplied={onStepApplied} lang={lang} t={t} />
            <ColumnFrequencies key={`frequencies:${active}:${dataset.current_version}`} dataset={active} version={dataset.current_version} columns={columnList} lang={lang} />
            <OntologyPanel ontology={ontology} lang={lang} t={t} />

            <div className="seg max-w-full flex-wrap self-start" role="tablist">
              <button type="button" aria-pressed={tab === "preview"} onClick={() => setTab("preview")}>{t("datasets_preview_tab")}</button>
              <button type="button" aria-pressed={tab === "fix"} onClick={() => setTab("fix")} data-testid="tab-fix">{lang === "es" ? "Corregir" : "Correct"}</button>
              <button type="button" aria-pressed={tab === "profile"} onClick={() => setTab("profile")}>{t("datasets_profile_tab")}</button>
              <button type="button" aria-pressed={tab === "compare"} onClick={() => setTab("compare")}>{t("versions_compare")}</button>
            </div>

            {tab === "preview" && preview && (
              <div style={{ position: "relative" }}>
                <DataGrid
                  columns={preview.columns.map((c) => ({ name: c.name, type: c.type }))}
                  rows={preview.rows}
                  onHeaderClick={(name) => setProfileColumn(name === profileColumn ? null : name)}
                  activeColumn={profileColumn}
                  lang={lang}
                  badges={badges}
                />
                {profileColumn && profile && (
                  <ColumnProfilePopover
                    column={profileColumn}
                    entry={profile.profile?.[profileColumn]}
                    onClose={() => setProfileColumn(null)}
                  />
                )}
              </div>
            )}
            {tab === "preview" && !preview && !busy && <EmptyState>{t("common_loading")}</EmptyState>}

            {tab === "fix" && <TableFix key={`fix:${active}`} dataset={active} version={dataset.current_version} stamp={stamp} onChanged={onTableChanged} t={t} lang={lang} />}
            {tab === "compare" && <VersionComparison dataset={active} currentVersion={dataset.current_version} versionCount={dataset.version_count} t={t} lang={lang} />}
            {tab === "profile" && profile && (
              <div className="panel-white overflow-auto">
                <table className="w-full border-collapse text-[12.5px]">
                  <thead>
                    <tr>
                      {(lang === "es" ? ["Columna", "Tipo", "Nulos %", "Distintos", "Mínimo", "Máximo", "Media"] : ["Column", "Type", "Nulls %", "Distinct", "Min", "Max", "Mean"]).map((h) => (
                        <th key={h} className="border-b p-1.5 text-left" style={{ borderColor: "var(--line)" }}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {profile.columns.map((c) => {
                      const entry = profile.profile?.[c.name] || {};
                      return (
                        <tr key={c.name} className="cursor-pointer hover:opacity-80" onClick={() => setProfileColumn(c.name)}>
                          <td className="border-b p-1.5 font-medium" style={{ borderColor: "var(--line)" }}>{c.name}{badges[c.name]}</td>
                          <td className="border-b p-1.5" style={{ borderColor: "var(--line)" }}>{c.type}</td>
                          <td className="num border-b p-1.5" style={{ borderColor: "var(--line)" }}>{entry.nulls_pct ?? "—"}</td>
                          <td className="num border-b p-1.5" style={{ borderColor: "var(--line)" }}>{entry.distinct_approx ?? "—"}</td>
                          <td className="num border-b p-1.5" style={{ borderColor: "var(--line)" }}>{typeof entry.min === "number" ? formatNumber(entry.min, lang) : entry.min ?? "—"}</td>
                          <td className="num border-b p-1.5" style={{ borderColor: "var(--line)" }}>{typeof entry.max === "number" ? formatNumber(entry.max, lang) : entry.max ?? "—"}</td>
                          <td className="num border-b p-1.5" style={{ borderColor: "var(--line)" }}>{entry.mean !== undefined ? formatNumber(entry.mean, lang) : "—"}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <RecipePanel
            dataset={active}
            currentVersion={dataset.current_version}
            versionCount={dataset.version_count}
            stamp={stamp}
            onCompare={() => setTab("compare")}
            onChanged={onTableChanged}
            t={t}
            lang={lang}
          />
          {showsRelated(ontology) && <FamilyRelated key={active + ":" + dataset.current_version} dataset={active} id={dataset.id} lang={lang} jumpTarget={relatedJump} />}
        </div>
      )}
    </div>
  );
}
