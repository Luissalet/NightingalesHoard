import { detectLang } from "./i18n.js";

// Thin fetch wrapper: JSON in/out, `{ error }` bodies become exceptions.
//
// The analysis pages (processes, twins, scenarios, experiments, effects, migration, reconciliation, workbook
// explain) get their warnings, verdicts and error texts from the server, which writes them in the language
// given by `?lang=`. The app keeps this in step with the interface language.
let apiLang = null;
export function setApiLang(lang) {
  apiLang = lang === "es" || lang === "en" ? lang : null;
}
const LOCALISED = /^\/?api\/(process|twin|scenarios|experiment|effect|migrate|reconcile|sheets|fabquote|story)\//;
function withLang(url, path) {
  if (LOCALISED.test(path) && !url.searchParams.has("lang")) url.searchParams.set("lang", apiLang || detectLang());
  return url;
}

async function request(method, path, { params, body } = {}) {
  const url = new URL(import.meta.env.BASE_URL + path.replace(/^\//, ''), window.location.origin);
  withLang(url, path);
  for (const [key, value] of Object.entries(params || {})) {
    if (value !== undefined && value !== null && value !== "") url.searchParams.set(key, value);
  }
  const response = await fetch(url, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { error: text };
  }
  if (!response.ok) throw Object.assign(new Error((data && data.error) || `Error ${response.status}`), { status: response.status });
  return data;
}

const get = (path, params) => request("GET", path, { params });
const post = (path, body) => request("POST", path, { body: body ?? {} });
const put = (path, body) => request("PUT", path, { body: body ?? {} });
const del = (path, params) => request("DELETE", path, { params });
async function download(path, body) {
  const url = withLang(new URL(import.meta.env.BASE_URL + path, window.location.origin), path);
  const response = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.error || `Error ${response.status}`);
  }
  return response.blob();
}

async function downloadGet(path) {
  const response = await fetch(withLang(new URL(import.meta.env.BASE_URL + path, window.location.origin), path));
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.error || `Error ${response.status}`);
  }
  return response.blob();
}

export const api = {
  health: () => get("/api/health"),
  status: () => get("/api/status"),
  // the language the app is configured in: what a caller that does not ask for one (an agent, a script) gets
  language: () => get("/api/language"),
  setLanguage: (language) => put("/api/language", { language }),

  sources: () => get("/api/sources"),
  receivedRevisions: () => get("/api/family/revisions"),
  ingest: (body) => post("/api/sources/ingest", body),
  hoardPresets: (lang) => get("/api/sources/hoard-presets", { lang }),

  datasets: () => get("/api/datasets"),
  refresh: (name) => post(`/api/datasets/${encodeURIComponent(name)}/refresh`),
  profile: (name, version) => get(`/api/datasets/${encodeURIComponent(name)}/profile`, { version }),
  // business terms of the family's central memory (read-only suggestions) and the setting knowledge.ontology
  datasetOntology: (name, version) => get(`/api/datasets/${encodeURIComponent(name)}/ontology`, { version }),
  publishDataset: (name, version) =>
    request("POST", `/api/datasets/${encodeURIComponent(name)}/memory`, { params: { version } }),
  knowledgeSettings: () => get("/api/knowledge/settings"),
  setKnowledgeOntology: (ontology) => put("/api/knowledge/settings", { ontology }),
  frequencies: (name, column, version, offset = 0, limit = 50) => get(`/api/datasets/${encodeURIComponent(name)}/frequencies`, { column, version, offset, limit }),
  compareVersions: (name, version_a, version_b) => get(`/api/datasets/${encodeURIComponent(name)}/versions/compare`, { version_a, version_b }),
  compareRows: (name, body) => post(`/api/datasets/${encodeURIComponent(name)}/versions/rows`, body),
  correlation: (name) => get(`/api/datasets/${encodeURIComponent(name)}/correlation`),
  datasetRevisionChanges: (name, revision, offset) =>
    get(`/api/datasets/${encodeURIComponent(name)}/revision/${encodeURIComponent(revision)}/changes`, { offset }),
  datasetRevision: (name, revision) => get(`/api/datasets/${encodeURIComponent(name)}/revision/${encodeURIComponent(revision)}`),
  preview: (name, version, limit) => get(`/api/datasets/${encodeURIComponent(name)}/preview`, { version, limit }),
  lineage: (name) => get(`/api/datasets/${encodeURIComponent(name)}/lineage`),
  recipe: (name, action) => get(`/api/datasets/${encodeURIComponent(name)}/recipe`, { action }),
  transform: (name, op, params, preview) => post(`/api/datasets/${encodeURIComponent(name)}/transform`, { op, params, preview }),
  undo: (name, steps = 1) => post(`/api/datasets/${encodeURIComponent(name)}/undo`, { steps }),
  redo: (name, steps = 1) => post(`/api/datasets/${encodeURIComponent(name)}/redo`, { steps }),
  // the grid: pages of rows, cells written by hand, and the recipe as a list to change
  rows: (name, params) => get(`/api/datasets/${encodeURIComponent(name)}/rows`, params),
  editCells: (name, body) => post(`/api/datasets/${encodeURIComponent(name)}/cells`, body),
  setSteps: (name, steps, expected) => put(`/api/datasets/${encodeURIComponent(name)}/steps`, { steps, expected: expected || "" }),
  trace: (name, body) => post(`/api/datasets/${encodeURIComponent(name)}/trace`, body),
  // tables that live in another app
  tableOpen: (uri, path) => post("/api/tables/open", { uri, path: path || "" }),
  tableLink: (name) => get(`/api/datasets/${encodeURIComponent(name)}/link`),
  tableReturn: (name) => post(`/api/datasets/${encodeURIComponent(name)}/return`),
  // changes an agent proposes and the person keeps or discards
  proposals: (uri) => get("/api/family/proposals", { uri }),
  proposal: (id) => get(`/api/family/proposals/${encodeURIComponent(id)}`),
  proposalAct: (id, verb, body) => post(`/api/family/proposals/${encodeURIComponent(id)}/${verb}`, body),
  joinPreview: (name, other_dataset, on, how) => post(`/api/datasets/${encodeURIComponent(name)}/join-preview`, { other_dataset, on, how }),
  datasetDependents: (name) => get(`/api/datasets/${encodeURIComponent(name)}/dependents`),
  datasetDelete: (name, force) => del(`/api/datasets/${encodeURIComponent(name)}`, force ? { force: "true" } : undefined),

  sourceUpload: async (file, name) => {
    const form = new FormData();
    form.append("file", file);
    if (name) form.append("name", name);
    const r = await fetch(new URL(import.meta.env.BASE_URL + "api/sources/upload", window.location.origin), { method: "POST", body: form });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || `Error ${r.status}`);
    return data;
  },

  workbooks: () => get("/api/sheets"),
  workbook: (id) => get(`/api/sheets/${id}`),
  workbookCompile: (body) => post("/api/sheets/compile", body),
  workbookUpload: async (file) => {
    const form = new FormData();
    form.append("file", file);
    const path = "api/sheets/upload";
    const url = withLang(new URL(import.meta.env.BASE_URL + path, window.location.origin), path);
    const r = await fetch(url, { method: "POST", body: form });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || `Error ${r.status}`);
    return data;
  },
  workbookEvaluate: (id, inputs, as_of) => post(`/api/sheets/${id}/evaluate`, { inputs, as_of }),
  workbookCheck: (id) => post(`/api/sheets/${id}/check`),
  workbookVerify: (id, body) => post(`/api/sheets/${id}/verify`, body),
  workbookTrace: (id, cell) => get(`/api/sheets/${id}/trace`, { cell }),
  workbookDelete: (id) => del(`/api/sheets/${id}`),
  workbookSensitivity: (id, body) => post(`/api/sheets/${id}/sensitivity`, body),
  workbookScenarios: (id) => get(`/api/sheets/${id}/scenarios`),
  workbookScenarioSave: (id, name, inputs, note) => put(`/api/sheets/${id}/scenarios/${encodeURIComponent(name)}`, { inputs, note }),
  workbookScenarioDelete: (id, name) => del(`/api/sheets/${id}/scenarios/${encodeURIComponent(name)}`),
  workbookScenarioCompare: (id, scenarios) => post(`/api/sheets/${id}/scenarios/compare`, { scenarios }),
  workbookUnits: (id) => get(`/api/sheets/${id}/units`),
  workbookUnitsSave: (id, units) => put(`/api/sheets/${id}/units`, { units }),

  reconcileSuggest: (left, right) => post("/api/reconcile/suggest", { left, right }),
  reconcileRun: (body) => post("/api/reconcile/run", body),
  reconcileExport: (body) => download("api/reconcile/export.csv", body),

  scenarioTemplate: () => get("/api/scenarios/template"),
  scenarioModels: () => get("/api/scenarios/models"),
  scenarioGet: (name) => get(`/api/scenarios/models/${encodeURIComponent(name)}`),
  scenarioSave: (name, model) => post("/api/scenarios/models", { name, model }),
  scenarioDelete: (name) => del(`/api/scenarios/models/${encodeURIComponent(name)}`),
  scenarioRun: (body) => post("/api/scenarios/run", body),
  scenarioCompare: (body) => post("/api/scenarios/compare", body),
  scenarioSweep: (body) => post("/api/scenarios/sweep", body),
  scenarioCalibrate: (body) => post("/api/scenarios/calibrate", body),
  migrateSuggest: (dataset, table) => post("/api/migrate/suggest", { dataset, table: table || null }),
  migrateSpecs: () => get("/api/migrate/specs"),
  migrateSpec: (name) => get(`/api/migrate/specs/${encodeURIComponent(name)}`),
  migrateSave: (name, spec) => put(`/api/migrate/specs/${encodeURIComponent(name)}`, spec),
  migrateDelete: (name) => del(`/api/migrate/specs/${encodeURIComponent(name)}`),
  migrateRehearse: (body) => post("/api/migrate/rehearse", body),
  migrateDdl: (body) => download("api/migrate/ddl.sql", body),
  migrateFile: (name) => downloadGet(`api/migrate/file/${encodeURIComponent(name)}`),

  fabquoteQuotes: () => get("/api/fabquote/quotes"),
  fabquoteGet: (name) => get(`/api/fabquote/quotes/${encodeURIComponent(name)}`),
  fabquoteCreate: (body) => post("/api/fabquote/quotes", body),
  fabquoteDelete: (name) => del(`/api/fabquote/quotes/${encodeURIComponent(name)}`),
  fabquoteSetParams: (name, parameters) => put(`/api/fabquote/quotes/${encodeURIComponent(name)}/parameters`, { parameters }),
  fabquoteScenarioSave: (name, scenario, overrides) => put(`/api/fabquote/quotes/${encodeURIComponent(name)}/scenarios/${encodeURIComponent(scenario)}`, { overrides }),
  fabquoteScenarioDelete: (name, scenario) => del(`/api/fabquote/quotes/${encodeURIComponent(name)}/scenarios/${encodeURIComponent(scenario)}`),
  fabquoteCompare: (name) => get(`/api/fabquote/quotes/${encodeURIComponent(name)}/compare`),
  fabquoteSensitivity: (name, body) => post(`/api/fabquote/quotes/${encodeURIComponent(name)}/sensitivity`, body),
  fabquoteActual: (name, body) => post(`/api/fabquote/quotes/${encodeURIComponent(name)}/actuals`, body),
  fabquoteCalibrate: (name, body) => post(`/api/fabquote/quotes/${encodeURIComponent(name)}/calibrate`, body),
  fabquoteToolpath: (name, body) => post(`/api/fabquote/quotes/${encodeURIComponent(name)}/toolpath`, body),
  fabquoteToolpathPreview: (body) => post(`/api/fabquote/toolpath`, body),
  fabquoteInspect: (name, body) => post(`/api/fabquote/quotes/${encodeURIComponent(name)}/inspect`, body),
  fabquoteActuals: (name) => get(`/api/fabquote/quotes/${encodeURIComponent(name)}/actuals`),
  fabquoteExport: (name, format) => downloadGet(`api/fabquote/quotes/${encodeURIComponent(name)}/export?format=${format}&download=true`),

  processSuggest: (dataset) => post("/api/process/suggest", { dataset }),
  processDiscover: (body) => post("/api/process/discover", body),
  processConform: (body) => post("/api/process/conform", body),
  processRehearse: (body) => post("/api/process/rehearse", body),
  processProfile: (body) => post("/api/process/profile", body),
  processCalibrate: (body) => post("/api/process/calibrate", body),
  processExport: (body) => post("/api/process/export", body),
  twinFit: (body) => post("/api/twin/fit", body),
  twinList: () => get("/api/twin/models"),
  twinGet: (name) => get(`/api/twin/models/${encodeURIComponent(name)}`),
  twinDelete: (name) => del(`/api/twin/models/${encodeURIComponent(name)}`),
  twinSimulate: (body) => post("/api/twin/simulate", body),
  expDesign: (body) => post("/api/experiment/design", body),
  expAnalyze: (body) => post("/api/experiment/analyze", body),
  expNext: (body) => post("/api/experiment/next", body),
  expChoose: (body) => post("/api/experiment/choose-test", body),
  effectEstimate: (body) => post("/api/effect/estimate", body),

  query: (sql, limit) => post("/api/query", { sql, limit }),

  qualityDefine: (name, body) => post(`/api/datasets/${encodeURIComponent(name)}/quality`, body),
  qualityReport: (name) => get(`/api/datasets/${encodeURIComponent(name)}/quality`),
  qualityRun: (name, rule_id) => post(`/api/datasets/${encodeURIComponent(name)}/quality/run`, { rule_id }),
  qualityDelete: (ruleId) => del(`/api/quality/${ruleId}`),

  chartCreate: (body) => post("/api/charts", body),
  chartList: () => get("/api/charts"),
  chartPreview: (body) => post("/api/charts/preview", body),
  figureChapters: (id) => post(`/api/figures/${encodeURIComponent(id)}/chapters`),
  chartPublish: (id, asSaved) => post(`/api/charts/${id}/publish${asSaved ? "?as_saved=true" : ""}`),
  refreshFigure: (id) => post(`/api/figures/${encodeURIComponent(id)}/refresh`),
  datasetDerivatives: (name) => get(`/api/datasets/${encodeURIComponent(name)}/derivatives`),
  figures: () => get("/api/figures"),
  figureProjects: () => get("/api/family/figure-projects"),
  figureTargets: (destination, q) => get("/api/family/figure-targets", { destination, q }),
  sendFigure: (body) => post("/api/figures/send", body),
  publishFigureToMemory: (id) => post(`/api/figures/${encodeURIComponent(id)}/memory`),
  figureDeliveries: (id) => get(`/api/figures/${encodeURIComponent(id)}/deliveries`),
  figure: (id) => get(`/api/figures/${encodeURIComponent(id)}`),
  figureRows: (id, offset) => get(`/api/figures/${encodeURIComponent(id)}/rows`, { offset }),
  openUri: (uri, locator) => get("/api/open", { uri, locator }),
  chartGet: (id, image, lang) => get(`/api/charts/${id}`, { image, lang }),
  chartDelete: (id) => del(`/api/charts/${id}`),

  storyBuild: (dataset, rewrite) => post("/api/story/build", { dataset, rewrite: !!rewrite }),
  storyList: (dataset) => get("/api/story/stories", { dataset }),
  storyGet: (id) => get(`/api/story/stories/${id}`),
  storyRefresh: (id) => post(`/api/story/stories/${id}/refresh`),
  storyUpdate: (id, body) => put(`/api/story/stories/${id}`, body),
  storyDelete: (id) => del(`/api/story/stories/${id}`),
  storyExport: (id, format) => post(`/api/story/stories/${id}/export?format=${encodeURIComponent(format)}`),
  storyDownloadUrl: (path) => `${import.meta.env.BASE_URL}api/story/download?path=${encodeURIComponent(path)}`,

  dashboardCreate: (body) => post("/api/dashboards", body),
  dashboardList: () => get("/api/dashboards"),
  dashboardGet: (id) => get(`/api/dashboards/${id}`),
  dashboardAddItem: (id, item) => post(`/api/dashboards/${id}/items`, { item }),
  dashboardAction: (id, action) => post(`/api/dashboards/${id}/actions`, { action }),
  dashboardUndo: (id) => post(`/api/dashboards/${id}/undo`, {}),
  dashboardRedo: (id) => post(`/api/dashboards/${id}/redo`, {}),
  dashboardHistory: (id, limit = 20) => get(`/api/dashboards/${id}/history`, { limit }),

  dac: {
    semanticGet: () => get("/api/dac/semantic"),
    semanticPut: (text) => request("PUT", "/api/dac/semantic", { body: { text } }),
    semanticValidate: (text) => post("/api/dac/semantic/validate", { text }),
    semanticSuggest: (dataset) => get("/api/dac/semantic/suggest", { dataset }),

    list: () => get("/api/dac/dashboards"),
    create: (text) => post("/api/dac/dashboards", { text }),
    get: (slug) => get(`/api/dac/dashboards/${encodeURIComponent(slug)}`),
    put: (slug, text) => request("PUT", `/api/dac/dashboards/${encodeURIComponent(slug)}`, { body: { text } }),
    delete: (slug) => del(`/api/dac/dashboards/${encodeURIComponent(slug)}`),
    rename: (slug, name) => post(`/api/dac/dashboards/${encodeURIComponent(slug)}/rename`, { name }),
    validate: (slug, text) => post(`/api/dac/dashboards/${encodeURIComponent(slug)}/validate`, text !== undefined ? { text } : {}),
    render: (slug, filters) => post(`/api/dac/dashboards/${encodeURIComponent(slug)}/render`, { filters: filters || {} }),
    history: (slug) => get(`/api/dac/dashboards/${encodeURIComponent(slug)}/history`),
    diff: (slug, a, b) => get(`/api/dac/dashboards/${encodeURIComponent(slug)}/diff`, { a, b }),
    export: (slug, filters) => post(`/api/dac/dashboards/${encodeURIComponent(slug)}/export`, { filters: filters || {} }),
    importFromItems: (dashboardId) => post("/api/dac/dashboards/import", { dashboard_id: dashboardId }),
  },

  modelTrain: (body) => post("/api/models/train", body),
  modelCluster: (body) => post("/api/models/cluster", body),
  modelPca: (body) => post("/api/models/pca", body),
  modelAnomaly: (body) => post("/api/models/anomaly", body),
  modelForecast: (body) => post("/api/models/forecast", body),
  models: (dataset) => get("/api/models", { dataset }),

  exportDataset: (body) => post("/api/export", body),
  exportDownload: (body) => download("api/export/download", body),
  workbookInventory: (dataset) => get(`/api/workbooks/${encodeURIComponent(dataset)}`),
  workbookDownload: (body) => download("api/export/workbook/download", body),

  log: (params) => get("/api/log", params),
  logGet: (id) => get(`/api/log/${id}`),

  ask: (question, datasets) => post("/api/ask", { question, datasets }),
  askAvailable: () => get("/api/ask/available"),

  lab: {
    eda: (name) => get(`/api/lab/datasets/${encodeURIComponent(name)}/eda`),
    qualityScore: (name) => get(`/api/lab/datasets/${encodeURIComponent(name)}/quality-score`),
    drift: (body) => post("/api/lab/drift", body),
    compareCurves: (body) => post("/api/lab/compare-curves", body),

    backends: (task) => get("/api/lab/backends", { task }),
    train: (body) => post("/api/lab/models/train", body),
    tune: (body) => post("/api/lab/models/tune", body),
    modelsList: (dataset) => get("/api/lab/models", { dataset }),
    modelGet: (id) => get(`/api/lab/models/${id}`),
    modelsCompare: (modelIds) => post("/api/lab/models/compare", { model_ids: modelIds }),
    modelDelete: (id) => del(`/api/lab/models/${id}`),
    evaluate: (id, body) => post(`/api/lab/models/${id}/evaluate`, body),
    explain: (id, body) => post(`/api/lab/models/${id}/explain`, body),
    optimize: (id, body) => post(`/api/lab/models/${id}/optimize`, body),
    pareto: (body) => post("/api/lab/pareto", body),
    report: (body) => post("/api/lab/report", body),
    reportDownloadUrl: (path) => `${import.meta.env.BASE_URL}api/lab/report/download?path=${encodeURIComponent(path)}`,

    pipelineGraph: (name) => get(`/api/lab/datasets/${encodeURIComponent(name)}/pipeline`),
    pipelineApply: (name, graph, dryRun) => post(`/api/lab/datasets/${encodeURIComponent(name)}/pipeline/apply`, { graph, dry_run: dryRun }),
  },
};
