"""Manage the spoke through HTTP, with real PostgreSQL transactions and Iceberg publications."""

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.lib.db.session import get_engine
from src.main import app
from src.models.ontology.management import Endpoint, Revision
from src.worker import run_once

API = "/ontology/management"
CHANGES = f"{API}/changes"
HISTORY = f"{API}/revisions"
MODEL = f"{API}/model"
OBJECTS = "/ontology/object-types"
STRING = {"type": "string"}
SUBJECT = {"implements": "Inspectable@1", "properties": {"ref": STRING, "label": STRING}}


def propose(client, edits=None, *, restore=None, base=None):
    body = {"author": "Engineer", "summary": "Adjust subject", "base_revision": base or client.get(MODEL).json()["revision"]["id"]}
    body.update({"edits": edits} if restore is None else {"restore_revision": restore})
    response = client.post(CHANGES, json=body)
    assert response.status_code == 201, response.text
    return f"{CHANGES}/{response.json()['id']}"


def review(client, path):
    response = client.post(path + "/validate")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["issues"] == [] and result["review_token"], result
    return {key: result[key] for key in ("review_token", "version")}


def activate(client, path):
    body = review(client, path)
    result = client.post(path + "/activate", json=body)
    assert result.status_code == 200, result.text
    assert client.post(path + "/activate", json=body).json() == result.json()
    return result.json()["id"]


@pytest.mark.parametrize("client,target", [("erp", "ProductionLot"), ("fleet", "Vehicle"), ("manufacturer", "ProductionBatch")], indirect=["client"])
def test_bootstrap_restart_and_resume(client, target, tmp_path, monkeypatch):
    before = client.get(MODEL).json()
    model = before["definition"]
    assert model["links"]["Inspection.subject"]["target"] == target
    assert "subject_ref" not in model["objects"]["Inspection"]["properties"]
    assert model["link_mappings"]["Inspection.subject"]["target_field"] == "subject_ref"
    assert "failures_by_site" not in str(model)
    assert set(model["objects"]) == set(client.get(OBJECTS).json())
    assert "query" not in str(before)
    assert "InspectedWith" not in model["links"] or model["link_mappings"]["InspectedWith"]["backing"] == "join_table"
    path = propose(client, {"objects": {"Part": SUBJECT}})
    source = Path(os.environ["ONTOLOGY_REGISTRY"])
    inventory = yaml.safe_load(source.read_text())
    inventory.pop("types")
    inventory.pop("links", None)
    inventory["pipeline_definitions"] = [str(source.parent / p) for p in inventory["pipeline_definitions"]]
    inventory["runtimes"] = str(source.parent / inventory["runtimes"])
    file = tmp_path / "inventory.yaml"
    file.write_text(yaml.safe_dump(inventory))
    monkeypatch.setenv("ONTOLOGY_REGISTRY", str(file))
    with TestClient(app) as restarted:
        assert restarted.get(MODEL).json() == before
        assert restarted.get(CHANGES, params={"state": "draft"}).json()["items"] == [restarted.get(path).json()]
        activate(restarted, path)
    file.write_text(yaml.safe_dump(inventory | {"types": {"BrokenSeed": {"pipeline": "absent@1"}}}))
    with TestClient(app) as restarted:
        assert "Part" in restarted.get(MODEL).json()["definition"]["objects"]
        assert len(restarted.get(HISTORY).json()["items"]) == 2
        assert restarted.get(OBJECTS).json()[target]["pipeline"] == "subjects@1"


def test_define_then_bind_read_replay_and_restore(client, installation, register, submit):
    initial = client.get(MODEL).json()
    rev = initial["revision"]["id"]
    first = submit(register("vehicles"))
    assert first["ontology_revision"] == rev
    defined = activate(client, propose(client, {"objects": {"Part": SUBJECT}}))
    assert "Part" not in client.get(OBJECTS).json()
    assert run_once(installation)
    bound = activate(client, propose(client, {"object_mappings": {"Part": "subjects@1"}}))
    assert client.get("/ontology/objects/Part/42").json()["object_type"] == "Part"
    assert client.get(f"{HISTORY}/{rev}").json() == initial
    assert client.get(f"{HISTORY}/{defined}").json()["definition"]["object_mappings"].get("Part") is None
    result = client.post(f"/ontology/runs/{first['id']}/replay", json={"request_id": str(uuid4())}).json()
    assert result["ontology_revision"] == rev and run_once(installation)
    assert client.get("/ontology/runs/" + str(result["id"])).json()["status"] == "succeeded"
    assert activate(client, propose(client, {})) == bound
    restored = activate(client, propose(client, restore=rev))
    assert restored > bound and client.get(MODEL).json()["definition"] == initial["definition"]
    assert client.get("/ontology/objects/Part/42").status_code == 404
    page = client.get(HISTORY, params={"limit": 1}).json()
    assert page["items"][0]["parent_id"] == bound
    assert client.get(HISTORY, params={"cursor": page["next_cursor"]}).json()["items"][0]["id"] == bound
    retired = propose(client, {"objects": {"Part": SUBJECT}})
    assert "Retired" in client.post(retired + "/validate").text
    assert activate(client, propose(client, restore=bound)) > restored


def test_draft_version_review_and_close(client):
    path = propose(client, {"objects": {"Part": SUBJECT}})
    reviewed = review(client, path)
    proposal = client.get(path).json()["proposal"]
    update = proposal | {"version": 1, "summary": "Revised"}
    assert client.put(path, json=update).json()["version"] == 2
    assert client.put(path, json=update).status_code == 409
    assert client.post(path + "/activate", json=reviewed | {"version": 2}).status_code == 409
    assert client.post(path + "/discard", json={"version": 1}).status_code == 409
    assert client.post(path + "/discard", json={"version": 2}).json()["state"] == "discarded"
    assert client.post(path + "/validate").status_code == 409
    assert not client.get(CHANGES + "?state=draft").json()["items"]
    assert client.get(MODEL + "?customer=fleet").status_code == 422
    assert client.get(HISTORY + "/999999").status_code == 404
    assert client.post(CHANGES, json=proposal | {"sql": "SELECT 1"}).status_code == 422
    assert client.post(CHANGES, json=proposal | {"restore_revision": proposal["base_revision"]}).status_code == 422


@pytest.mark.parametrize(
    "edits,issue",
    [
        ({"objects": {"Part": SUBJECT | {"key": "bad"}}}, "required string"),
        ({"objects": {"Vehicle": None}}, "unknown endpoint"),
        ({"objects": {"Part": SUBJECT | {"implements": "Unknown@1"}}}, "unknown interface"),
        ({"interfaces": {"Inspectable@1": {"properties": {"other": STRING}}}}, "immutable"),
        ({"object_mappings": {"Vehicle": "observations@1"}}, "Incompatible"),
        ({"link_mappings": {"Inspection.subject": None}}, "Bind every relationship"),
        (
            {
                "links": {
                    "Other": {"source": "Inspection", "forward": "subject", "reverse": "related", "target": "Vehicle", "cardinality": "many_to_one"}
                }
            },
            "Duplicate role",
        ),
    ],
)
def test_reject_invalid_candidates(client, edits, issue):
    original = client.get(MODEL).json()
    path = propose(client, edits)
    result = client.post(path + "/validate").json()
    assert issue in str(result["issues"]), result
    assert result["review_token"] is None
    assert client.post(path + "/activate", json={"version": 1, "review_token": "a" * 64}).status_code == 409
    assert client.get(MODEL).json() == original


def test_one_activation_wins_and_failure_leaves_no_partial_revision(client, monkeypatch):
    from src.services.ontology.management import service

    initial = client.get(MODEL).json()
    paths = [propose(client, {"objects": {name: SUBJECT}}) for name in ("Part", "Asset")]
    calls = [(path + "/activate", review(client, path)) for path in paths]
    original = service.write_revision

    def fail(*args):
        original(*args)
        raise RuntimeError("interrupted after writing members")

    with monkeypatch.context() as patch:
        patch.setattr(service, "write_revision", fail)
        with pytest.raises(RuntimeError, match="interrupted"):
            client.post(calls[0][0], json=calls[0][1])
    assert client.get(MODEL).json() == initial
    assert len(client.get(HISTORY).json()["items"]) == 1
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda job: client.post(job[0], json=job[1]), calls))
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert len(client.get(HISTORY).json()["items"]) == 2
    with get_engine().begin() as db:
        assert len(db.execute(select(Revision)).all()) == 2
    with pytest.raises(IntegrityError), get_engine().begin() as db:
        db.execute(Endpoint.__table__.update().values(object_type="Missing"))


def test_contract_saved_after_review_blocks_activation(client, register, installation, submit):
    submit(register("vehicles"))
    assert run_once(installation)
    path = propose(client, {"object_mappings": {"Vehicle": None, "Inspection": None}, "link_mappings": {"Inspection.subject": None}})
    token = review(client, path)
    app_id = str(uuid4())
    url = f"/ontology/contracts/{app_id}"
    choice = {"kind": "object", "name": "Vehicle", "provided": True}
    contract = client.put(url, json={"revision": 0, "resources": [choice]}).json()
    assert client.post(path + "/activate", json=token).status_code == 409
    assert client.post(path + "/validate").json()["affected_applications"] == [app_id]
    activate(client, propose(client, {"objects": {"Vehicle": SUBJECT | {"display_name": "Fleet asset"}}}))
    assert client.get(url).json() == contract
    assert client.get("/ontology/objects/Vehicle/42").is_success


def test_upgrade_populated_ledger_and_preserve_unknown_history(client, installation, register, submit):
    from src.lib.db.installation import check_worker_schema, prepare_ledger

    old = submit(register("vehicles"))
    assert run_once(installation)
    with get_engine().begin() as db:
        db.exec_driver_sql("ALTER TABLE ontology_runs DROP COLUMN ontology_revision")
        db.exec_driver_sql("DELETE FROM ontology_active_revisions")
    with pytest.raises(RuntimeError, match="upgraded API"):
        check_worker_schema(get_engine())
    prepare_ledger(get_engine(), installation)
    check_worker_schema(get_engine())
    assert client.get(f"/ontology/runs/{old['id']}").json()["ontology_revision"] is None
    assert client.get("/ontology/objects/Vehicle/42").json()["run_id"] == old["id"]
    assert submit(old["binding_id"])["ontology_revision"] == client.get(MODEL).json()["revision"]["id"]


def test_retarget_link_in_place_and_inspect_historical_roles(client, register, installation, submit):
    for binding in ["vehicles", "fleet_observations"]:
        submit(register(binding))
        assert run_once(installation)
    original = client.get(MODEL).json()
    role = original["definition"]["links"]["Inspection.subject"]
    edit = {
        "objects": {"Asset": SUBJECT},
        "object_mappings": {"Asset": "subjects@1"},
        "links": {"Inspection.subject": role | {"target": "Asset", "reverse": "checks"}},
    }
    path = propose(client, edit)
    diff = client.post(path + "/validate").json()
    link = next(change for change in diff["changes"] if change["section"] == "links")
    assert link["before"]["target"] == "Vehicle" and link["after"]["target"] == "Asset"
    assert diff["affected_pipelines"] == ["observations@1", "subjects@1"]
    activate(client, path)
    assert client.get("/ontology/objects/Inspection/a/relationships/subject").json()["object_type"] == "Asset"
    assert client.get("/ontology/objects/Asset/42/links/checks").json()["items"][0]["object_type"] == "Inspection"
    assert client.get("/ontology/objects/Vehicle/42/links/inspections").status_code == 404
    assert client.get(f"{HISTORY}/{original['revision']['id']}").json() == original


def test_new_interface_members_and_property_identity(client):
    fields = {"number": STRING, "description": STRING, "quantity": {"type": "int", "nullable": True}}
    part = {"implements": "Item@1", "properties": fields, "key": "number", "title": "description"}
    edits = {"interfaces": {"Item@1": {"properties": {"number": STRING}}}, "objects": {"Part": part}}
    activate(client, propose(client, edits))
    original = client.get(MODEL).json()
    assert original["definition"]["objects"]["Part"]["properties"]["quantity"]["nullable"]
    fewer = part | {"properties": {"number": STRING, "description": STRING}}
    activate(client, propose(client, {"objects": {"Part": fewer}}))
    path = propose(client, {"objects": {"Part": part}})
    assert "Retired property" in client.post(path + "/validate").text
    activate(client, propose(client, restore=original["revision"]["id"]))


@pytest.mark.parametrize("client", ["erp"], indirect=True)
def test_worker_keeps_original_pair_inputs_across_unmapping(client, installation, register, submit):
    for name in ["erp/lots", "erp/gauges"]:
        submit(register(name))
        assert run_once(installation)
    run = submit(register("erp/lot_gauges"))
    original = client.get(MODEL).json()
    assert run["ontology_revision"] == original["revision"]["id"]
    activate(client, propose(client, {"link_mappings": {"InspectedWith": None}}))
    assert run_once(installation)
    assert client.get(f"/ontology/runs/{run['id']}").json()["status"] == "succeeded"
    assert "InspectedWith" not in client.get("/ontology/link-types").text
    activate(client, propose(client, restore=run["ontology_revision"]))
    assert client.get("/ontology/objects/ProductionLot/LOT-8000/links/inspected_with").is_success
