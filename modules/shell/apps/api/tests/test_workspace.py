import json
import re

import pytest

from src.activation import Local
from src.documents import Renderer
from src.workspace import Bundle


@pytest.fixture
def inputs(pin, release):
    return {
        "application": {"name": "Example", "home": "/reports", "revision": "one", "products": [pin]},
        "releases": [release],
    }


@pytest.mark.parametrize(
    "patch",
    [
        {"version": "3"},
        {"id": "different-id"},
        {"sdk": 2},
        {"sdk": True},
        {"entry": "//example.com/assets/file-abcd1234.js"},
        {"entry": "assets/entry.js"},
        {"entry": "assets/entry-abcd1234.css"},
        {"styles": ["assets/../test-abcd1234.css"]},
        {"unknown": True},
        {"routes": []},
    ],
)
def test_bad_release(inputs, patch):
    inputs["releases"][0].update(patch)
    with pytest.raises(ValueError):
        Renderer().prepare(Bundle.model_validate(inputs))


@pytest.mark.parametrize(
    "patch",
    [
        {"path": ""},
        {"id": "list"},
        {"path": "/%2F"},
        {"path": "/../other"},
        {"layout": "bad"},
        {"title": " "},
        {"subpaths": "yes"},
        {"imports": ["assets/a-12345678.css"]},
    ],
)
def test_bad_page(inputs, patch):
    inputs["releases"][0]["routes"][1].update(patch)
    with pytest.raises(ValueError):
        Renderer().prepare(Bundle.model_validate(inputs))


@pytest.mark.parametrize(
    "patch",
    [
        {"basePath": "/products"},
        {"basePath": "/shell"},
        {"basePath": "/readyz"},
        {"basePath": "/mcp"},
        {"navigation": [{"route": "missing", "label": "Title"}]},
        {"navigation": [{"route": "list", "label": "Title"}] * 2},
        {"version": "../other"},
    ],
)
def test_bad_registration(inputs, patch):
    inputs["application"]["products"][0].update(patch)
    with pytest.raises(ValueError):
        Renderer().prepare(Bundle.model_validate(inputs))


def test_bootstrap_and_route_ownership(inputs):
    inputs["application"]["name"] = "</script><script>alert(1)</script>"
    rev = Renderer().prepare(Bundle.model_validate(inputs))
    editor = rev.document("/reports/edit")
    html = editor.raw.decode()
    assert "<script>alert" not in html
    workspace = json.loads(re.search(r'id="workspace">(.*?)</script>', html)[1])
    assert workspace["name"] == inputs["application"]["name"]
    assert workspace["products"][0]["navigation"] == [{"route": "/reports", "label": "My reports"}]
    assert workspace["products"][0]["apiBase"] == "/products/report-fork/api"
    assert "react" in json.loads(re.search(r'type="importmap">(.*?)</script>', html)[1])["imports"]
    assert b"assets/edit-12345678.js" in editor.raw
    assert b"assets/edit-12345678.js" not in rev.document("/").raw
    assert rev.document("/") is rev.document("/reports")
    assert rev.document("/reports/edit/42/tab") is editor
    assert rev.document("/reports/edit/") is editor
    assert b"assets/edit-12345678.js" not in rev.document("/reports/edit/help").raw
    assert rev.document("/reports/editor/42") is None
    assert rev.document("/reports/other") is None


def test_local_commit_and_recovery(tmp_path, inputs):
    products = tmp_path / "products"
    assets = products / "report-fork/assets"
    assets.mkdir(parents=True)
    entry = assets / "entry-12345678.js"
    entry.write_text("entry")
    (assets / "edit-12345678.js").write_text("edit")
    file = tmp_path / "releases/report-fork/2.0.0.json"
    file.parent.mkdir(parents=True)
    file.write_text(json.dumps(inputs["releases"][0]))
    config = Local(tmp_path / "application.json", tmp_path / "state.json", products)
    renderer = Renderer()
    config.config.write_text(json.dumps(inputs["application"]))
    assert config.load(renderer).id == "one"
    saved = config.state.read_bytes()
    config.config.write_text(json.dumps({**inputs["application"], "revision": "two"}))
    entry.write_bytes(b"")
    with pytest.raises(ValueError):
        config.load(renderer)
    assert config.state.read_bytes() == saved
    entry.unlink()
    entry.symlink_to(config.state)
    with pytest.raises(ValueError):
        config.load(renderer, recover=True)
    entry.unlink()
    entry.write_text("entry")
    assert config.load(renderer).id == "two"
    config.config.write_text("{}{}")
    assert config.load(renderer, recover=True).id == "two"
    config.config.write_text(json.dumps({**inputs["application"], "home": "/missing"}))
    with pytest.raises(ValueError):
        config.load(renderer)
    assert config.load(renderer, recover=True).id == "two"
