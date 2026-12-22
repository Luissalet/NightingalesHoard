"""FastAPI application factory: request guard, API routers, static SPA."""

from __future__ import annotations

import logging
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from . import __version__, applang, branch, family_materials, knowledge_status
from .api import ROUTERS
from .config import Config
from .hoard_link import fam_open, fam_proposals, family
from .hoard_link.copilot import install_copilot
from .hoard_link.guard import install_guard
from .hoard_link.service import health_router, install_error_handlers, install_pwa, install_spa
from .services import Services

SERVICE = "nightingale-hoard"
STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(config: Config | None = None, services: Services | None = None) -> FastAPI:
    config = config or Config.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        svc = services or Services(config)
        app.state.services = svc
        # the language a caller that does not ask for one gets (an agent, a script): the app's own, Spanish by default
        applang.configure(config.data_dir)
        family.configure("nightingale", str(config.data_dir), token_file=str(config.token_path))  # calls to sibling apps through the hub
        logging.getLogger("nightingale").info("Nightingale's Hoard %s - data in %s", __version__, config.data_dir)
        try:
            yield
        finally:
            app.state.proposals.close()
            await asyncio.to_thread(svc.stop)

    app = FastAPI(title="Nightingale's Hoard", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.config = config
    app.state.proposals = branch.build(app, config.data_dir)

    install_guard(app, port_getter=lambda: config.port, allowed_env="NIGHTINGALE_ALLOWED_HOSTS", allowed_hosts=config.allowed_hosts)
    install_error_handlers(app)  # one {"error", "code"} envelope: HTTP errors, validation, AppError, 500
    # ``knowledge``: the ontology (read) and publish lanes the hub's memory panel shows (counts only)
    app.include_router(health_router(SERVICE, __version__, extra=lambda: {
        "dataDirConfigured": config.data_dir_configured, "demo": config.demo,
        "knowledge": knowledge_status.block(getattr(app.state, "services", None))}))
    for router in ROUTERS:
        app.include_router(router)
    # Family links: hoard:// addresses in stories and dashboard panels become «app · title» links. Mounted in the data
    # module, so the page reaches them at /data/api/family/open and /data/api/family/uri-links.js.
    fam_open.install_fastapi(app)
    fam_proposals.install_fastapi(app, app.state.proposals)
    family_materials.install(app)
    install_pwa(app, name="Nightingale's Hoard", short_name="Nightingale", theme="#212120", background="#212120", cache="nightingale-hoard",
                lang="en", static_dir=STATIC_DIR, version=__version__)
    # The Faustus panel on every page (relay, launcher, injection). Explicit because family.configure runs in the
    # lifespan, after install_spa would have looked for it; the conversation and the tools live in Faustus.
    install_copilot(app, "nightingale", str(config.data_dir), app_name="Nightingale's Hoard")
    install_spa(app, STATIC_DIR)  # last: everything that is not an API route or a real file is the single page app
    return app
