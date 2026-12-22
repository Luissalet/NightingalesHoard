"""Synthetic integration of native workbench and calculation lifetimes."""
import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from nightingale.config import Config
from fusion.app import create_app


def test_catalog_is_static_and_every_engine_starts_off(tmp_path):
    script = """
import sys, tempfile
from pathlib import Path
from fastapi.testclient import TestClient
from nightingale.config import Config
from fusion.app import create_app
from mcp_server import catalog
with TestClient(create_app(Config(data_dir=Path(tempfile.mkdtemp()))),base_url='http://127.0.0.1:5189') as client:
    assert all(not m['enabled'] for m in client.get('/api/modules').json()['modules'])
    listed = client.get('/api/agent/tools').json()['tools']
    assert sorted(t['name'] for t in listed) == sorted(t['name'] for t in catalog())
    assert 'nightingale.services' not in sys.modules
    assert 'laplaces_hoard.api' not in sys.modules
    assert 'duckdb' not in sys.modules
    assert client.put('/api/modules/calculation',json={'enabled':True}).status_code == 200
    assert 'duckdb' not in sys.modules
    result = client.post('/calculation/api/ui/calc',json={'expression':'2+2'})
    assert result.status_code == 200, result.text
    assert result.json()['exact'] == '4'
    assert 'duckdb' not in sys.modules
    assert 'nightingale.services' not in sys.modules
"""
    subprocess.run([sys.executable, "-c", script], check=True, cwd=Path(__file__).parents[1])


def test_agent_link_health_does_not_start_data_or_calculation(tmp_path, monkeypatch):
    import fusion.app
    from mcp_server import catalog

    def forbidden(*args, **kwargs):
        raise AssertionError("Health tried to start a module")

    monkeypatch.setattr(fusion.app, "factory", forbidden)
    app = create_app(Config(data_dir=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:5189") as client:
        tools = client.get("/api/agent/tools").json()["tools"]
        probe = next(row for row in tools if row["name"] == "nightingale_link_health")
        assert probe["annotations"]["readOnlyHint"] is True
        assert not probe["inputSchema"].get("required")
        assert probe == next(row for row in catalog() if row["name"] == probe["name"])
        body = {"name": probe["name"], "arguments": {}}
        assert client.post("/api/agent/call", json=body).status_code == 401
        headers = {"Authorization": "Bearer " + app.state.token}
        response = client.post("/api/agent/call", json=body, headers=headers)
        assert response.status_code == 200
        assert response.json() == {"ok": True, "app": "nightingale", "status": "ready"}
        assert all(module.app is None for module in app.state.modules.values())
        assert not any((tmp_path / folder).exists() for folder in ("data", "calculation"))


def test_independent_calculation_data_and_collisions(tmp_path):
    app = create_app(Config(data_dir=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:5189") as client:
        headers = {"Authorization": "Bearer " + app.state.token}
        def call(name, arguments={}):
            return client.post('/api/agent/call', headers=headers, json={"name": name, "arguments": arguments})
        assert call('calc', {"expression": "0.1+0.2"}).status_code == 409
        assert client.put('/api/modules/calculation', json={"enabled": True}).status_code == 200
        answer = call('calc', {"expression": "0.1+0.2"})
        assert answer.status_code == 200, answer.text
        assert answer.json()['exact'] == '3/10'
        assert app.state.modules['calculation'].app.state.lh._catalog is None
        assert not app.state.modules['data'].status()['enabled']
        assert client.get('/calculation/').status_code == 200
        assert client.put('/api/modules/data', json={"enabled": True}).status_code == 200
        result = call('data_ingest', {"kind": "paste", "text": "x,y\n1,2\n3,4\n", "name": "synthetic"})
        assert result.status_code == 200, result.text
        listing = call('data_list').json()
        assert 'synthetic' in str(listing)
        assert call('laplace_data_list').status_code == 200
        forwarded = call('laplace_data_list', {"target": "nightingale"})
        assert forwarded.status_code == 200, forwarded.text
        assert 'synthetic' in str(forwarded.json())
        assert client.post('/api/modules/stop-all').status_code == 200
        assert all(not m.app for m in app.state.modules.values())
        assert json.loads((tmp_path/'modules.json').read_text())['enabled'] == []


def test_ui_assets_and_paths_keep_module_prefix(tmp_path):
    app = create_app(Config(data_dir=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:5189") as client:
        assert client.get('/').status_code == 200
        assert client.put('/api/modules/calculation', json={"enabled": True}).status_code == 200
        html = client.get('/calculation/').text
        assert '/calculation/assets/' in html
        assert '/calculation/calculation/' not in html
        import re
        script = re.search(r'src="(/calculation/assets/[^"]+\.js)"', html).group(1)
        asset = client.get(script)
        assert asset.status_code == 200
        assert asset.content == (Path(__file__).parents[1] / 'fusion' / 'calculation-static' / 'assets' / script.rsplit('/',1)[1]).read_bytes()


def test_data_shutdown_drains_workers_without_blocking_health(tmp_path):
    import concurrent.futures
    import threading
    import time
    app = create_app(Config(data_dir=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:5189") as client:
        assert client.put('/api/modules/data', json={'enabled': True}).status_code == 200
        release = threading.Event()
        started = threading.Event()
        def work():
            started.set()
            release.wait(10)
        service = app.state.modules['data'].app.state.services
        job = service.executor.submit(work)
        assert started.wait(2)
        with concurrent.futures.ThreadPoolExecutor() as pool:
            stopping = pool.submit(client.put, '/api/modules/data', json={'enabled': False})
            try:
                deadline = time.monotonic() + 2
                while not app.state.modules['data'].stopping and time.monotonic() < deadline:
                    time.sleep(.01)
                assert not stopping.done()
                assert json.loads((tmp_path/'modules.json').read_text())['enabled'] == []
                before = time.monotonic()
                assert client.get('/api/health').status_code == 200
                assert time.monotonic() - before < 1
            finally:
                release.set()
            assert stopping.result(timeout=3).status_code == 200
        assert job.done()
        assert app.state.modules['data'].app is None


def test_stdio_discovery_works_with_no_server_or_data(tmp_path):
    import asyncio
    import os
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
    root = Path(__file__).parents[1]
    catalog = json.loads((root / 'fusion' / 'catalog.json').read_text(encoding='utf-8'))
    schemas = {tool['name']: tool['inputSchema'] for tool in catalog}
    controls = {'nightingale_link_health', 'nightingale_modules', 'nightingale_set_module'}
    assert len(schemas) == len(catalog)

    async def discover():
        params = StdioServerParameters(command=sys.executable, args=[str(root/'mcp_server.py')],
            env={**os.environ, 'NIGHTINGALE_URL': 'http://127.0.0.1:1', 'NIGHTINGALE_DATA_DIR': str(tmp_path/'no-data')})
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                tools = await session.list_tools()
                assert len(tools.tools) == len(catalog) + len(controls)
                assert {tool.name for tool in tools.tools} == schemas.keys() | controls
                assert {tool.name: tool.inputSchema for tool in tools.tools if tool.name not in controls} == schemas
                assert {'calc', 'data_ingest', 'laplace_data_query', 'data_join_preview'} <= {tool.name for tool in tools.tools}
    asyncio.run(discover())
    assert not (tmp_path/'no-data').exists()


def mock_copilot_transport(monkeypatch):
    """Exercise the native relay and origin rewriting without any model/network."""
    import httpx
    original = httpx.AsyncClient
    calls = []
    async def upstream(request):
        calls.append(request)
        if request.method == 'GET' and request.url.path == '/api/hoard-copilot/capabilities':
            return httpx.Response(200, json={'contract_version': '1.0'})
        assert request.method == 'POST' and request.url.path == '/api/session'
        return httpx.Response(200, json=json.loads(request.content))
    def local_client(*args, **kwargs):
        kwargs.setdefault('transport', httpx.MockTransport(upstream))
        return original(*args, **kwargs)
    monkeypatch.setattr(httpx, 'AsyncClient', local_client)
    return calls


def test_copilot_preserves_each_native_identity_and_history_space(tmp_path, monkeypatch):
    mock_copilot_transport(monkeypatch)
    (tmp_path/'copilot-space-id').write_text('shell-space', encoding='utf-8')
    paths = {key: tmp_path/('native-' + key) for key in ('data', 'calculation')}
    for key, path in paths.items():
        path.mkdir()
        (path/'copilot-space-id').write_text('history-' + key, encoding='utf-8')
    (tmp_path/'modules.json').write_text(json.dumps({'enabled': [], 'data_paths': {key: str(path) for key,path in paths.items()}}), encoding='utf-8')
    app = create_app(Config(data_dir=tmp_path))
    with TestClient(app, base_url='http://127.0.0.1:5189') as client:
        for key, native_id in (('data', 'nightingale'), ('calculation', 'laplace')):
            assert client.put('/api/modules/' + key, json={'enabled': True}).status_code == 200
            page = 'http://127.0.0.1:5189/' + key + '/'
            scoped = client.get('/api/copilot/info', headers={'Referer': page})
            direct = client.get('/' + key + '/api/copilot/info', follow_redirects=False)
            for response in (scoped, direct):
                assert response.status_code == 200, response.text
                info = response.json()
                assert info['app_id'] == info['tool_server_id'] == native_id
                assert info['data_space_id'] == 'history-' + key
            for route, headers in (('/api/copilot/proxy', {'Referer': page}), ('/' + key + '/api/copilot/proxy', {})):
                response = client.post(route, headers=headers, json={'path': '/api/session', 'method': 'POST',
                    'body': {'context': {'origin': {'app_id': 'stale', 'extra': 'keep'}}, 'hoard_context': {'origin': {'data_space_id': 'stale'}}}}, follow_redirects=False)
                assert response.status_code == 200, response.text
                body = response.json()
                assert body['context']['origin'] == {'app_id': native_id, 'data_space_id': 'history-' + key, 'extra': 'keep'}
                assert body['hoard_context']['origin'] == {'app_id': native_id, 'data_space_id': 'history-' + key}
        for referer in (None, 'http://example.org/calculation/', 'http://127.0.0.1:5190/calculation/', 'https://127.0.0.1:5189/calculation/', 'http://127.0.0.1:5189/calculation-other/', 'http://[invalid'):
            info = client.get('/api/copilot/info', headers={'Referer': referer} if referer else {}).json()
            assert info['app_id'] == info['tool_server_id'] == 'nightingale'
            assert info['data_space_id'] == 'shell-space'
        central = client.post('/api/copilot/proxy', json={'path': '/api/session', 'method': 'POST', 'body': {'context': {}}})
        assert central.status_code == 200
        assert central.json()['context']['origin'] == {'app_id': 'nightingale', 'data_space_id': 'shell-space'}


def test_copilot_off_is_inert_for_canonical_and_prefixed_routes(tmp_path, monkeypatch):
    calls = mock_copilot_transport(monkeypatch)
    app = create_app(Config(data_dir=tmp_path))
    with TestClient(app, base_url='http://127.0.0.1:5189') as client:
        for key in ('data', 'calculation'):
            before = sorted(str(path.relative_to(tmp_path)) for path in tmp_path.rglob('*'))
            page = 'http://127.0.0.1:5189/' + key + '/'
            for route, headers in (('/api/copilot/', {'Referer': page}), ('/' + key + '/api/copilot/', {})):
                assert client.get(route + 'info', headers=headers, follow_redirects=False).status_code == 409
                assert client.post(route + 'proxy', headers=headers, json={'path': '/api/session'}, follow_redirects=False).status_code == 409
            assert sorted(str(path.relative_to(tmp_path)) for path in tmp_path.rglob('*')) == before
        assert not calls
        assert all(module.app is None for module in app.state.modules.values())


def test_dock_frames_from_a_known_faustus_origin_only(tmp_path):
    app = create_app(Config(data_dir=tmp_path))
    framed = {"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate", "sec-fetch-dest": "iframe"}
    with TestClient(app, base_url="http://127.0.0.1:5189") as client:
        assert client.get("/", headers={**framed, "referer": "http://127.0.0.1:7000/"}).status_code != 403
        assert client.get("/", headers={**framed, "referer": "https://evil.example/"}).status_code == 403
        assert client.get("/", headers={**framed, "sec-fetch-dest": "embed", "referer": "http://127.0.0.1:7000/"}).status_code == 403


def test_copilot_info_does_not_discover_destinations(tmp_path, monkeypatch):
    from nightingale.hoard_link import where

    probes = []
    calls = mock_copilot_transport(monkeypatch)

    def discover(configured, document=None, *, hub=None):
        probes.append(True)
        return ["http://127.0.0.1:9"]

    monkeypatch.setattr(where, "faustus_urls", discover)
    app = create_app(Config(data_dir=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:5189") as client:
        response = client.get("/api/copilot/info")
        assert response.status_code == 200
        assert probes == calls == []
        assert response.json()["destination"] == "unknown"
        assert response.json()["settings_url"] is None

        assert client.get("/api/copilot/info?recheck=true").json()["destination"] == "pc"
        assert len(probes) == len(calls) == 1
        assert client.get("/api/copilot/info").json()["settings_url"] == "http://127.0.0.1:9/studio/settings"
        assert len(probes) == len(calls) == 1


def test_laplace_link_health_never_dispatches_to_module(tmp_path, monkeypatch):
    app = create_app(Config(data_dir=tmp_path))
    module = app.state.modules["calculation"]

    async def forbidden(*args, **kwargs):
        raise AssertionError("A link probe reached the native module")

    from fusion.native_response import NativeResponse
    monkeypatch.setattr(NativeResponse, "__call__", forbidden)
    monkeypatch.setattr(module, "set_enabled", forbidden)
    with TestClient(app, base_url="http://127.0.0.1:5189") as client:
        files = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
        name = "laplace_link_health"
        payload = {"name": name, "tool": name, "arguments": {}, "caller": "hub-link-check"}
        headers = {"Authorization": "Bearer " + app.state.token}
        prefix = "/calculation/api/agent"
        catalogue = client.get(prefix + "/tools").json()
        assert catalogue["app"] == "laplace" and catalogue["instructions"]
        tools = catalogue["tools"]
        assert [row["name"] for row in tools].count(name) == 1
        manifest_path = Path(__file__).resolve().parents[1] / "compatibility/laplace/faustus-plugin.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["x-family"]["link_check"]["tools"] == [row["name"] for row in tools]
        probe = next(row for row in tools if row["name"] == name)
        assert probe["annotations"]["readOnlyHint"]
        assert probe["inputSchema"]["additionalProperties"] is False
        assert name not in {row["name"] for row in client.get("/api/agent/tools").json()["tools"]}
        for url in (prefix + "/call", prefix + "/call/", prefix.upper() + "/CALL",
                    prefix.replace("/api", "//api") + "/call", prefix + "/call?probe=1"):
            response = client.post(url, json=payload, headers=headers)
            assert response.status_code == 200
            assert response.json() == {"ok": True, "app": "laplace", "status": "ready"}
        assert client.post(prefix + "/call", json=payload).status_code == 401
        assert client.post(prefix + "/call", json=payload, headers={**headers, "Origin": "https://example.invalid"}).status_code == 403
        for invalid in ({**payload, "arguments": {"extra": 1}}, {**payload, "tool": "other"}, {**payload, "args": []}):
            assert client.post(prefix + "/call", json=invalid, headers=headers).status_code == 400
        for url in (prefix + "/" + name, prefix.upper() + "/" + name + "/", "/calculation/api/ui/call"):
            assert client.post(url, json=payload, headers=headers).status_code == 404
        assert all(m.app is None for m in app.state.modules.values())
        assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == files

        from starlette.responses import JSONResponse

        async def capture(self, scope, receive, send):
            ordinary = json.loads((await receive())["body"])
            await JSONResponse(ordinary)(scope, receive, send)

        monkeypatch.setattr(NativeResponse, "__call__", capture)
        ordinary = {"name": tools[0]["name"], "arguments": {"example": "payload"}}
        assert client.post(prefix + "/call", json=ordinary, headers=headers).json() == ordinary


def test_choices_left_empty_by_a_power_cut_do_not_stop_the_app(tmp_path):
    from fusion.runtime import keep_choices, read_choices

    path, saved = tmp_path / "modules.json", {"enabled": ["uno"], "data_paths": {"uno": "E:/otra carpeta"}}
    assert read_choices(path) == {}
    keep_choices(path, saved)
    for broken in (b"", b'{"enab', bytes(40)):
        path.write_bytes(broken)
        assert read_choices(path) == saved
    (tmp_path / "modules.last.json").unlink()
    assert read_choices(path) == {} and (tmp_path / "modules.broken.json").exists()
