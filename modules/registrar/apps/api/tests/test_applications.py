"""Use an isolated PostgreSQL schema for each API test."""

import os
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from src.main import app

ROOT = "/registrar/applications"
CUSTOM = {"origin": "custom", "name": "Gauge Calibration", "purpose": "Calibrate gauges", "owner": "Quality"}
INSTALLED = {**CUSTOM, "origin": "installed", "product": "calibration", "version": "1.0.0"}


@pytest.fixture
def client(monkeypatch):
    if not os.getenv("TEST_DATABASE_URL"):
        pytest.skip("Set TEST_DATABASE_URL for isolated PostgreSQL tests")
    url = make_url(os.environ["TEST_DATABASE_URL"]).set(drivername="postgresql+psycopg")
    admin = create_engine(url)
    schema = f"registrar_test_{uuid4().hex}"
    with admin.begin() as connection:
        connection.execute(CreateSchema(schema))
    try:
        scoped = url.update_query_dict({"options": f"-csearch_path={schema}"})
        monkeypatch.setenv("DATABASE_URL", scoped.render_as_string(hide_password=False))
        monkeypatch.setenv("ONTOLOGY_URL", "http://ontology.invalid")
        with TestClient(app) as client:
            yield client
    finally:
        with admin.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        admin.dispose()


def test_register_before_code_then_link_and_upgrade(client):
    assert client.get("/health").is_success
    row = client.post(ROOT, json=CUSTOM).json()
    endpoint = f"{ROOT}/{row['id']}"
    patch = {k: v for k, v in INSTALLED.items() if k != "origin"}
    linked = client.put(endpoint, json={**patch, "revision": 1})
    assert linked.json()["origin"] == "custom"
    assert client.post(ROOT, json=INSTALLED).status_code == 409
    assert client.put(endpoint, json={**patch, "revision": 1}).status_code == 409
    body = {**patch, "revision": 2, "name": "Calibration", "version": "2.0.0"}
    updated = client.put(endpoint, json=body).json()
    assert updated["id"] == row["id"] and updated["version"] == "2.0.0"
    assert client.get(ROOT).json() == [updated]
    assert client.get(endpoint).json() == updated
    assert client.put(endpoint, json={**body, "revision": 3, "product": None, "version": None}).is_success
    assert client.post(ROOT, json=INSTALLED).is_success


def test_fork_has_independent_id_and_immutable_parent(client):
    parent = client.post(ROOT, json=INSTALLED).json()
    fork = {**CUSTOM, "origin": "fork", "parent_product": parent["product"], "parent_version": parent["version"]}
    row = client.post(ROOT, json=fork).json()
    assert row["id"] != parent["id"] and row["product"] is None
    assert row["parent_version"] == "1.0.0"
    assert client.put(f"{ROOT}/{row['id']}", json={**fork, "revision": 1}).status_code == 422
    for body in [
        {**fork, "parent_version": None},
        {**CUSTOM, "parent_product": "other"},
        {**INSTALLED, "version": None},
        {**INSTALLED, "product": None, "version": None},
        {**CUSTOM, "owner": " "},
        {**CUSTOM, "id": parent["id"]},
    ]:
        assert client.post(ROOT, json=body).status_code == 422


def test_unavailable_ontology_does_not_block_registration(client, monkeypatch):
    def offline(request):
        raise httpx.ConnectError("Offline")

    with httpx.Client(base_url="http://test/ontology/", transport=httpx.MockTransport(offline)) as stub:
        monkeypatch.setattr(app.state, "ontology", stub)
        assert client.get(f"{ROOT}/{uuid4()}/contract").status_code == 404
        assert client.post(ROOT, json=CUSTOM).is_success
        assert client.get("/registrar/contracts").status_code == 503
        assert len(client.get(ROOT).json()) == 1


def test_preview_rejects_bad_responses_and_invalid_paths(client, monkeypatch):
    resource = {"kind": "link", "name": "InspectedWith"}
    requests = []

    def respond(request):
        requests.append(request.url.path)
        if request.url.path == "/ontology/contract-resources":
            return httpx.Response(
                200,
                json=[
                    {
                        **resource,
                        "fields": [],
                        "pipeline": "pairs@1",
                        "source": "Gauge",
                        "target": "Lot",
                        "forward": "lots",
                    }
                ],
            )
        return httpx.Response(200, json={"items": [{"ref": "incomplete"}]})

    with httpx.Client(base_url="http://test/ontology/", transport=httpx.MockTransport(respond)) as stub:
        monkeypatch.setattr(app.state, "ontology", stub)
        endpoint = "/registrar/resources/preview"
        for ref in ("..", "bad/path", None):
            assert client.post(endpoint, json={**resource, "ref": ref}).status_code == 422
        assert set(requests) == {"/ontology/contract-resources"}
        assert client.post(endpoint, json={**resource, "ref": "g-42"}).status_code == 502
        assert requests[-1] == "/ontology/objects/Gauge/g-42/links/lots"


def test_adapter_and_failed_write(client, monkeypatch):
    row = client.post(ROOT, json=CUSTOM).json()
    url = f"{ROOT}/{row['id']}/contract"

    def respond(request):
        assert request.url.path == f"/ontology/contracts/{row['id']}"
        if request.method == "GET":
            return httpx.Response(200, content="null")
        return httpx.Response(409, json={"detail": "Contract changed"})

    with httpx.Client(base_url="http://test/ontology/", transport=httpx.MockTransport(respond)) as stub:
        monkeypatch.setattr(app.state, "ontology", stub)
        assert client.get(url).json() is None
        assert client.put(url, json={"revision": 1, "resources": []}).status_code == 409


def test_review_preserves_assignments_and_agrees_across_transports(client, monkeypatch):
    application_id = client.post(ROOT, json=CUSTOM).json()["id"]
    url = f"{ROOT}/{application_id}/contract"
    selection = {"kind": "object", "name": "Lot", "provided": False, "definition": None}
    binding = {"capability": "audit", "version": 1, "input": "part", "resource": "asset", "fields": {}}
    existing = {"revision": 4, "resources": [selection], "bindings": [binding], "requirements": None}

    def respond(request):
        if request.url.path == f"/ontology/contracts/{application_id}":
            assert request.method == "GET"
            return httpx.Response(200, json=dict(existing, application_id=application_id, updated_at="2026-01-01T00:00:00Z"))
        if request.url.path == "/ontology/contract-resources":
            return httpx.Response(200, json=[{"kind": "dataset", "name": "events@1", "definition": "fp",
                                              "fields": [], "pipeline": "events@1"}])
        assert request.url.path == "/ontology/contracts/evaluate"
        return httpx.Response(200, json={"requirements": None, "capabilities": []})

    def call(tool, **arguments):
        return client.post("/mcp/", headers={"accept": "application/json, text/event-stream"},
                           json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": tool, "arguments": {"application_id": application_id, **arguments}}}
                           ).json()["result"]

    with httpx.Client(base_url="http://test/ontology/", transport=httpx.MockTransport(respond)) as stub:
        monkeypatch.setattr(app.state, "ontology", stub)
        result = client.post(url + "/review-dataset", params={"pipeline": "events@1"}).json()
        assert call("review_dataset", pipeline="events@1")["structuredContent"] == result
        draft = result["draft"]
        assert draft == {**existing, "resources": [selection, {"kind": "dataset", "name": "events@1",
                                                               "provided": True, "definition": "fp"}]}
        assert "events@1" in result["diff"]
        for body in ({**draft, "revision": 3}, {"revision": 4, "resources": []}):
            response = client.post(url + "/review", json=body)
            assert response.status_code == 409
            error = call("review_contract", body=body)
            assert error["isError"]
            assert error["structuredContent"] == {"status": 409, "error": response.json()["detail"]}
