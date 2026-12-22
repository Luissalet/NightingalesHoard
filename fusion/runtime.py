"""One ASGI process with explicit, independently owned module lifetimes.

Catalog discovery never imports an engine. A disabled module has no database
connection, worker, collector, watcher or listening socket.
"""
from __future__ import annotations

import asyncio
import json
import secrets
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StrictBool

from nightingale.hoard_link.atomic import write_json_atomic
from nightingale.hoard_link.where import hub_url


class Toggle(BaseModel):
    enabled: StrictBool


class Module:
    def __init__(self, spec, data_dir, factory):
        self.spec = spec
        self.data_dir = Path(data_dir)
        self.factory = factory
        self.app = None
        self.stack = None
        self.lock = asyncio.Lock()
        self.error = ""
        self.requests = {}
        self.stopping = False
        self.desired = False
        self.revision = 0

    def status(self):
        return {**self.spec, "enabled": self.app is not None,
                "data_dir": str(self.data_dir), "error": self.error}

    async def set_enabled(self, enabled, revision=None):
        async with self.lock:
            if revision is not None and revision != self.revision:
                return self.status()
            if enabled == (self.app is not None):
                return self.status()
            self.error = ""
            if enabled:
                stack = AsyncExitStack()
                try:
                    app = await asyncio.to_thread(self.factory, self.spec["id"], self.data_dir)
                    await stack.enter_async_context(app.router.lifespan_context(app))
                except Exception as exc:
                    await stack.aclose()
                    self.error = f"{type(exc).__name__}: {exc}"
                    raise
                self.app, self.stack = app, stack
            else:
                # Close before reporting OFF; calls share this lock and cannot
                # resume or queue new work while shutdown is in progress.
                self.stopping = True
                try:
                    pending = list(self.requests)
                    for task in pending:
                        if self.requests.get(task):
                            task.cancel()
                    if pending:
                        await asyncio.gather(*pending, return_exceptions=True)
                    try:
                        await self.stack.aclose()
                    finally:
                        self.app = self.stack = None
                except Exception as exc:
                    self.error = f"{type(exc).__name__}: {exc}"
                    raise
                finally:
                    self.stopping = False
            return self.status()

    async def request(self, method, path, **kwargs):
        async with self.lock:
            if self.app is None:
                raise HTTPException(409, detail={"error": "module_disabled", "module": self.spec["id"]})
            transport = httpx.ASGITransport(app=self.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
                return await client.request(method, path, **kwargs)


def link_health_definition(product):
    return {"name": product + "_link_health",
            "description": "Check the HTTP tool connection. Comprobar la conexión HTTP de herramientas.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            "annotations": {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False}}


def read_choices(path):
    """Which modules are on and where each one keeps its data. A power cut can leave this file empty: then its twin is read,
    and without one the app opens with everything off instead of not opening."""
    for one in (path, path.with_name("modules.last.json")):
        try:
            saved = json.loads(one.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(saved, dict):
            return saved
    if path.exists():
        path.replace(path.with_name("modules.broken.json"))
    return {}


def keep_choices(path, payload):
    write_json_atomic(path, payload)
    write_json_atomic(path.with_name("modules.last.json"), payload)


def create_runtime(*, name, product, root, data_dir, specs, factory, port):
    root, data_dir = Path(root), Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    token_path = data_dir / "mcp-token"
    if not token_path.exists():
        token_path.write_text(secrets.token_hex(32), encoding="utf-8")
    token = token_path.read_text(encoding="utf-8").strip()
    settings_path = data_dir / "modules.json"
    saved = read_choices(settings_path)
    if saved:
        keep_choices(settings_path, saved)
    paths = saved.get("data_paths", {})
    modules = {s["id"]: Module(s, paths.get(s["id"], data_dir if s["id"] == "data" else data_dir / s["id"]), factory) for s in specs}
    for key, module in modules.items():
        module.desired = key in saved.get("enabled", [])
    native_factory = factory
    running_loop = None

    def build_native(key, path):
        instance = native_factory(key, path)
        if key == "calculation":
            def workbench_call(tool, args):
                data = modules["data"]
                if data.app is None or data.stopping:
                    from laplaces_hoard.engines.data import DataError
                    raise DataError("Datos está desactivado. Actívalo en Funciones para consultar el workbench.")
                token = (data.data_dir / "mcp-token").read_text(encoding="utf-8").strip()
                result = asyncio.run_coroutine_threadsafe(data.request("POST", "/api/agent/call",
                    json={"name": tool, "arguments": args},
                    headers={"Host": f"127.0.0.1:{port}", "Authorization": "Bearer " + token}), running_loop).result()
                if result.is_error:
                    from laplaces_hoard.engines.data import DataError
                    raise DataError(str(result.json()))
                return result.json()
            instance.state.lh.workbench_call = workbench_call
        return instance

    for module in modules.values():
        module.factory = build_native
    catalog = json.loads((root / "catalog.json").read_text(encoding="utf-8"))
    by_name = {t["name"]: t for t in catalog}
    from nightingale.hoard_link.family import descriptions_from_fastmcp_source
    alias_instructions = descriptions_from_fastmcp_source(
        str(root.parent / "laplaces_hoard" / "mcp_server.py")
    ).get("__instructions__", "")
    alias_link_health = {
        "name": "laplace_link_health",
        "description": "Comprueba el enlace con Laplace. / Check the Laplace link.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "idempotentHint": True,
                        "destructiveHint": False, "openWorldHint": False},
    }
    alias_tools = [
        dict({key: value for key, value in row.items() if key not in ("module", "native_name")},
             name=row.get("native_name", row["name"]))
        for row in catalog if row.get("module") == "calculation"
    ]

    def persist():
        payload = {"enabled": [k for k, m in modules.items() if m.desired], "data_paths": paths}
        keep_choices(settings_path, payload)

    @asynccontextmanager
    async def lifespan(app):
        nonlocal running_loop
        running_loop = asyncio.get_running_loop()
        try:
            for key in saved.get("enabled", []):
                if key in modules:
                    try:
                        await modules[key].set_enabled(True)
                    except Exception:
                        pass  # The dashboard displays the module's error; others remain usable.
            yield
        finally:
            for module in reversed(list(modules.values())):
                if module.app is not None:
                    await module.set_enabled(False)

    app = FastAPI(title=name, lifespan=lifespan)
    app.state.modules = modules
    app.state.token = token
    app.state.data_dir = data_dir

    @app.middleware("http")
    async def local_request_guard(request, call_next):
        # Reuse the family's established host/origin protection.
        from nightingale.hoard_link import guard
        headers = dict(request.headers)
        # A framed navigation from the Faustus dock is let in when its parent is a known Faustus origin.
        dock = await asyncio.to_thread(guard._dock_origins, request.method, headers)
        verdict = guard.check_request(request.method, headers, port, (), strict_ports=True, faustus_origins=dock)
        if verdict:
            return JSONResponse({"error": verdict[1]}, status_code=verdict[0])
        # The shared launcher uses canonical URLs. Preserve the native app/tool
        # identity and adopted history space of the page that opened its copilot.
        path = "/" + "/".join(part for part in request.url.path.casefold().split("/") if part)
        if request.method == "GET" and path == "/calculation/api/agent/tools":
            return JSONResponse({"app": "laplace", "tools": [*alias_tools, alias_link_health],
                                 "instructions": alias_instructions, "contract": "shared"})
        if request.method == "POST" and path == "/calculation/api/agent/" + alias_link_health["name"]:
            return JSONResponse({"error": "Unknown tool route"}, status_code=404)
        if request.method == "POST" and path in ("/calculation/api/agent/call", "/calculation/api/ui/call"):
            try:
                body = await request.json()
            except ValueError:
                body = None
            if isinstance(body, dict) and alias_link_health["name"] in (body.get("name"), body.get("tool")):
                if path != "/calculation/api/agent/call":
                    return JSONResponse({"error": "Unknown tool route"}, status_code=404)
                auth = request.headers.get("authorization", "")
                if not auth.isascii() or not secrets.compare_digest(auth, "Bearer " + token):
                    return JSONResponse({"error": "Invalid token"}, status_code=401)
                if (any(body.get(key, alias_link_health["name"]) != alias_link_health["name"] for key in ("name", "tool"))
                        or any(body.get(key, {}) != {} for key in ("arguments", "args"))):
                    return JSONResponse({"error": "Invalid arguments"}, status_code=400)
                return JSONResponse({"ok": True, "app": "laplace", "status": "ready"})
        if request.url.path in ("/api/copilot/info", "/api/copilot/proxy"):
            try:
                page = urlsplit(request.headers.get("referer", ""))
                page_port = page.port or (443 if page.scheme == "https" else 80)
                own_port = request.url.port or (443 if request.url.scheme == "https" else 80)
                key = page.path.strip("/").split("/", 1)[0]
                if (page.scheme, page.hostname, page_port) == (request.url.scheme, request.url.hostname, own_port) and key in modules:
                    from .native_response import NativeResponse
                    return NativeResponse(modules[key], request.url.path.lstrip("/"), name=name, product=product, on_quit=persist)
            except ValueError:
                pass  # Malformed/foreign referers retain the shell's own copilot.
        return await call_next(request)

    def authorize(request):
        auth = request.headers.get("authorization", "")
        if not secrets.compare_digest(auth, "Bearer " + token):
            raise HTTPException(401, "Invalid token")

    def module_for(key):
        if key not in modules:
            raise HTTPException(404, "Unknown module")
        return modules[key]

    @app.get("/api/health")
    async def health():
        return {"service": product + "-hoard", "name": name, "version": "1.0.0", "status": "healthy",
                "modules": [m.status() for m in modules.values()]}

    async def running_hub() -> str:
        """The address of the Hub when it is there, for the link of the side bar; "" without one."""
        url = hub_url()
        try:
            async with httpx.AsyncClient(timeout=0.5) as client:
                return url if (await client.get(url + "/api/health")).is_success else ""
        except httpx.HTTPError:
            return ""

    @app.get("/api/modules")
    async def module_list():
        return {"name": name, "modules": [m.status() for m in modules.values()], "hub": await running_hub()}

    @app.put("/api/modules/{key}")
    async def toggle_module(key: str, body: Toggle):
        module = module_for(key)
        module.revision += 1
        revision = module.revision
        module.desired = body.enabled
        persist()
        try:
            result = await module.set_enabled(body.enabled, revision)
        except Exception as exc:
            if module.revision == revision:
                module.desired = False
            persist()
            action = "activar" if body.enabled else "desactivar"
            raise HTTPException(503, f"No se pudo {action} el módulo: {exc}") from exc
        persist()
        return result

    @app.post("/api/modules/stop-all")
    async def stop_all():
        requests = []
        for module in modules.values():
            module.revision += 1
            module.desired = False
            requests.append((module, module.revision))
        persist()
        errors = []
        for module, revision in requests:
            try:
                await module.set_enabled(False, revision)
            except Exception as exc:
                errors.append(f"{module.spec['id']}: {exc}")
        persist()
        if errors:
            raise HTTPException(503, "\n".join(errors))
        return await module_list()

    link_health = link_health_definition(product)
    controls = [
        link_health,
        {"name": product + "_modules", "description": "List modules, their enabled state and data locations. Does not start engines.",
         "inputSchema": {"type": "object", "properties": {}}},
        {"name": product + "_set_module", "description": "Explicitly enable or disable one module. All modules default OFF. Enable only when the user requests this function.",
         "inputSchema": {"type": "object", "properties": {"module": {"type": "string", "enum": list(modules)}, "enabled": {"type": "boolean"}}, "required": ["module", "enabled"]}},
    ]

    @app.get("/api/agent/tools")
    async def tools():
        return {"service": product + "-hoard", "tools": controls + [{k: v for k, v in t.items() if k not in ("module", "native_name")} for t in catalog],
                "instructions": "Independent modules, all OFF on first use. Never enable a collector merely to discover its tools. Existing tool names and schemas are preserved."}

    @app.post("/api/agent/call")
    async def call(request: Request):
        authorize(request)
        # The caller's mode, proposal, session and trace travel with the call.
        carried = {k: v for k, v in request.headers.items() if k.startswith("x-")}
        return await dispatch(await request.json(), carried)

    async def dispatch(payload, carried=None):
        tool, args = payload.get("name"), payload.get("arguments") or {}
        if tool == link_health["name"]:
            if payload.get("arguments") not in (None, {}):
                raise HTTPException(400, "Link health takes no arguments.")
            return {"ok": True, "app": product, "status": "ready"}
        if tool == product + "_modules":
            return await module_list()
        if tool == product + "_set_module":
            return await toggle_module(args.get("module"), Toggle(enabled=args.get("enabled")))
        if tool not in by_name:
            raise HTTPException(404, "Unknown tool")
        module = modules[by_name[tool]["module"]]
        if tool == "table_open" and module.app is None:
            # Someone sent a table here on purpose: the module it needs is turned on, like its switch would.
            await toggle_module(module.spec["id"], Toggle(enabled=True))
        module_token_file = module.data_dir / "mcp-token"
        module_token = module_token_file.read_text(encoding="utf-8").strip() if module_token_file.exists() else ""
        payload = {**payload, "name": by_name[tool].get("native_name", tool)}
        response = await module.request("POST", "/api/agent/call", json=payload,
                                        headers={**(carried or {}), "Host": f"127.0.0.1:{port}", "Authorization": "Bearer " + module_token})
        body = response.json()
        if module.spec["id"] == "calculation" and response.is_success and isinstance(body, dict) and body.get("id"):
            native_name = payload["name"]
            if native_name == "data_chart" or native_name in ("data_report", "report_rerun") and body.get("chart"):
                body["chart_url"] = f"http://127.0.0.1:{port}/calculation/api/charts/{body['id']}"
        return JSONResponse(body, status_code=response.status_code)

    @app.get("/")
    async def index(resume: str = ""):
        """The work comes first: the module that is on. The page of the modules opens here only when nothing is on, or when
        an address waits for its module."""
        on = next((key for key in ("data", "calculation") if module_for(key).app is not None), None)
        if on and not resume:
            return RedirectResponse(f"/{on}/", status_code=307)
        return FileResponse(root / "web" / "index.html")

    @app.get("/functions")
    async def functions():
        return FileResponse(root / "web" / "index.html")

    from nightingale.hoard_link.copilot import install_copilot
    install_copilot(app, product, str(data_dir), app_name=name, inject=False)

    app.mount("/static", StaticFiles(directory=root / "web"), name="static")

    # The family looks for an app's things, tables and proposals at its root; here they belong to the data module.
    from nightingale.hoard_link import fam_gestures
    fam_gestures.install_fastapi(app, app_id=product, name=name, root=root.parent)

    @app.api_route("/api/family/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"])
    async def family_route(path: str):
        from .native_response import NativeResponse
        return NativeResponse(module_for("data"), "api/family/" + path, name=name, product=product, on_quit=persist)

    @app.api_route("/{key}/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
    async def module_route(key: str, path: str, request: Request):
        module = module_for(key)
        if module.app is None and not path.startswith("api/"):
            # The module is off: the controls page keeps the address (``resume``) and opens it once the person turns the
            # module on. No fragment in the redirect, so the browser carries the original one (#/datasets/...) along.
            target = "/" + key + "/" + path + ("?" + request.url.query if request.url.query else "")
            return RedirectResponse("/?resume=" + quote(target, safe="/"), status_code=303)
        from .native_response import NativeResponse
        return NativeResponse(module, path, name=name, product=product, on_quit=persist)

    try:
        from nightingale.hoard_link.fast import install as install_shrink
        install_shrink(app)                 # text goes compressed to a phone
    except ImportError:                     # a copy of the common package from before it had it
        pass
    return app
