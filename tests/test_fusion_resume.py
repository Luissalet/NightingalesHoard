"""An address of the Data module while it is off: the controls page keeps it and opens it once the module is on; with
the module on, the family links (hoard:// addresses) are served under /data. Invented data only."""
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from fusion.app import create_app
from nightingale.config import Config

WEB = Path(__file__).resolve().parents[1] / "fusion" / "web"


def test_an_address_of_a_module_that_is_off_is_kept_for_after_turning_it_on(tmp_path):
    app = create_app(Config(data_dir=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:5189") as client:
        r = client.get("/data/datasets/ventas?version=2", follow_redirects=False)
        assert r.status_code == 303
        location = r.headers["location"]
        assert "#" not in location            # the browser keeps the address's own fragment across the redirect
        parts = urlsplit(location)
        assert parts.path == "/" and parse_qs(parts.query)["resume"] == ["/data/datasets/ventas?version=2"]
        assert client.get(location).status_code == 200                       # the controls page
        assert client.get("/data/api/datasets", follow_redirects=False).status_code == 409   # the API keeps its 409
        assert client.put("/api/modules/data", json={"enabled": True}).status_code == 200
        assert client.get("/data/datasets/ventas?version=2", follow_redirects=False).status_code == 200


def test_the_app_opens_at_its_work_and_functions_has_its_own_address(tmp_path):
    app = create_app(Config(data_dir=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:5189") as client:
        where = lambda: client.get("/", follow_redirects=False)
        assert where().status_code == 200                                    # nothing on: the modules
        assert client.put("/api/modules/calculation", json={"enabled": True}).status_code == 200
        assert where().headers["location"] == "/calculation/"
        assert client.put("/api/modules/data", json={"enabled": True}).status_code == 200
        assert where().headers["location"] == "/data/"
        assert 'id="modules"' in client.get("/functions", follow_redirects=False).text
        assert client.get("/?resume=%2Fdata%2F", follow_redirects=False).status_code == 200


def test_the_controls_page_opens_the_kept_address_only_inside_this_server():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    assert "get('resume')" in script and "location.replace(resume.target)" in script
    assert "/^\\/([a-z][a-z0-9_-]*)\\/(?![\\/\\\\])/" in script   # /<module>/..., never //host or /\\host
    assert 'id="resume"' in (WEB / "index.html").read_text(encoding="utf-8")


def test_family_links_are_served_by_the_data_module(tmp_path):
    app = create_app(Config(data_dir=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:5189") as client:
        assert client.put("/api/modules/data", json={"enabled": True}).status_code == 200
        js = client.get("/data/api/family/uri-links.js")
        assert js.status_code == 200 and "enhance" in js.text
        bad = client.get("/data/api/family/open", params={"uri": "not-an-address"})
        assert bad.status_code == 400 and bad.json() == {"ok": False, "reason": "bad_uri"}
