'''Isolated PostgreSQL and Iceberg fixtures for API and worker tests.'''

import os
from pathlib import Path
from uuid import uuid4

import pytest
import yaml
from fastapi.testclient import TestClient
from refresh_factory import create_factory
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from examples.seed import seed
from ontology.runner import Runner
from src.lib.db.session import get_engine
from src.main import app

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


@pytest.fixture
def client(tmp_path, monkeypatch, request, runtime_inventory):
    '''Each test owns a temporary database schema and a separate Iceberg catalog.'''
    if not os.getenv("TEST_DATABASE_URL"):
        pytest.skip("An isolated PostgreSQL schema requires TEST_DATABASE_URL")
    url = make_url(os.environ["TEST_DATABASE_URL"]).set(drivername="postgresql+psycopg")
    schema = f"ontology_test_{uuid4().hex}"
    admin = create_engine(url)
    with admin.begin() as connection:
        connection.execute(CreateSchema(schema))
    try:
        get_engine.cache_clear()
        scoped = url.update_query_dict({"options": f"-csearch_path={schema}"})
        monkeypatch.setenv("DATABASE_URL", scoped.render_as_string(hide_password=False))
        monkeypatch.setenv("ONTOLOGY_HOME", str(tmp_path))
        monkeypatch.setenv("ONTOLOGY_CATALOG", "local")
        registry = getattr(request, "param", "fleet")
        source = "registry.yaml" if registry in ("erp", "empty") else f"registry.{registry}.yaml"
        config = yaml.safe_load((EXAMPLES / source).read_text())
        if registry == "empty":
            config = {"tables": config["tables"], "pipeline_definitions": []}
        config["pipeline_definitions"] = [str(EXAMPLES / file) for file in config["pipeline_definitions"]]
        config["runtimes"] = "compute.yaml"
        (tmp_path / config["runtimes"]).write_text(yaml.safe_dump(runtime_inventory.model_dump()))
        path = tmp_path / "inventory.yaml"
        path.write_text(yaml.safe_dump(config))
        monkeypatch.setenv("ONTOLOGY_REGISTRY", str(path))
        monkeypatch.delenv("ONTOLOGY_REFRESH_ON_CHANGE", raising=False)
        monkeypatch.delenv("ONTOLOGY_REFRESH_INTERVAL", raising=False)
        if registry in ("erp", "empty"):
            from examples.erp.seed import seed as seed_erp

            seed_erp(Runner(tmp_path))
        else:
            seed(Runner(tmp_path), registry)
        with TestClient(app) as client:
            yield client
    finally:
        get_engine.cache_clear()
        with admin.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        admin.dispose()


@pytest.fixture
def installation(client):
    return client.app.state.installation


@pytest.fixture
def binding():
    return yaml.safe_load((EXAMPLES / "fleet.yaml").read_text())


@pytest.fixture
def register(client):
    '''Register examples through the same validation path as installed mappings.'''
    def append_binding(filename="fleet"):
        data = yaml.safe_load((EXAMPLES / f"{filename}.yaml").read_text())
        result = client.post("/ontology/bindings", json=data)
        assert result.status_code == 201, result.text
        return result.json()["id"]

    return append_binding


@pytest.fixture
def submit(client):
    '''Each intended refresh receives a fresh request ID.'''
    def append_run(binding_id):
        result = client.post("/ontology/runs", json={"binding_id": binding_id, "request_id": str(uuid4())})
        assert result.status_code == 202, result.text
        return result.json()

    return append_run


@pytest.fixture
def factory(client, installation, submit):
    return create_factory(client, installation, submit)
