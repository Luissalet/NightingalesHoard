<img src="app-icon.png" width="96" alt="">

# Nightingale's Hoard

A local data workbench: ingest, clean, check, chart and model datasets with reversible steps, plus a set of independent calculation modules. [Español](README.es.md)

<img src="docs/media/dashboard.png" width="760" alt="Dashboard with charts and KPI tiles">

## What it is

Nightingale's Hoard is the data app of the Hoard family. Load a file, clean it with versioned steps you can undo, check it against rules you define, build charts and dashboards, train a model and ask questions in plain language. The Data module also exposes tools through MCP.

DuckDB stores workbench data and SQLite stores metadata (sources, versions, quality rules, charts, dashboards, models and the analysis log). Local use requires no app account. URL imports, Hoard integrations and shared language model features contact their respective services.

Each applied transform creates a materialised version. Undo switches to an earlier version. For supported sources, refresh rebuilds the version history from the fresh data and replays the steps up to the selected version. It stops at the first step that no longer applies.

The app bundles two switchable modules, Data and Calculation. Both are off on a fresh install and their settings persist. Enable the module you need from Functions; from then on the app opens on it, and Data on the table that changed last. Calculation can run independently, with its own DuckDB catalogue opened on the first dataset operation. Queries targeting the Data workbench require Data to be enabled.

## What it does

### Ingest
- CSV/TSV (including semicolon-delimited and comma-decimal Spanish formats, a leading BOM, and mixed LF, CRLF or CR endings), Excel, Parquet, JSON/NDJSON, SQLite, a folder glob (files of one format are stacked by column name), a URL or pasted text. A file dropped on the Sources page is imported at once.
- Records returned by tools in another Hoard or in Hoard Hub, flattened to one row per record, with presets such as ledger transactions.
- Sources opens each received table revision. Compare it with the preceding revision to see added, removed and changed records by row key. `dataset_from_revision` imports the declared schema, units and row key from the exact Atlas file.
- Family sources accept lists of records and tabular handoffs with column names and ordered cells.
- Refresh re-ingests supported file, URL and Hoard sources, replays the recipe and runs the saved quality rules. Re-import workbooks, SQLite tables and folder globs manually.
- Deleting a dataset removes its versions, rules, charts and models. The app lists chart, dashboard and model dependencies before confirmation. Dashboards are retained, but items that used the deleted data can stop working.

### Clean and transform
- 22 step kinds: filter, select, drop, rename, cast, fill nulls, drop duplicates, derive, split column, text operations, replace, bin (bin count or explicit intervals), date parts, group (visual aggregation editor), pivot, unpivot, join, union, sort, sample, window (lag/lead, rolling sums and means) and raw SQL.
- Every step can be previewed before it is applied; applying creates a new version.
- The recipe is a list you can edit: change, move or remove any step and the later ones are worked out again. If one no longer applies, nothing changes. Undo, redo, open a saved version, or export the recipe as a runnable SQL script.
- **Correct** a table by hand on its Datasets page: write in a cell, add a row or remove rows, and undo the last change. Numbers take a decimal comma and dates day/month/year. Consecutive edits are one step, kept when the source is refreshed if the cell still holds the same value there. Drag, Shift+click or Shift+arrows choose a block: the line under the table shows its count, sum and average, Ctrl+C copies it, and Ctrl+V pastes a block from a spreadsheet (tabs and line breaks) from that cell; Ctrl+Z undoes it.
- Changing a step (a formula, a filter) shows how many cells and which rows would change before it is saved.
- Joins with exact column pairs and a match check before applying.
- Compare two versions by column profile, or by rows (only A / only B, with repeated rows counted).
- Column frequencies with exact counts and percentages, paged.
- Data grid formatted by column type and language; while correcting, search and sort by column without adding steps.

### Tables of other apps
- Open the list inside a thing of any app of the family (the slides of a deck, the entries of a month): paste its address under **Sources**, or use `table_open`. The dataset remembers where it lives.
- Work on it like on any other, then **Send changes back**: its app receives a proposal with exactly the cells, new rows and removed rows, and there each one is kept or discarded. **Refresh** reads the table again and replays the recipe.
- Columns that do not exist in the original, and nested values, stay here. A table whose steps no longer leave one row per id cannot go back.

### Proposals
- An agent can work in propose mode (`X-Hoard-Mode: propose`): what it would change in cells (`data_cells`), steps (`data_transform`) or formulas (`data_recipe` with `edit`) is kept apart. The changes are listed on the dataset’s page, with **Keep** and **Discard** one by one or all at once, and undo.
- Export a version as CSV, JSON, Parquet or XLSX, or several datasets as sheets of a new XLSX with optional totals. For imported XLSX files, export changed cells into a copy of the original workbook with the same sheet dimensions, including updates across several sheets. If `data_export` returns an undo token, pass it to `data_export_undo` while the exported files still match that revision.

### Quality rules
- Nine rule kinds: not null, unique, accepted values, range, regex, row count, freshness, referential integrity and custom SQL.
- Run on demand with a pass/fail history. A not-null rule can check several columns at once. A failed unique rule says how many values repeat and how many rows would remain after de-duplication.

### Charts and dashboards
- Publish a figure from a saved chart to keep its calculation and selected input rows with a stable family address. From the figure, send it to a presentation, or to a text, case or publication chosen from what that app has, and open the confirmed destination. Compatible charts remain editable in presentations. A family link can open the query or selected rows directly. Publish the figure card and its exact source revision link to central memory from the figure page. The destination is picked from a list. Sent again after it is refreshed, a figure takes the place of the earlier one in the Writer chapter that has it, with what you wrote around it.
- `data_figure action=publish as_saved=true` publishes an older chart with the dataset version that was current when the chart was saved. When a figure's stored rows are missing, they are rebuilt from its exact source revision. Links in Markdown blocks only accept `http(s)`, the app's own paths and `#`; quotes, angle brackets and backticks in an address are encoded.
- When a table changes, each published figure says whether it is still right: its calculation is redrawn on the current version and compared, so a figure whose rows did not change stays up to date. **Publish with current data** (`data_figure action=refresh`) makes a new figure and leaves the earlier one as it was. **Made from this table** (`data_derivatives`) lists the figures, stories and models of a dataset, their version, and where each figure was sent.
- An older chart offers **Publish with the data it was saved with**.
- 11 chart kinds, aggregated in SQL, drawn as you set them up, then shown interactively (Vega-Lite) and as PNG, with an optional row filter and "use as a starting point" to copy a saved chart.
- Dashboards combine saved charts with SQL-expression KPI tiles. Every edit is a typed, reversible action with undo/redo and a change history.
- Dashboards as code: a YAML file over a semantic layer of named metrics and dimensions, with filters, tabs, loops, conditions and derived metrics; validated with hints, versioned, diffable and importable/exportable.

### Models and Lab
- Supervised learning with automatic task detection and cross-validation, k-means, PCA, isolation-forest anomaly detection and time-series forecasting. Forecasts use Holt-Winters when suitable, with a seasonal-naive fallback. Results go to a new dataset by default.
- Lab, a separate page with seven tabs (Explore, Models, Diagnose, Optimize, Compare & drift, Pipeline, Report):
  - EDA: correlations, null patterns with imputation preview, outliers, encoding suggestions and a 0-100 quality score.
  - A model registry (linear, ridge, logistic, random forest, gradient boosting, extra trees, k-NN, MLP, Gaussian process, optionally XGBoost and LightGBM) with persisted, versioned models.
  - Diagnostics (residuals, predicted vs actual, calibration, ROC), hyperparameter tuning, SHAP or permutation explanations, Bayesian optimisation and Pareto fronts.
  - Drift detection, curve comparison, a PDF report and a visual pipeline editor sharing the Datasets step engine.
- Optuna and SHAP have fallback methods. XGBoost and LightGBM require their optional packages. See [docs/LAB.md](docs/LAB.md).

### Story from the data
- Turns a dataset into an ordered list of findings (trend, group gap, outliers, concentration, change between periods), each with its chart, a sentence stating the exact figure and the query behind it. Findings that do not pass their statistical threshold are left out.
- Findings can be reordered, dropped and edited; a language model may reword a sentence only if no new number appears.
- Expand a finding's sample rows to inspect their values and selection query. Rows are numbered from 1 within the analyzed dataset version before filtering. Older findings and those without a verifiable sample retain their aggregate query.
- After updating the dataset, open the story and choose **Recalculate as a copy**. The copy compares findings against the saved story and links back to the original, which retains its wording, order, figures and samples.
- Export as one standalone HTML file or build and open a presentation through the Hub when Cicero's Hoard is available.

### Ask your data
- A shared language model writes a SQL query from a plain-language question. Nightingale runs the query read-only and shows it with the result. If no backend is configured, the app reports that.

### Business terms from the central memory
- When the family's central memory is running, describing a dataset (`data_profile` in `profile` or `eda` mode) and drafting its semantic model (`data_dashboard` `semantic_suggest`) add an `ontology` block built only from what a person ratified in the memory's ontology: columns matched to a business term by name, alias or meaning, with the term's short definition (and unit when the ontology states one); the tables of other apps the dataset looks like; joins to those tables with the local datasets that could sit on the other side (ready for `data_join_preview`); and reviewed SQL that applies, adapted to local dataset names when every table it reads has a local counterpart. Nothing is applied and nothing is written to the central memory.
- `data_terms` lists the terms that apply to a dataset, finds where a term appears among the local datasets, or lists every ratified term. HTTP: `GET /data/api/datasets/{name}/ontology`, `GET /data/api/knowledge/terms`.
- Setting `knowledge.ontology`: `suggest` (default) or `off`, in `<data dir>/knowledge.json` (`PUT /data/api/knowledge/settings`) or `NIGHTINGALE_KNOWLEDGE_ONTOLOGY`. Each lookup waits at most 1.5 s, the ratified lists are cached in memory for 5 minutes, and a failure is not retried for 30 s. When the memory is slow, stopped or missing the tools answer as before and the block says `unavailable` with the reason.
- The hub's memory panel reads Nightingale through `x-family.status_path` (`/data/api/health`), whose `knowledge` block has two lanes: `ontology` (reading the ratified terms: `backend` `mopple`, or `local` with the setting off; lookups served, errors, last error, whether the memory answered and how long the last read took, and how many ratified terms it holds) and `publish` (dataset cards and figures sent with `data_publish` or from the figure page: sends accepted since the app started, writes waiting in the family outbox, and addresses whose last send was refused, cleared by a later accepted send). Counts and times only, never a term, column or value.
- On the **Datasets** screen a small marker next to each recognised column (data grid headers and the Profile tab) shows the term; its short definition appears on hover or keyboard focus (Escape hides it). The folding **Business terms** section lists the suggested joins and the applicable metrics, or says the memory is not available. **Settings** has the `knowledge.ontology` switch (Suggest / Off); with Off there are no markers.
- Related across the family: on the **Datasets** screen, next to Business terms, a folding section shows what the other apps of the family know about the dataset, grouped by app, each entry opening the exact place in its app. The page only names the dataset (`GET /data/api/datasets/{name}/related`, `.../related/open`; the element at `/data/api/family/related.js`); the server builds the question from the dataset's name and the names of the columns the ontology recognises as terms (never values or rows; only the name and up to 8 distinctive words reach the memory), always asks in the personal sphere (anything the page sends as `title`, `text` or `scope` is ignored) and leaves out Nightingale itself. It follows `knowledge.ontology`: with `off` the section is not shown and the memory is not asked (`{ok: false, reason: "off"}`). A memory that is down or slow shows a discreet note with a retry button within 1.5 s.
- Family links: `hoard://app/type/id` addresses written in a story (headline, summary, finding sentences) or in a dashboard panel's title become compact links «app · title» that open the exact place in the owning app (data-module routes: `GET`/`POST /data/api/family/open`, `GET /data/api/family/open/describe`, `GET /data/api/family/uri-links.js`). An address under `/data/…` opened while the Data module is off lands on the controls page, which keeps it (`?resume=`) and opens it, fragment included, as soon as the module is turned on. The «Related» panel's heading uses the app's sans like the sections around it. A family address can be used as a citation in a finding. Its identifier is excluded from numeric claim checking.
- Open by URI: a central-memory result opens the exact item here. The manifest declares `x-family.open`: `hoard://nightingale/chart/{id}` → `/data/#/charts/{id}` (that chart marked and brought into view), `dashboard/{slug}` → `/data/#/dashboards-code/{slug}`, and `dataset/{id}` (the numeric id) and `term/{sha256}` (a semantic-layer term) → `/data/#/open?uri=`, which asks `GET /data/api/open?uri=` (read only) and goes to `#/datasets/<name>` or to the semantic layer with the term's line selected (`#/dashboards-code?view=semantic&model=&role=&name=`). With the Data module off, the module shell opens instead.
- Nightingale declares itself to the central memory. The manifest's `x-knowledge` block lists its own tables in `{DATA_DIR}/nightingale-meta.sqlite` (sources, datasets, versions, quality rules and results, charts, dashboards, models, stories, analysis log), with every name, path, free text and JSON column hidden, so the memory's catalog reads only keys, codes, counts and dates. The user's datasets change all the time, so they are offered separately: `data_terms` with `action="catalog"` (or `GET /data/api/knowledge/catalog`) describes them as a catalog source, one table per dataset with its current columns and inferred types, never rows or values, with the declaration for source `nightingale-datasets`; `export=true` (or `POST /data/api/knowledge/catalog/export`) writes that schema-only SQLite file and the declaration to `<data dir>/knowledge/`. Register the catalogue declaration from the central memory. To publish an individual dataset card, use Export data or `data_publish`. A card includes its family address, version and column schema (see [docs/KNOWLEDGE.md](docs/KNOWLEDGE.md)).

### Analysis tools
- **Reconcile**: compare two datasets row by row on key column pairs, with suggested keys, tolerances and normalisation; every row and cell is classified and the result can be saved or downloaded.
- **Excel workbooks as calculations.** Compile an `.xlsx` or `.xlsm`, run supported formulas with new inputs, trace results and check against Excel's saved values. Inspect sensitivity and units or compare named scenarios. Verification of new cases requires Excel on Windows or LibreOffice. Export a standalone Python module or a local web calculator. See [docs/WORKBOOK-COMPILER.md](docs/WORKBOOK-COMPILER.md) and [docs/WORKBOOK-EXPORT.md](docs/WORKBOOK-EXPORT.md).
- **Scenarios**: a seeded discrete-event simulation of an operation (arrivals, stations, shifts, buffers, costs, stock) with replications, 95% intervals, variant comparison and parameter sweeps.
- **Migrate**: rehearse a migration into typed target tables, with rejected rows and reasons, repeat-load idempotence, round-trip checks, totals and functional checks, and downloadable DDL and SQLite file.
- **Process.** Discover a process from an event log, check conformance and rehearse changes. Profile log issues with source rows, calibrate an editable scenario model against held-out cases with optional seasonal arrivals, and export a reusable recipe.
- **Fabrication quotes.** Build unit-aware quotes from named parameters and formula line items. Compare scenarios and actual costs, calibrate rates from past jobs, import toolpath measurements and review inspection warnings.
- **Experiments**: fit an interpretable dynamic model of a time series (twin); design and analyse factorial, central composite and Latin hypercube experiments; estimate the effect of a change (difference-in-differences, interrupted time series and others) with causal-graph adjustment and refutation checks.

### Calculation module
- Exact arithmetic, symbolic math, units, dates and statistics, with a notebook and computation history. Register files for SQL, chart query results and save or rerun data reports. See [docs/FUSION.md](docs/FUSION.md).

### Analysis log
- Open the Data module's analysis log to write and run read-only SQL over the current dataset versions. The editor previews up to 200 rows and can load a complete saved query from the log for editing.
- Logged analysis operations get an id such as `N-000123` with their input, summary, duration and whether they ran from the UI or through an agent. The log records operations separately from dataset storage.

## How to run it

Requires Python 3.11+ and Node 22.13+ for building the browser interfaces. Build Data from the repository root. To rebuild the included Calculation interface, use `fusion/calculation-ui`.

Windows:

```powershell
git clone https://github.com/Luissalet/NightingalesHoard.git
cd NightingalesHoard
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
npm install
npm run build
venv\Scripts\python -m nightingale --demo   # http://127.0.0.1:5189
```

Linux and macOS:

```sh
git clone https://github.com/Luissalet/NightingalesHoard.git
cd NightingalesHoard
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
npm install
npm run build
venv/bin/python -m nightingale --demo   # http://127.0.0.1:5189
```

The Lab extras (about 2 GB) are installed separately, with `pip install -r requirements-lab.txt` in the same environment. The Calculation interface comes built. To rebuild it:

```sh
npm --prefix fusion/calculation-ui install
npm --prefix fusion/calculation-ui run build
```

The Lab extras (about 2 GB) are installed separately, with `pip install -r requirements-lab.txt` in the same environment. The Calculation interface comes built. To rebuild it:

```sh
npm --prefix fusion/calculation-ui install
npm --prefix fusion/calculation-ui run build
```

Open the URL printed at startup (normally `http://127.0.0.1:5189`). In Functions, enable Data (`/data/`) or Calculation (`/calculation/`). The module interfaces offer Spanish and English in Settings. `--demo` uses `data-demo/` by default and loads fictional samples when a module is enabled. Omit the flag to use the normal data folder.

- `python scripts/launch.py` opens the app in the browser, starting it if needed. `python -m nightingale` opens a browser only with `--browser`.
- `python scripts/dev.py` runs the standalone Data backend with uvicorn reload plus Vite. Vite uses `VITE_PORT` (default `5173`).

| Variable | Default | Meaning |
| --- | --- | --- |
| `NIGHTINGALE_PORT` | `5189` | Preferred port for `python -m nightingale`. Use `--port` to override it. The launch and dev scripts also accept `PORT` as a fallback. |
| `PORT_STRICT` | Off | Set to `1` to require the preferred port. Otherwise the normal launcher searches through the next 20 ports if it is occupied by another program. |
| `NIGHTINGALE_DATA_DIR` | `<repo>/data` | Data directory (`--data-dir` overrides it). Calculation uses the `calculation/` subdirectory by default. |
| `NIGHTINGALE_DEMO` | Off | Enable sample data. The default directory in demo mode is `<repo>/data-demo`. |
| `NIGHTINGALE_LANG` | `es` on first use | Override the saved default language for the Data API at startup (`es` or `en`). |
| `NIGHTINGALE_ALLOWED_HOSTS` | Empty | Comma-separated extra host patterns for the standalone Data server used in development. |
| `NIGHTINGALE_SOFFICE` / `NIGHTINGALE_NO_EXCEL` | Automatic detection | Select a LibreOffice executable or disable Excel verification, respectively. |
| `NIGHTINGALE_VULCAN_URL` | `http://127.0.0.1:5186` | Default source for optional fabrication geometry imports. |

The two-module server binds to `127.0.0.1` by default and checks for loopback host names (`localhost`, `127.0.0.1`, `[::1]`). Data includes a web manifest and service worker under `/data/`.

## Connection with Faustus and Hoard Hub

- `faustus-plugin.json` is the plugin manifest. MCP discovery reads the shipped catalogue without starting the app or either engine. Start the app from Hoard Hub and enable the module you need.
- The stdio bridge (`mcp_server.py`) calls `POST /api/agent/call` on the running app with a bearer token. Set `NIGHTINGALE_URL` for another port and `NIGHTINGALE_TOKEN_FILE` for a custom token file. The default token path is `<data dir>/mcp-token`. HTTP clients can discover tools with `GET /api/agent/tools`. The shell serves `GET /api/health` and `GET /api/modules`. Native APIs use `/data/api/` and `/calculation/api/`.
- [docs/MCP.md](docs/MCP.md) lists the Data and Calculation tools and the module controls `nightingale_modules` and `nightingale_set_module`. `data_query` can scope a read-only query to one dataset's ingested version. The three overlapping Calculation tools are exposed as `laplace_data_list`, `laplace_data_query` and `laplace_data_chart`.
- The production handoff in the manifest accepts a brief and can deliver a table or chart. `data_handoff` returns rows and CSV with provenance (dataset, version, query, source and a fingerprint of the rows), plus a stable family address in `provenance.uri` for consumers such as Cicero and Writer. Refreshing the source keeps the last five versions of each dataset that were handed over or published in a figure, so the rows they cite still open. The dataset's Export data panel also copies its family address.
- The bridge asks agents to preview transforms, list datasets before using their names and cite the returned analysis or computation id.
- The Faustus button opens the shared assistant panel with context from the current view. At the end of a turn, the workbench refreshes its lists and preserves unsaved edits.
- When the local skill shelf has entries, the bridge exposes them as prompts and through `skills_list`, `skill_read`, `skills_library` and `skills_assign`.
- Other docs: [docs/API.md](docs/API.md), [docs/TRANSFORM-OPERATIONS.md](docs/TRANSFORM-OPERATIONS.md), [docs/DASHBOARD-ACTIONS.md](docs/DASHBOARD-ACTIONS.md), [docs/DASHBOARDS_AS_CODE.md](docs/DASHBOARDS_AS_CODE.md).

## Screens

<details>
<summary>Screenshots</summary>

<img src="docs/media/datasets-workbench.png" width="420" alt="Datasets workbench"> <img src="docs/media/charts.png" width="420" alt="Charts">
<img src="docs/media/models.png" width="420" alt="Models"> <img src="docs/media/mobile-datasets.png" width="200" alt="Datasets on mobile">
<img src="docs/media/lab-explore.png" width="420" alt="Lab Explore"> <img src="docs/media/lab-models.png" width="420" alt="Lab Models">
<img src="docs/media/lab-diagnose.png" width="420" alt="Lab Diagnose"> <img src="docs/media/lab-optimize.png" width="420" alt="Lab Optimize">
<img src="docs/media/lab-compare.png" width="420" alt="Lab Compare and drift"> <img src="docs/media/lab-pipeline.png" width="420" alt="Lab Pipeline">
<img src="docs/media/lab-report.png" width="420" alt="Lab Report"> <img src="docs/media/lab-explore-mobile.png" width="200" alt="Lab Explore on mobile"> <img src="docs/media/lab-pipeline-mobile.png" width="200" alt="Lab Pipeline on mobile">

</details>

## Project layout

| Path | Contents |
| --- | --- |
| `nightingale/` | Python package: API, workbench engine, Lab, dashboards as code, story, scenarios, process mining and the other tools |
| `client/` | React/Vite interface |
| `fusion/` | Module shell, static tool catalogue and Calculation interface source |
| `laplaces_hoard/` | Native Calculation API and engines |
| `mcp_server.py` | MCP stdio bridge |
| `faustus-plugin.json` | Faustus plugin manifest |
| `scripts/` | `launch.py`, `dev.py` |
| `tests/` | Test suite |
| `docs/` | Reference docs and screenshots |
| `data/` | Default local runtime data, including module settings, databases, exports and charts |

## Development

Install the test dependencies from `requirements-dev.txt` in the same environment.

```bash
venv/bin/python -m pytest -q     # Windows: venv\Scripts\python -m pytest -q
```

[MIT licence](LICENSE).

The read-only `nightingale_link_health` tool takes no arguments. Its authenticated HTTP call returns the app ID and status without opening datasets or starting the data or calculation modules.
