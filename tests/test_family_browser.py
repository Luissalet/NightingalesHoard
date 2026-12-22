"""Headless coverage of the built Data UI with an isolated store and invented family replies."""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import quote

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import Response

from conftest import ROOT, make_config
from nightingale import main, ontology
from nightingale.hoard_link import fam_open, fam_related
from nightingale.open_uri import term_digest
from nightingale.services import Services
from test_ontology_terms import Clock, FakeMemory

DATA = "region,amount\n" + "".join(f"{region},{n + start}\n" for n in range(12) for region, start in (("north", 5), ("south", 50)))
SEMANTIC = """version: 1
models:
  stock:
    dataset: sample_inventory
    dimensions:
      region: {column: region}
    metrics:
      total: {expr: "SUM(amount)"}
"""
DASHBOARD = """version: 1
name: Sample dashboard
model: stock
tabs:
  - name: Overview
    rows:
      - widgets:
          - type: text
            markdown: '**Sample** <b>literal</b> [file](file:///sample) hoard://nightingale/dataset/1'
"""
DATASETS = ("sample_inventory", "sample_empty", "sample_stopped", "sample_error")


@pytest.fixture(scope="session")
def browser_static(tmp_path_factory):
    pytest.importorskip("playwright.sync_api")
    existing = os.getenv("NIGHTINGALE_TEST_STATIC")
    if existing:
        path = Path(existing)
        assert (path / "index.html").is_file()
        return path
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm or not (ROOT / "node_modules/vite").exists():
        pytest.skip("install the frontend dependencies to run the browser tests")
    path = tmp_path_factory.mktemp("nightingale-browser-build")
    subprocess.run([npm, "run", "build", "--", "--outDir", str(path)], cwd=ROOT, timeout=180, check=True)
    return path


@pytest.fixture
def browser_app(tmp_path, monkeypatch, browser_static):
    from nightingale.dac import semantic, store

    monkeypatch.setattr(main, "STATIC_DIR", browser_static)
    monkeypatch.setenv(ontology.SETTING_ENV, "suggest")
    sock = socket.socket()
    sock.bind(("localhost", 0))
    port = sock.getsockname()[1]
    origin = f"http://localhost:{port}"
    cfg = make_config(tmp_path, port=port)
    svc = Services(cfg)
    svc.ontology = ontology.OntologyHints(cfg.data_dir, caller=FakeMemory(), clock=Clock())
    for name in DATASETS:
        svc.ingest_text(DATA, name)
    ids = {row["name"]: row["id"] for row in svc.meta.list_datasets()}
    chart = svc.chart_create(DATASETS[0], "bar", x="region", y="amount")["chart_id"]
    semantic.save(cfg, SEMANTIC)
    slug = store.put(cfg, DASHBOARD)["slug"]
    story = svc.story_build(DATASETS[0], rewrite=False)["story_id"]
    basic_dashboard = svc.dashboard_create("Sample board")["dashboard_id"]

    opened, asked = [], []
    def recall(query, *, timeout_s, **kwargs):
        query = query.split()[0]
        asked.append(query)
        if query == "sample_empty":
            return {"ok": True, "result": {"hits": []}}
        if query in ("sample_stopped", "sample_error"):
            return {"ok": False, "kind": "hub_down" if query == "sample_stopped" else "timeout"}
        assert timeout_s >= 3
        time.sleep(2.5)
        return {"ok": True, "result": {"hits": [{
            "uri": "hoard://sample/document/5", "kind": "document", "title": "Sample inventory instructions",
            "scope": {"sphere": "personal"}, "by_app": "sample", "snippet": "Stock notes.", "score": 0.9,
            "locator": "page:2",
        }]}}

    def target(uri, locator=None, **kwargs):
        return {"ok": True, "url": origin + "/data/#/datasets", "exact": True,
                "app": "sample", "app_name": "Sample", "action": "start"}

    def send(uri, locator=None, *, start, **kwargs):
        opened.append((uri, locator, start))
        return {"ok": True, "opened": True}

    monkeypatch.setattr(fam_related._know, "recall", recall)
    monkeypatch.setattr(fam_related, "_apps", lambda timeout: {"sample": {"name": "Sample", "url": origin}})
    monkeypatch.setattr(fam_open, "open_target", target)
    monkeypatch.setattr(fam_open, "open_in_app", send)
    monkeypatch.setattr(fam_open, "describe", lambda uri, **kw: {"ok": True, "title": "Sample dataset", "app": "Sample"})
    fam_related.forget()
    data_app = main.create_app(cfg, svc)
    outer = FastAPI(lifespan=lambda _: data_app.router.lifespan_context(data_app))

    @outer.get("/api/copilot/launcher.js")
    def shell_launcher():
        return Response(media_type="application/javascript")

    outer.mount("/data", data_app)
    server = uvicorn.Server(uvicorn.Config(outer, log_level="warning", ws="none"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        until = time.monotonic() + 30
        while not server.started and thread.is_alive() and time.monotonic() < until:
            time.sleep(0.02)
        assert server.started
        yield origin, ids, chart, slug, story, basic_dashboard, opened, asked
    finally:
        server.should_exit = True
        thread.join(timeout=20)
        sock.close()
        fam_related.forget()


def family(kind, ident):
    uri = f"hoard://nightingale/{kind}/{ident}"
    return "/data/#/open?uri=" + quote(uri, safe="")


@pytest.mark.parametrize(("width", "lang"), [(1440, "en"), (390, "es")])
def test_family_arrival_and_read_only_text(browser_app, width, lang):
    from playwright.sync_api import expect, sync_playwright

    origin, ids, chart, slug, story, dashboard, _, _ = browser_app
    with sync_playwright() as pw, pw.chromium.launch(headless=True, executable_path=os.getenv("NIGHTINGALE_TEST_CHROMIUM")) as browser:
        page = browser.new_page(viewport={"width": width, "height": 900}, reduced_motion="reduce")
        page.add_init_script(f"localStorage.setItem('nh_lang', '{lang}');")
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("response", lambda response: errors.append((response.status, response.url))
                if response.status >= 400 and response.url.startswith(origin + "/data/") else None)      # the rest is the shell of the suite
        for kind, ident, target in (
            ("dataset", ids[DATASETS[0]], DATASETS[0]), ("chart", chart, str(chart)), ("dashboard", slug, slug),
            ("term", term_digest("stock", "dimension", "region"), "region"),
            ("story", story, str(story)), ("saved-dashboard", dashboard, str(dashboard)),
        ):
            page.goto(origin + family(kind, ident))
            marked = page.locator("[data-hoard-arrived]")
            expect(marked).to_have_attribute("data-family-target", target, timeout=15_000)
            expect(marked).to_be_focused()
            expect(page.locator("html")).to_have_attribute("lang", lang)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), kind
            if kind == "dashboard":
                widget = page.get_by_test_id("dac-widget-text")
                expect(widget.get_by_text("<b>literal</b>", exact=False)).to_be_visible(timeout=15_000)
                expect(widget.locator("b")).to_have_count(0)
                expect(widget.get_by_role("link")).to_have_count(1)
            if kind == "term":
                assert marked.evaluate("(e) => e.value.slice(e.selectionStart, e.selectionEnd)").strip().startswith("region:")
        page.goto(origin + family("story", 999999))
        expect(page.get_by_role("alert")).to_contain_text("Este elemento ya no está" if lang == "es" else "This item is no longer here")
        expect(page.get_by_role("link", name="Volver a la lista" if lang == "es" else "Back to the list")).to_have_attribute("href", "#/story")
        assert len(errors) == 1 and errors[0][0] == 404 and "/api/open?" in errors[0][1], errors


@pytest.mark.parametrize(("width", "lang"), [(1440, "en"), (390, "es")])
def test_related_slow_empty_stopped_and_opening(browser_app, width, lang):
    from playwright.sync_api import expect, sync_playwright

    origin, ids, _, _, _, _, opened, asked = browser_app
    es = lang == "es"
    with sync_playwright() as pw, pw.chromium.launch(headless=True, executable_path=os.getenv("NIGHTINGALE_TEST_CHROMIUM")) as browser:
        page = browser.new_page(viewport={"width": width, "height": 900}, reduced_motion="reduce")
        page.add_init_script(f"localStorage.setItem('nh_lang', '{lang}');")
        page.goto(origin + family("dataset", ids[DATASETS[0]]))
        related = page.get_by_test_id("dataset-related")

        def look():      # on a phone the panel is behind its button
            tab = page.get_by_role("tab", name="Relacionado" if es else "Related")
            page.locator("main.ng-table").wait_for()
            if not tab.is_visible():
                page.get_by_role("button", name="Panel de la derecha" if es else "Side panel").click()
            tab.click()
            related.scroll_into_view_if_needed()

        look()
        expect(related.get_by_text("Sigue buscando…" if es else "Still looking…")).to_be_visible()
        link = related.get_by_role("link", name="Sample inventory instructions", exact=False)
        expect(link).to_be_visible(timeout=15_000)
        link.focus()
        page.keyboard.press("Enter")
        expect(page.get_by_role("button", name="Arrancar y abrir" if es else "Start and open")).to_be_visible()
        page.get_by_role("button", name="Arrancar y abrir" if es else "Start and open").click()
        expect(page.get_by_role("button", name="Arrancar y abrir" if es else "Start and open")).to_have_count(0)
        until = time.monotonic() + 10
        while not opened and time.monotonic() < until:
            time.sleep(0.02)
        assert opened == [("hoard://sample/document/5", "page:2", True)]

        for name, message in ((DATASETS[1], "Nada relacionado en otras aplicaciones" if es else "Nothing related in other apps"),
                              (DATASETS[2], "La memoria central no está en marcha." if es else "The central memory is not running."),
                              (DATASETS[3], "La memoria central no ha podido contestar." if es else "The central memory could not answer.")):
            with page.expect_response(f"**/api/datasets/{name}/related?*") as requested:
                page.goto(origin + family("dataset", ids[name]))
                expect(page.locator("main.ng-table")).to_have_attribute("data-hoard-title", name)
                look()
            assert requested.value.ok
            expect(related.get_by_text(message)).to_be_visible(timeout=15_000)
        assert set(asked) == set(DATASETS)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
