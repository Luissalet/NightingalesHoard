# Application and assistant API

The shell serves `GET /api/health`, `GET /api/modules`, `PUT /api/modules/{key}` and `POST /api/modules/stop-all`. The module keys are `data` and `calculation`.

The shared agent endpoints are `GET /api/agent/tools` and `POST /api/agent/call`. Calls require the shell's bearer token. See the [tool reference](MCP.md).

Native HTTP routes are mounted under `/data/api/` and `/calculation/api/`. Start the app and enable the module before calling its API. Disabled modules return HTTP 409 for API requests.

Business terms from the family's central memory (read-only suggestions, see the README): `GET /data/api/datasets/{name}/ontology` (`?version=`), `GET /data/api/knowledge/terms` (`dataset`, `term`, `limit`), and the setting `knowledge.ontology` with `GET` / `PUT /data/api/knowledge/settings` (`{"ontology": "suggest" | "off"}`).

The datasets as a catalog source for the central memory (schema only, see [KNOWLEDGE.md](KNOWLEDGE.md)): `GET /data/api/knowledge/catalog` describes them and the declaration without writing anything; `POST /data/api/knowledge/catalog/export` writes `<data dir>/knowledge/datasets-catalog.sqlite` (one empty table per dataset) and `datasets-catalog.json` (the declaration).

The shared family assistant uses the existing application server:

- `GET /api/copilot/info` returns the origin and stable data-space identity.
- `GET /api/copilot/launcher.js` starts the shared control and `GET /api/copilot/panel.js` provides the panel.
- `POST /api/copilot/proxy` relays requests to the configured Faustus service and supports streaming.

Credentials remain on the server. The panel relies on Faustus for the entire conversation loop, including history and agent execution. Nightingale relays its requests. The frontend context provider includes the current view, locale, native object IDs and complete unsaved editor fields. New or missing objects have no active ID. Turn completion refreshes native lists and clean editor fields while retaining unsaved text. Delayed dashboard loads check the current selection before applying a response or error.

## Charts and files from the page

Under `/data/api` in the shell:

- `POST /charts/preview`: the chart as it would be, without saving it. What is wrong with it comes as `error`, with status 200.
- `POST /sources/upload` (multipart `file`, optional `name`): keeps the file in `inbox/` of the data folder, without replacing one of the same name, and imports it.
