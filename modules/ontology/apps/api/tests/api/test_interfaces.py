"""An object type can satisfy several interfaces. Gaining one must not disturb the applications that use it."""

from uuid import uuid4

import pytest
from test_management import API, CHANGES, HISTORY, MODEL, OBJECTS, STRING, SUBJECT, activate, propose

from src.lib.db.installation import check_worker_schema, prepare_ledger
from src.lib.db.session import get_engine
from src.lib.installation import Installation
from src.worker import run_once

RESOURCES = "/ontology/contract-resources"
TRACKABLE = {"Trackable@1": {"properties": {"label": STRING}}}
BOTH = SUBJECT | {"implements": ["Inspectable@1", "Trackable@1"]}


def objects(client):
    return client.get(MODEL).json()["definition"]["objects"]


def issues(client, edits):
    result = client.post(propose(client, edits) + "/validate").json()
    assert (result["review_token"] is None) == bool(result["issues"])
    return " ".join(result["issues"])


def contract(client, interface, resource="Vehicle"):
    """One application that needs a single interface of its bound object."""
    app = uuid4()
    fields = {"ref": STRING, "label": STRING}
    item = {"kind": "object", "name": "asset", "interface": interface, "fields": fields}
    body = {
        "revision": 0,
        "resources": [{"kind": "object", "name": resource, "provided": True}],
        "requirements": {"capabilities": [{"name": "use", "version": 1, "title": "Use", "inputs": [item]}]},
        "bindings": [{"capability": "use", "version": 1, "input": "asset", "resource": resource, "fields": {k: k for k in fields}}],
    }
    return f"/ontology/contracts/{app}", f"/applications/{app}/ontology/inputs/use.asset@1/objects/42", body


def publish(client, installation, register, submit, *bindings):
    for binding in bindings:
        submit(register(binding))
        assert run_once(installation)


def test_one_interface_reads_as_a_string_and_several_as_a_list(client):
    activate(client, propose(client, {"interfaces": TRACKABLE, "objects": {"Part": SUBJECT | {"implements": ["Inspectable@1"]}}}))
    single = client.get(MODEL).json()
    assert single["definition"]["objects"]["Part"]["implements"] == "Inspectable@1"
    several = activate(client, propose(client, {"objects": {"Part": BOTH}}))
    assert objects(client)["Part"]["implements"] == ["Inspectable@1", "Trackable@1"]
    reordered = SUBJECT | {"implements": ["Trackable@1", "Inspectable@1"]}
    assert activate(client, propose(client, {"objects": {"Part": reordered}})) == several
    assert client.get(f"{HISTORY}/{single['revision']['id']}").json() == single
    activate(client, propose(client, restore=single["revision"]["id"]))
    assert client.get(MODEL).json()["definition"] == single["definition"]
    activate(client, propose(client, restore=several))
    assert objects(client)["Part"]["implements"] == ["Inspectable@1", "Trackable@1"]
    activate(client, propose(client, {"objects": {"Part": SUBJECT | {"implements": []}}}))
    assert objects(client)["Part"]["implements"] is None


def test_every_interface_is_checked(client):
    base = client.get(MODEL).json()["revision"]["id"]
    duplicate = {"objects": {"Part": SUBJECT | {"implements": ["Inspectable@1", "Inspectable@1"]}}}
    body = {"base_revision": base, "author": "Engineer", "summary": "Repeat", "edits": duplicate}
    response = client.post(CHANGES, json=body)
    assert response.status_code == 422 and "once" in response.text

    def second(properties, name="Other@1"):
        part = SUBJECT | {"implements": ["Inspectable@1", name]}
        return issues(client, {"interfaces": {"Other@1": {"properties": properties}}, "objects": {"Part": part}})

    assert "unknown interface Absent@1" in second({}, "Absent@1")
    assert "Part.weight does not satisfy Other@1" in second({"weight": {"type": "int"}})
    # Properties match by name, so one type cannot satisfy two meanings of the same name.
    assert "Part.label does not satisfy Other@1" in second({"label": {"type": "int"}})
    assert second({"label": STRING}) == ""
    # An installed output fixes the interface its own definition guarantees.
    part = {"objects": {"Part": SUBJECT | {"implements": "Trackable@1"}}, "object_mappings": {"Part": "vehicles@1"}}
    assert "Incompatible object mapping Part" in issues(client, {"interfaces": TRACKABLE} | part)


def test_link_accepts_a_target_through_its_second_interface(client, installation, register, submit):
    publish(client, installation, register, submit, "vehicles", "fleet_observations")
    link = client.get(MODEL).json()["definition"]["links"]["Inspection.subject"]
    asset = SUBJECT | {"implements": ["Trackable@1", "Inspectable@1"]}
    edits = {
        "interfaces": TRACKABLE,
        "objects": {"Asset": asset},
        "object_mappings": {"Asset": "subjects@1"},
        "links": {"Inspection.subject": link | {"target": "Asset", "reverse": "checks"}},
    }
    bare = edits | {"objects": {"Asset": SUBJECT | {"implements": "Trackable@1"}}, "object_mappings": {}}
    assert "Inspection.subject must target an implementation of Inspectable@1" in issues(client, bare)
    activate(client, propose(client, edits))
    subject = client.get("/ontology/objects/Inspection/a/relationships/subject").json()
    assert subject["object_type"] == "Asset" and subject["interfaces"] == ["Trackable@1", "Inspectable@1"]
    assert client.get("/ontology/objects/Asset/42/links/checks").json()["items"][0]["interfaces"] == ["Inspection@1"]
    # A separate process compiles the stored revision and still accepts the link.
    submit(register("fleet_observations"))
    assert run_once(Installation(seed=False))


def test_gaining_an_interface_leaves_live_contracts_alone(client, installation, register, submit):
    publish(client, installation, register, submit, "vehicles")
    endpoint, inspected, body = contract(client, "Inspectable@1")
    saved = client.put(endpoint, json=body)
    assert saved.is_success, saved.text
    before = client.get(RESOURCES).json()
    other, tracked, wanted = contract(client, "Trackable@1")
    rejected = client.put(other, json=wanted)
    assert rejected.status_code == 422 and "Expected Trackable@1, found Inspectable@1" in rejected.text

    path = propose(client, {"interfaces": TRACKABLE, "objects": {"Vehicle": BOTH}})
    review = client.post(path + "/validate").json()
    assert review["issues"] == [] and review["contract_migrations"] == [] and review["run_ids"] == {}
    assert review["affected_applications"] == [endpoint.rsplit("/", 1)[-1]]
    activate(client, path)
    assert client.get(endpoint).json() == saved.json()
    after = client.get(RESOURCES).json()
    assert [r["definition"] for r in after] == [r["definition"] for r in before]
    vehicle = next(r for r in after if r["name"] == "Vehicle")
    assert vehicle["interface"] == "Inspectable@1" and vehicle["interfaces"] == ["Inspectable@1", "Trackable@1"]
    assert client.get(OBJECTS).json()["Vehicle"]["interfaces"] == ["Inspectable@1", "Trackable@1"]

    # Two applications now depend on the same objects through different interfaces.
    assert client.put(other, json=wanted).is_success
    assert client.get(inspected).json()["ref"] == client.get(tracked).json()["ref"] == "42"
    lost = issues(client, {"objects": {"Vehicle": SUBJECT}})
    assert "Vehicle would disappear or change its public definition" in lost


def test_versions_of_an_interface_can_overlap(client, installation, register, submit):
    """Applications move from one version to the next without switching together."""
    publish(client, installation, register, submit, "vehicles")
    endpoint, _, body = contract(client, "Inspectable@1")
    assert client.put(endpoint, json=body).is_success
    edits = {"interfaces": {"Inspectable@2": {"properties": {"ref": STRING, "label": STRING}}}}
    activate(client, propose(client, edits | {"objects": {"Vehicle": SUBJECT | {"implements": ["Inspectable@2", "Inspectable@1"]}}}))
    # The version that single-interface clients already read stays first.
    assert objects(client)["Vehicle"]["implements"] == ["Inspectable@1", "Inspectable@2"]
    newer, _, wanted = contract(client, "Inspectable@2")
    assert client.put(newer, json=wanted).is_success
    assert client.get(endpoint).json()["revision"] == 1


def test_upgrade_adds_storage_without_rewriting_revisions(client, installation):
    model = client.get(MODEL).json()
    with get_engine().begin() as db:
        db.exec_driver_sql("DROP TABLE ontology_object_interfaces")
    with pytest.raises(RuntimeError, match="upgraded API"):
        check_worker_schema(get_engine())
    prepare_ledger(get_engine(), installation)
    check_worker_schema(get_engine())
    assert client.get(MODEL).json() == model
    assert client.get(f"{API}/revisions").json()["items"][0]["id"] == model["revision"]["id"]


def test_seed_declares_only_the_pipeline_interface(client):
    fresh = Installation(seed=False)
    fresh._seed["types"]["Vehicle"]["interfaces"] = ["Trackable@1"]
    with pytest.raises(ValueError, match="management change"):
        fresh.load_seed()
