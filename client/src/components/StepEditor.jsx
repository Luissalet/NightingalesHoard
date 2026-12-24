// Change a step that is already in the recipe; what it would do is shown while the fields are filled in.
import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { StepFieldsGrid, STEP_FIELDS, buildParams, paramsToValues } from "./StepToolbar.jsx";
import { stepName } from "../steps.js";
import { Modal } from "./ui.jsx";
import TraceSummary from "./TraceSummary.jsx";
import { useApp } from "../App.jsx";

export default function StepEditor({ dataset, step, steps, onSave, onClose, busy, t, lang }) {
  const es = lang === "es";
  const { datasets } = useApp();
  const [values, setValues] = useState(() => paramsToValues(step.op, step.params));
  const [columns, setColumns] = useState([]);
  const [trace, setTrace] = useState(null);

  useEffect(() => {
    // the columns the step starts from: those of the version before it
    api.preview(dataset, step.version - 1, 1).then((p) => setColumns(p.columns.map((c) => c.name)), () => {});
  }, [dataset, step.version]);

  let params = null;
  let problem = null;
  try { params = buildParams(step.op, values); } catch (error) { problem = error.message; }
  const next = params && steps.map((s) => (s.id === step.step_id ? { ...s, params } : s));
  const wanted = JSON.stringify(next);

  useEffect(() => {
    if (!next) { setTrace(null); return undefined; }
    let current = true;
    const timer = setTimeout(() => api.trace(dataset, { steps: next, changed_only: true }).then(
      (value) => { if (current) setTrace(value); },
      (error) => { if (current) setTrace({ error: error.message }); },
    ), 300);
    return () => { current = false; clearTimeout(timer); };
  }, [dataset, wanted]);

  return (
    <Modal title={`${es ? "Cambiar el paso" : "Change step"} v${step.version} · ${stepName(step.op, lang)}`} onClose={onClose} wide>
      <form className="flex min-w-0 flex-col gap-3" data-testid="step-editor" onSubmit={(e) => { e.preventDefault(); if (next) onSave(next); }}>
        <StepFieldsGrid fields={STEP_FIELDS[step.op]} values={values} setField={(name, v) => setValues((old) => ({ ...old, [name]: v }))}
          columnNames={columns} datasets={datasets} t={t} />
        {problem ? <p role="alert" className="help">{problem}</p> : <TraceSummary trace={trace} lang={lang} />}
        <div className="flex justify-end gap-2">
          <button type="button" className="btn btn-sm" onClick={onClose}>{t("common_cancel")}</button>
          <button type="submit" className="btn btn-sm btn-primary" disabled={busy || !next || !trace || !!trace.error} data-testid="step-editor-save">
            {es ? "Guardar el paso" : "Save step"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
