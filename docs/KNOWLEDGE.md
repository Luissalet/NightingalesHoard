# Nightingale and the family's central memory

Nightingale talks to the family's central memory in two directions, both read-only on the memory's side:

- **It reads** the ratified ontology (terms, joins, reviewed SQL) to annotate datasets. See the README section
  "Business terms from the central memory" and `nightingale/ontology.py`.
- **It declares** what it knows, so the memory's catalog can profile it and compile terms from it. This page covers
  that declaration.

## Two sources

| Source id | What | Where | How the memory learns of it |
|---|---|---|---|
| `nightingale` | Nightingale's own tables: `sources`, `datasets`, `versions`, `quality_rules`, `quality_results`, `charts`, `dashboards`, `models`, `stories`, `log` | `{DATA_DIR}/nightingale-meta.sqlite` | The static `x-knowledge` block of `faustus-plugin.json`, read by the memory's manifest sync |
| `nightingale-datasets` | The user's datasets: one table per dataset with its current columns and inferred types | `{DATA_DIR}/knowledge/datasets-catalog.sqlite`, generated on demand | Registered by whoever administers the memory, with the declaration Nightingale produces |

### The static block

The manifest declares the metadata database with an allowlist of tables. The memory's catalog samples values of
every visible column, so every column that can hold a user's words is hidden: names and titles, source paths and
options, step parameters and SQL, column lists, rule parameters, failing-row samples and messages, chart, dashboard
and story specs, model targets, features, parameters, metrics and artefact paths, and the analysis log's inputs,
summaries, errors and dataset names. What stays visible are keys, foreign keys, version numbers, kinds and operation
codes, counts, flags and timestamps. The foreign keys SQLite declares (`versions.dataset_id` -> `datasets.id`,
`quality_results.rule_id` -> `quality_rules.id`, `charts`/`models`/`stories`/`quality_rules.dataset_id` ->
`datasets.id`, `datasets.source_id` -> `sources.id`) become joins when the memory compiles its ontology, and each
table becomes a term (`dataset`, `version`, `chart`, `model`, ...).

`tests/test_knowledge_catalog.py` checks that every declared table and hidden column exists and that no other text
column is left visible.

### The datasets export

Datasets are not a fixed schema, so they cannot sit in the manifest's allowlist. `data_terms` with
`action="catalog"` (REST `GET /data/api/knowledge/catalog`) describes them and returns:

- `tables`: each dataset with its columns, the type declared in the export (the workbench type when SQLite reads it
  as a type name, otherwise its family such as `LIST` or `STRUCT`, or `TEXT`) and the original workbench type;
- `skipped`: datasets SQLite cannot hold apart (a name that differs from another only in letter case, or starts with
  `sqlite_`), and per table `dropped_columns` for the same reason;
- `catalog`: the declaration (`engine` `sqlite`, `path` `{DATA_DIR}/knowledge/datasets-catalog.sqlite`, `tables`,
  no hidden columns because the tables are empty);
- `source_data_dir`: the absolute data folder that `{DATA_DIR}` stands for;
- `register`: the same as ready arguments for the memory's `mopple_declare` tool.

With `export=true` (REST `POST /data/api/knowledge/catalog/export`) Nightingale also writes the SQLite file, with one
**empty** table per dataset, and `datasets-catalog.json` beside it with the declaration. No row and no value is ever
written. With no dataset left, an earlier export is removed. The export does not depend on the `knowledge.ontology`
setting and never contacts the memory. It is a snapshot: after datasets change, export again.

Because the tables are empty, the memory proposes terms for each dataset and for column names several datasets
share, but it keeps no name-suggested join between datasets (it only keeps those whose columns share values).

## Registering the datasets (for whoever administers the central memory)

Nightingale never does this itself.

1. Ask Nightingale for the export: `data_terms` with `{"action": "catalog", "export": true}`, or
   `POST /data/api/knowledge/catalog/export`. Note `register.arguments` from the answer (also in
   `<data dir>/knowledge/datasets-catalog.json`).
2. Register it in the memory: call `mopple_declare` with those arguments
   (`catalog`, `source_id: "nightingale-datasets"`, `data_dir`), or `POST /api/catalog/sources` on the memory with
   `{"source_id": "nightingale-datasets", "catalog": ..., "source_data_dir": ...}`.
3. Recompile: `mopple_ontology` with `{"action": "compile"}`. Review and ratify the proposed terms as usual.
4. When datasets change, repeat steps 1 to 3. A sync of the manifests (`mopple_ontology` `sync`) refreshes the
   `nightingale` source but does not touch `nightingale-datasets`.

The `nightingale` source needs no step: the memory's manifest sync reads the `x-knowledge` block through the hub.
