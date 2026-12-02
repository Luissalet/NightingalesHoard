"""Exercise failing native lifetimes through the fusion shell."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.testclient import TestClient

from fusion.app import create_app
from nightingale.config import Config


def test_failed_module_close_retires_module_and_can_restart(tmp_path, monkeypatch):
    app = create_app(Config(data_dir=tmp_path))
    module = app.state.modules["calculation"]
    attempts = []

    def with_failed_cleanup(*args):
        fail = not attempts

        @asynccontextmanager
        async def lifespan(app):
            yield
            if fail:
                raise RuntimeError("synthetic close failure")

        native = FastAPI(lifespan=lifespan)

        @native.get("/api/status")
        async def status():
            return {"ready": True}

        attempts.append(native)
        return native

    monkeypatch.setattr(module, "factory", with_failed_cleanup)
    with TestClient(app, base_url="http://127.0.0.1:5189") as client:
        assert client.put("/api/modules/calculation", json={"enabled": True}).status_code == 200
        response = client.put("/api/modules/calculation", json={"enabled": False})
        assert response.status_code == 503
        status = next(item for item in client.get("/api/health").json()["modules"]
                      if item["id"] == "calculation")
        assert status["enabled"] is False
        assert "synthetic close failure" in status["error"]
        assert client.get("/calculation/api/status").status_code == 409

        restarted = client.put("/api/modules/calculation", json={"enabled": True})
        assert restarted.status_code == 200
        assert restarted.json()["error"] == ""
        assert len(attempts) == 2 and attempts[0] is not attempts[1]
        assert client.get("/calculation/api/status").json() == {"ready": True}


def test_stop_all_closes_other_modules_after_a_failure(tmp_path, monkeypatch):
    app = create_app(Config(data_dir=tmp_path))
    for module_id, module in app.state.modules.items():
        def factory(*args, module_id=module_id):
            @asynccontextmanager
            async def lifespan(app):
                yield
                if module_id == "data":
                    raise RuntimeError("synthetic close failure")
            return FastAPI(lifespan=lifespan)

        monkeypatch.setattr(module, "factory", factory)

    with TestClient(app, base_url="http://127.0.0.1:5189") as client:
        for module_id in ("data", "calculation"):
            assert client.put(f"/api/modules/{module_id}", json={"enabled": True}).status_code == 200
        response = client.post("/api/modules/stop-all")
        assert response.status_code == 503
        assert "data: synthetic close failure" in response.json()["detail"]
        modules = client.get("/api/modules").json()["modules"]
        assert not any(item["enabled"] for item in modules)
