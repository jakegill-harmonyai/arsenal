"""Row counts and step previews describe one published run and stay out of application routes."""

from pathlib import Path

import pyarrow as pa
import pytest
import yaml
from sqlalchemy import delete, text
from sqlalchemy.orm import Session

from ontology.model import PipelineDefinition
from src.lib.db.installation import check_worker_schema
from src.lib.db.session import get_engine
from src.models.ontology.batches import RunStep
from src.services.ontology.run import preview
from src.worker import run_once

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
REPORT = "failures_by_site@2"
SQL_REPORT = "failures_by_site@1"
DETAIL = "/ontology/management/pipelines/"
COUNTS = {
    "inspections": 480,
    "checks": 1440,
    "failed_checks": 121,
    "flag_open_work": 121,
    "failures_per_inspection": 112,
    "add_failures": 480,
    "total_by_site": 3,
}
pytestmark = pytest.mark.parametrize("client", ["erp"], indirect=True)


@pytest.fixture
def publish(client, installation, submit):
    installation.pipeline_definitions[REPORT] = PipelineDefinition.load(EXAMPLES / "typed/failures_by_site.yaml")

    def run(pipeline=REPORT):
        body = yaml.safe_load((EXAMPLES / "erp/quality.yaml").read_text()) | {"pipeline": pipeline}
        binding = client.post("/ontology/bindings", json=body)
        assert binding.status_code == 201, binding.text
        queued = submit(binding.json()["id"])
        assert "rows" not in queued
        assert run_once(installation)
        result = client.get(f"/ontology/runs/{queued['id']}").json()
        assert result["status"] == "succeeded", result
        return result

    return run


def test_counts_and_rows_explain_a_run(client, publish):
    run = publish()
    assert run["rows"].items() >= COUNTS.items()
    url = f"/ontology/runs/{run['id']}/steps"
    sample = client.get(f"{url}/failed_checks/rows").json()
    assert (sample["run_id"], len(sample["rows"]), sample["truncated"]) == (run["id"], 25, True)
    assert set(sample["rows"][0]) == {"result_id", "inspection_id", "passed"}
    assert not any(row["passed"] for row in sample["rows"])
    joined = client.get(f"{url}/add_failures/rows", params={"limit": 3}).json()
    assert len(joined["rows"]) == 3 and set(joined["rows"][0]) == {"inspection_id", "completed_at", "site", "failed", "with_work"}
    final = client.get(f"{url}/total_by_site/rows").json()
    output = client.get(f"/ontology/runs/{run['id']}/rows").json()
    assert not final["truncated"] and final["rows"] == sorted(output["rows"], key=lambda row: row["site"])
    assert client.get(f"{url}/checks/rows").status_code == 404
    assert client.get(f"{url}/failed_checks/rows", params={"limit": 26}).status_code == 422


def test_preview_keeps_the_snapshots_of_its_run(client, installation, publish):
    run = publish()
    url = f"/ontology/runs/{run['id']}/steps/total_by_site/rows"
    before = client.get(url).json()
    results = installation.catalog.load_table("raw.erp_results")
    pinned = results.current_snapshot().snapshot_id
    rows = results.scan().to_arrow()
    results.overwrite(rows.set_column(rows.column_names.index("in_spec"), "in_spec", pa.array([True] * rows.num_rows)))
    assert client.get(url).json() == before
    installation.catalog.load_table("raw.erp_results").maintenance.expire_snapshots().by_id(pinned).commit()
    assert client.get(url).status_code == 409


def test_preview_limits(client, publish, monkeypatch):
    run = publish()
    url = f"/ontology/runs/{run['id']}/steps/failed_checks/rows"
    monkeypatch.setattr(preview, "MAX_INPUT_ROWS", 100)
    assert client.get(url).status_code == 413
    monkeypatch.setattr(preview, "MAX_INPUT_ROWS", 1_000_000)
    monkeypatch.setitem(preview.CONFIG, "memory_limit", "1MB")
    assert client.get(url).status_code == 413
    monkeypatch.setitem(preview.CONFIG, "memory_limit", "256MB")
    monkeypatch.setattr(preview, "TIMEOUT_SECONDS", 0.01)
    with preview.slots, preview.slots:
        assert client.get(url).status_code == 503
    monkeypatch.setattr(preview, "TIMEOUT_SECONDS", 15)
    # Every failure above must return its slot.
    assert client.get(url).status_code == 200


def test_installed_sql_reports_inputs_without_steps(client, publish):
    run = publish(SQL_REPORT)
    assert run["rows"] == {"inspections": 480, "checks": 1440, "orders": 175}
    assert client.get(f"/ontology/runs/{run['id']}/steps/failed_checks/rows").status_code == 404
    detail = client.get(DETAIL + SQL_REPORT)
    assert (detail.json()["spec"], detail.json()["lineage"], detail.json()["steps"]) == (None, None, {})
    assert "SELECT" not in detail.text


def test_definition_describes_every_step(client, publish):
    publish()
    detail = client.get(DETAIL + REPORT).json()
    assert [step["id"] for step in detail["spec"]["steps"]] == list(detail["steps"])
    assert detail["compiler"] is None and detail["lineage"]["checks_with_open_work"] == ["orders.result_id"]
    step = detail["steps"]["add_failures"]
    assert step["key"] == ["inspection_id"] and step["nullable"] == ["failed", "with_work"]
    assert step["fields"]["failed"] == "int"


def test_counts_never_decide_a_run(client, publish, monkeypatch):
    def fail(*_):
        raise RuntimeError("No capacity left")

    monkeypatch.setattr("ontology.mapping.Mapping.count", fail)
    run = publish()
    assert "rows" not in run and run["output"]


def test_runs_before_the_upgrade_have_no_counts(client, publish):
    run = publish()
    with Session(get_engine()) as session:
        session.execute(delete(RunStep))
        session.commit()
    assert "rows" not in client.get(f"/ontology/runs/{run['id']}").json()
    with get_engine().begin() as connection:
        connection.execute(text("DROP TABLE ontology_run_steps"))
    with pytest.raises(RuntimeError, match="upgraded API"):
        check_worker_schema(get_engine())


def test_steps_stay_out_of_application_routes(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert "/ontology/runs/{run_id}/steps/{step}/rows" in paths
    assert not any("steps" in path or "/runs" in path for path in paths if path.startswith("/applications/"))
