"""A worker must honor the requested replay profile without replacing the publication."""

from uuid import uuid4

from src.lib.installation import Installation
from src.worker import run_once


def test_runtime_replay_worker(client, register, submit, monkeypatch, replay_profiles):
    inventory, target = replay_profiles.inventory, replay_profiles.target
    monkeypatch.setenv("ONTOLOGY_HOME", str(replay_profiles.home))
    monkeypatch.setenv("ONTOLOGY_CATALOG", replay_profiles.catalog)
    installation = Installation()
    installation.runtimes = inventory
    monkeypatch.setattr(client.app.state, "installation", installation)
    original = submit(register())
    assert original["runtime"] == inventory.selection()
    assert run_once(installation)
    runs = "/ontology/runs"
    request = {"request_id": str(uuid4()), "runtime": target}
    response = client.post(f"{runs}/{original['id']}/replay", json=request)
    assert response.status_code == 202, response.text
    replay = response.json()
    assert replay["runtime"] == target
    assert replay["engine"] == inventory.installed[target].engine and replay["inputs"] == original["inputs"]
    assert run_once(installation)
    result = client.get(f"{runs}/{replay['id']}").json()
    assert result["status"] == "succeeded", result["error"]

    def rows(run_id):
        return sorted(client.get(f"{runs}/{run_id}/rows").json()["rows"], key=lambda row: row["site"])

    assert rows(replay["id"]) == rows(original["id"])
    current = client.get("/ontology/publications/failures_by_site@1").json()
    assert current["id"] == original["id"]
