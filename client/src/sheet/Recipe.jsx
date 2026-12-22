import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { displaySource, formatNumber } from "../format.js";
import { StepFieldsGrid, STEP_FIELDS, buildParams, paramsToValues } from "../components/StepToolbar.jsx";
import JoinCoverage from "../components/JoinCoverage.jsx";
import Menu from "./Menu.jsx";
import { plainly } from "./FormulaBar.jsx";
import { stepDetail, stepName } from "./words.js";
import { w } from "../words.js";

/** The steps of a table, in order: each one can be changed, moved or taken out, and the rest is worked out again. */
export default function Recipe({ dataset, steps, versionCount, version, lineage, lang, t, busy, draft, pending, currentChange, onPick, onEdit, onAct, onOpenVersion, onExportSql, onReplay }) {
  const es = lang === "es";
  const [menu, setMenu] = useState(null);
  const later = versionCount - 1 - version;
  const proposed = pending.filter((c) => c.path.startsWith("steps/"));
  const byStep = (id) => proposed.filter((c) => decodeURIComponent(c.path.split("/")[1]) === id);
  return (
    <div className="ng-recipe" data-testid="recipe-panel">
      {lineage?.source && <div className="ng-source" title={lineage.source.path}><span>{es ? "Sale de" : "From"}</span><b>{displaySource(lineage.source.path)}</b></div>}
      <ol data-testid="recipe-steps">
        {steps.map((s, i) => {
          const marks = byStep(s.step_id);
          return (
            <li key={s.step_id || s.version} aria-current={draft?.id === s.step_id ? "step" : undefined} data-mark={marks.length ? (marks.some((c) => c.id === currentChange) ? "now" : "yes") : undefined}>
              <span className="ng-step-n">{i}</span>
              <button type="button" className="ng-step" onClick={() => (marks.length ? onPick(marks[0].id) : s.op !== "ingest" && s.op !== "edit" ? onEdit(s, i) : undefined)}>
                <b>{stepName(s.op, lang)}</b>
                {marks.filter((c) => c.op !== "delete").map((c) => <span key={c.id} className="ng-step-change"><s>{String(c.before ?? "")}</s> <ins>{String(c.after ?? "")}</ins></span>)}
                {!marks.some((c) => c.op !== "delete") && <span data-gone={marks.length ? "" : undefined}>{s.op === "ingest" ? `${formatNumber(s.row_count, lang)} ${es ? "filas" : "rows"}` : stepDetail(s.op, s.params, lang)}</span>}
              </button>
              {i > 0 && <button type="button" className="h-btn h-btn-0 h-btn-i h-btn-s" aria-label={`${es ? "Más sobre el paso" : "More about step"} ${i}`} disabled={busy}
                onClick={(e) => { const b = e.currentTarget.getBoundingClientRect(); setMenu({ x: b.right - 196, y: b.bottom + 4, s, i }); }}>…</button>}
            </li>
          );
        })}
        {proposed.filter((c) => c.op === "insert").map((c) => (
          <li key={c.id} data-mark={c.id === currentChange ? "now" : "yes"}>
            <span className="ng-step-n">+</span>
            <button type="button" className="ng-step" onClick={() => onPick(c.id)}><b>{stepName(c.after.op, lang)}</b><span><ins>{stepDetail(c.after.op, c.after.params || {}, lang)}</ins></span></button>
          </li>
        ))}
      </ol>
      {later > 0 && <div className="ng-later">{es ? (later === 1 ? "1 paso deshecho" : `${later} pasos deshechos`) : `${later} undone`}<button type="button" className="h-btn h-btn-0 h-btn-s" onClick={() => onOpenVersion(versionCount - 1)}>{t("common_redo")}</button></div>}
      <div className="ng-recipe-foot">
        <button type="button" className="h-btn h-btn-0 h-btn-s" onClick={onExportSql} data-testid="recipe-export">{es ? "Ver SQL" : "View SQL"}</button>
        {lineage?.source && <button type="button" className="h-btn h-btn-0 h-btn-s" disabled={busy} onClick={onReplay} data-testid="recipe-replay">{es ? "Leer la fuente otra vez" : "Read the source again"}</button>}
      </div>
      {menu && <Menu x={menu.x} y={menu.y} label={stepName(menu.s.op, lang)} onClose={() => setMenu(null)} items={[
        menu.s.op !== "edit" && { label: es ? "Cambiar" : "Change", run: () => onEdit(menu.s, menu.i) },
        { label: es ? "Ver la tabla hasta aquí" : "See the table up to here", run: () => onOpenVersion(menu.s.version) },
        { label: es ? "Subir" : "Move up", disabled: menu.i < 2, run: () => onAct("up", menu.i) },
        { label: es ? "Bajar" : "Move down", disabled: menu.i >= steps.length - 1, run: () => onAct("down", menu.i) },
        "-", { label: es ? "Quitar el paso" : "Remove step", danger: true, run: () => onAct("remove", menu.i) }]} />}
    </div>
  );
}

/** The fields of one step. What it would do is painted on the grid while they are filled in. */
export function StepEditor({ draft, onChange, columns, datasets, dataset, lang, t, result, error, busy, onApply, onCancel }) {
  const es = lang === "es";
  const fields = STEP_FIELDS[draft.op] || [];
  const info = result;
  const changed = info?.mapped ? Object.values(info.changed).reduce((a, b) => a + b, 0) : 0;
  return (
    <form className="ng-editor-step" data-testid="step-toolbar" onSubmit={(e) => { e.preventDefault(); onApply(); }}>
      <div className="h-panel-cab">{stepName(draft.op, lang)}</div>
      <StepFieldsGrid fields={fields} values={draft.values} setField={(name, v) => onChange({ ...draft, values: { ...draft.values, [name]: v } })} columnNames={columns.map((c) => c.name)} datasets={datasets} t={t} />
      {draft.op === "join" && <JoinCoverage dataset={dataset} otherDataset={draft.values.other_dataset} keys={draft.values.on} datasets={datasets} lang={lang} t={t} />}
      <div className="ng-effect" data-testid="step-preview-result" aria-live="polite">
        {error ? <span className="h-error" role="alert" title={error}>{plainly(error, es)}</span> : info ? <>
          {info.mapped && changed > 0 && <span>{formatNumber(changed, lang)} {changed === 1 ? (es ? "celda cambia" : "cell changes") : es ? "celdas cambian" : "cells change"}</span>}
          {info.removed_rows > 0 && <span>{formatNumber(info.removed_rows, lang)} {info.removed_rows === 1 ? (es ? "fila se va" : "row goes") : es ? "filas se van" : "rows go"}</span>}
          {info.added.length > 0 && info.mapped && <span>{es ? "Columna nueva" : "New column"}: {info.added.join(", ")}</span>}
          {info.removed.length > 0 && info.mapped && <span>{es ? "Se quita" : "Drops"}: {info.removed.join(", ")}</span>}
          {!info.mapped && <span>{formatNumber(info.row_count, lang)} {es ? "filas y" : "rows and"} {info.columns.length} {es ? "columnas en lugar de" : "columns instead of"} {formatNumber(info.row_count_before, lang)}</span>}
          {info.mapped && !changed && !info.removed_rows && !info.added.length && !info.removed.length && <span>{es ? "No cambia nada" : "Nothing changes"}</span>}
        </> : null}
      </div>
      <div className="h-pie">
        <button type="button" className="h-btn h-btn-0" onClick={onCancel}>{es ? "Cancelar" : "Cancel"}</button>
        <button type="submit" className="h-btn h-btn-1" disabled={busy || !!error || !info} data-testid="step-apply">{draft.id ? (es ? "Cambiar el paso" : "Change step") : es ? "Aplicar" : "Apply"}</button>
      </div>
    </form>
  );
}

export function draftOf(step) {
  return { id: step.step_id, op: step.op, values: paramsToValues(step.op, step.params), params: step.params };
}
/** The parameters of a draft, or the reason why they are not ready. */
export function readDraft(draft) {
  try {
    const params = buildParams(draft.op, draft.values);
    const empty = (STEP_FIELDS[draft.op] || []).length && !Object.values(params).some((v) => v !== "" && v !== undefined && !(Array.isArray(v) && !v.length));
    return empty && draft.op !== "drop_duplicates" ? { empty: true } : { params };
  } catch (error) { return { error: error.message }; }
}

export function SqlDialog({ dataset, version, lang, onClose }) {
  const es = lang === "es";
  const [sql, setSql] = useState(null);
  const [copied, setCopied] = useState(false);
  useEffect(() => { api.recipe(dataset, "export").then((r) => setSql(r.sql_script), (e) => setSql(`-- ${e.message}`)); }, [dataset]);
  function save() {
    const url = URL.createObjectURL(new Blob([sql], { type: "application/sql;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url; link.download = `${dataset.replace(/[^\p{L}\p{N}_.-]/gu, "_")}-v${version}.sql`; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return <>
    <pre className="ng-sql" data-testid="recipe-sql" data-look="content">{sql ?? ""}</pre>
    <div className="h-pie">
      <button type="button" className="h-btn h-btn-0" onClick={onClose}>{es ? "Cerrar" : w("Close")}</button>
      <button type="button" className="h-btn" disabled={!sql} onClick={save}>{es ? "Guardar .sql" : "Save .sql"}</button>
      <button type="button" className="h-btn h-btn-1" disabled={!sql} onClick={() => navigator.clipboard.writeText(sql).then(() => setCopied(true))}>{copied ? (es ? "Copiado" : "Copied") : es ? "Copiar" : "Copy"}</button>
    </div>
  </>;
}
