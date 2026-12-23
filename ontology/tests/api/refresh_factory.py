"""Connected factory seed and public API helpers for refresh tests."""

from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from examples.erp.connected import export_csv
from examples.erp.seed import datasets
from ontology.connectors import FileConnection
from src.worker import run_once

POLICIES = "/ontology/refresh-policies"
DECISIONS = "/ontology/refresh-decisions"
PREVIEW = f"{POLICIES}/preview"
SYNCS = "/ontology/syncs"
BINDINGS = "/ontology/bindings"
RUNS = "/ontology/runs"
PUBLISHED = "/ontology/publications"
ERP = Path(__file__).resolve().parents[2] / "examples/erp"
REPORT = "failures_by_site@1"
GAUGE = "gauges@1"
LINK = "lot_gauges@1"
LOT = "subjects@1"
INSPECTION = "observations@1"
PLAN = "production_plan@1"
RESULTS = "raw.factory_results"


def upload(client, name, data):
    response = client.post(
        f"{SYNCS}/{name}/uploads",
        params={"request_id": str(uuid4())},
        content=data,
        headers={"content-type": "application/octet-stream"},
    )
    assert response.status_code == 202, response.text


def finish(installation, client, run):
    assert run_once(installation)
    result = client.get(f"{RUNS}/{run['id']}").json()
    assert result["status"] == "succeeded", result
    return result


def create_factory(client, installation, submit):
    """Give every factory input a managed checkpoint without using an external SQL account."""
    data = {key.removeprefix("erp_"): rows for key, rows in datasets().items()}
    resources = {name: {"format": "csv" if name == "results" else "parquet"} for name in data}
    resources["shifts"] = {"format": "xlsx"}
    installation.connections["factory"] = FileConnection(connector="files", resources=resources)
    for name in resources:
        body = {"name": name, "connection": "factory", "resource": name, "destination": f"raw.factory_{name}"}
        assert client.post(SYNCS, json=body).status_code == 201
        if name == "shifts":
            continue
        if name == "results":
            content = export_csv(data[name])
        else:
            stream = BytesIO()
            pq.write_table(pa.Table.from_pylist(data[name]), stream)
            content = stream.getvalue()
        upload(client, name, content)
        assert run_once(installation)
    assert all(row["checkpoint"] for row in client.get(SYNCS).json() if row["name"] != "shifts")

    ids = {}
    for mapping in ["lots", "observations", "quality", "production", "gauges", "lot_gauges"]:
        body = yaml.safe_load((ERP / f"{mapping}.yaml").read_text().replace("raw.erp_", "raw.factory_"))
        response = client.post(BINDINGS, json=body)
        assert response.status_code == 201, response.text
        ids[body["pipeline"]] = response.json()["id"]
        finish(installation, client, submit(ids[body["pipeline"]]))
    return ids


def selection(binding_id, revision=0, **settings):
    return {"binding_id": binding_id, "expected_revision": revision, "mode": "on_change", "enabled": True} | settings


def select_policy(client, pipeline, body):
    response = client.put(f"{POLICIES}/{pipeline}", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def policies(client):
    response = client.get(POLICIES)
    assert response.status_code == 200, response.text
    return {row["pipeline"]: row for row in response.json()}
