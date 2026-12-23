'''Mapping review must leave the last published result intact.'''

from uuid import uuid4

from src.worker import run_once

BINDINGS = "/ontology/bindings"
RUNS = "/ontology/runs"
PUBLICATION = "/ontology/publications/failures_by_site@1"


def test_drafts_reject_stale_edits_and_never_become_executable(client, register):
    '''Two editors cannot save over the same revision.'''
    binding_id = register()
    url = "/ontology/drafts/failures_by_site@1"
    draft = {"revision": 0, "base_binding_id": binding_id, "sources": {"inspections": {"table": "raw.inspections"}}}
    assert client.get(url).status_code == 404
    first = client.put(url, json=draft)
    assert first.status_code == 200, first.text
    assert client.put(url, json=draft).status_code == 409
    draft["revision"] = first.json()["revision"]
    draft["sources"]["inspections"]["columns"] = {"inspection_id": "id"}
    assert client.put(url, json=draft).json()["revision"] == 2
    assert client.put(url, json=draft).status_code == 409
    saved = client.get(url).json()
    assert saved["sources"]["inspections"]["columns"] == {"inspection_id": "id"}
    assert client.post(BINDINGS, json=saved).status_code == 422
    assert len(client.get(BINDINGS).json()["items"]) == 1
    assert client.get(PUBLICATION).status_code == 404


def test_preview_match_counts_and_intervals(client, binding, installation):
    '''A preview distinguishes missing assignments from ambiguous ones.'''
    url = f"{BINDINGS}/preview"
    request = {**binding, "input": "inspections"}
    response = client.post(url, json=request)
    assert response.status_code == 200, response.text
    rows = response.json()["rows"]
    assert {row["mapped"]["inspection_id"]: row["mapped"]["site"] for row in rows} == {"a": "North", "b": "South"}
    assert client.post(url, json={**request, "limit": 1}).json()["truncated"]
    lookup = request["sources"]["inspections"]["lookups"][0]
    lookup["match"].pop("fleet_id")
    rows = client.post(url, json=request).json()["rows"]
    assert all(row["lookups"][0]["match_count"] == 2 and "site" not in row["mapped"] for row in rows)
    lookup["match"]["fleet_id"] = "fleet_id"
    depots = installation.catalog.load_table("raw.depots")
    depots.overwrite(depots.scan().to_arrow().slice(1))
    rows = client.post(url, json=request).json()["rows"]
    gap = next(row for row in rows if row["mapped"]["inspection_id"] == "a")["lookups"][0]
    assert gap["match_count"] == 0 and gap["candidates"][0]["depot"] == "South"
    assert gap["path"] == ["sources", "inspections", "lookups", 0]
    assert client.get(BINDINGS).json()["items"] == []
    assert client.get(RUNS).json()["items"] == []


def test_validation_executes_all_rows_without_publishing(client, installation, register, submit):
    '''Validation results are readable by run ID but never become current.'''
    revision = register()
    body = {"binding_id": revision, "kind": "validation", "request_id": str(uuid4())}
    original = client.post(RUNS, json=body)
    assert original.status_code == 202
    assert client.post(RUNS, json={**body, "kind": "refresh"}).status_code == 409
    assert run_once(installation)
    run = client.get(f"{RUNS}/{original.json()['id']}").json()
    assert run["kind"] == "validation" and run["status"] == "succeeded"
    assert len(client.get(f"{RUNS}/{run['id']}/rows").json()["rows"]) == 2
    assert client.get(PUBLICATION).status_code == 404
    refresh = submit(revision)
    assert run_once(installation)
    assert client.post(RUNS, json={**body, "request_id": str(uuid4())}).status_code == 202
    assert run_once(installation)
    assert client.get(PUBLICATION).json()["id"] == refresh["id"]


def test_worker_rejects_changed_runtime(client, register, submit, installation):
    '''A queued run cannot silently inherit a different runtime configuration.'''
    run = submit(register())
    profiles = installation.runtimes.installed
    profiles[run["runtime"]] = next(config for config in profiles.values() if config != profiles[run["runtime"]])
    assert run_once(installation)
    failure = client.get(f"{RUNS}/{run['id']}").json()
    assert failure["status"] == "failed" and "runtime" in failure["error"]
    assert client.get(PUBLICATION).status_code == 404


def test_removed_snapshot_is_never_substituted(client, register, submit, installation):
    '''Lost outputs prevent reads and lost inputs prevent replay.'''
    original = submit(register())
    assert run_once(installation)
    current = client.get(PUBLICATION).json()
    installation.catalog.drop_table(current["output"]["table"])
    assert client.get(f"{RUNS}/{original['id']}/rows").status_code == 409
    installation.catalog.drop_table("raw.checks")
    replay = client.post(f"{RUNS}/{original['id']}/replay", json={"request_id": str(uuid4())}).json()
    assert run_once(installation)
    assert client.get(f"{RUNS}/{replay['id']}").json()["status"] == "failed"


def test_preview_cannot_claim_uniqueness_for_truncated_lookups(client, binding, monkeypatch):
    '''A truncated lookup leaves both the match count and mapped value unknown.'''
    monkeypatch.setattr("src.services.ontology.binding.preview.MAX_LOOKUP_ROWS", 1)
    result = client.post(f"{BINDINGS}/preview", json={**binding, "input": "inspections"})
    assert result.status_code == 200
    for row in result.json()["rows"]:
        assert row["lookups"][0]["match_count"] is None
        assert row["lookups"][0]["truncated"]
        assert "site" not in row["mapped"]
