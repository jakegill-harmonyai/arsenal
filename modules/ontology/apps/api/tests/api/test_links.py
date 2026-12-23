'''Exercise installed link definitions, the worker, snapshots and both navigation directions.'''

from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pyarrow.compute as pc
import pytest
import yaml
from ontology_sdk import Ontology
from refresh_factory import DECISIONS, GAUGE, LINK, RESULTS, RUNS, policies, select_policy, selection, upload
from refresh_factory import LOT as LOT_PIPELINE

from examples.erp.connected import export_csv
from examples.erp.seed import datasets
from src.lib.db.session import get_engine
from src.lib.installation import Installation
from src.services.ontology.refresh.worker import RECHECK, reconcile_once
from src.worker import run_once

pytestmark = pytest.mark.parametrize("client", ["erp"], indirect=True)
LOT = "/ontology/objects/ProductionLot/LOT-8000/links/inspected_with"
PAIR = "/ontology/publications/lot_gauges@1"


def test_traverse_and_page_links(client, register, submit, installation):
    bindings = {}
    for example in ["lots", "observations", "gauges", "lot_gauges"]:
        bindings[example] = register(f"erp/{example}")
        run = submit(bindings[example])
        assert run_once(installation)
        result = client.get(f"/ontology/runs/{run['id']}").json()
        assert result["status"] == "succeeded", result
    assert set(result["inputs"]) == {"raw.erp_results", "raw.erp_inspections", "link:lot_ref:subjects@1", "link:gauge_ref:gauges@1"}
    sdk = Ontology("http://testserver", client=client)
    assert {link.name: link.cardinality for link in sdk.link_types()} == {
        "Inspection.subject": "many_to_one", "InspectedWith": "many_to_many",
    }
    gauges = sdk.linked_objects("ProductionLot", "LOT-8000", "inspected_with")
    assert [item.ref for item in gauges.items] == [f"G-MCH-C01-{i}" for i in range(1, 4)]
    assert gauges.items[0].properties["instrument"] == "Dial indicator"
    page = sdk.linked_objects("Gauge", gauges.items[0].ref, "production_lots")
    assert page.has_more and page.next_cursor and len(page.items) == 50
    rest = sdk.linked_objects("Gauge", gauges.items[0].ref, "production_lots", cursor=page.next_cursor)
    assert not rest.has_more and rest.next_cursor is None
    assert [lot.ref for lot in page.items + rest.items] == [f"LOT-{8000 + 4*i}" for i in range(60)]
    inspections = sdk.linked_objects("ProductionLot", "LOT-8000", "inspections").items
    assert len(inspections) == 2
    for inspection in inspections:
        assert sdk.linked_objects("Inspection", inspection.ref, "subject").items == [page.items[0]]
        assert sdk.related_object("Inspection", inspection.ref, "subject") == page.items[0]

    assert client.get(LOT, params={"cursor": page.next_cursor}).status_code == 400
    assert client.get(LOT, params={"limit": 501}).status_code == 422
    assert client.get(LOT.replace("LOT-8000", "missing")).status_code == 404
    assert client.get(LOT.replace("inspected_with", "production_lots")).status_code == 404
    cursor = client.get(LOT, params={"limit": 1}).json()["next_cursor"]
    submit(bindings["gauges"])
    assert run_once(installation)
    assert client.get(LOT, params={"cursor": cursor}).status_code == 400
    replay = client.post(f"/ontology/runs/{run['id']}/replay", json={"request_id": str(uuid4())}).json()
    assert replay["inputs"] == run["inputs"] and run_once(installation)
    assert client.get(f"/ontology/runs/{replay['id']}").json()["status"] == "succeeded"
    assert client.get(PAIR).json()["id"] == run["id"]


def test_link_requires_published_endpoints_and_rejects_orphans(client, register, submit, installation):
    binding = register("erp/lot_gauges")
    response = client.post("/ontology/runs", json={"binding_id": binding, "request_id": str(uuid4())})
    assert response.status_code == 409 and "gauges@1" in response.text
    for name in ["erp/lots", "erp/gauges", "erp/lot_gauges"]:
        valid = submit(register(name))
        assert run_once(installation)
    data = yaml.safe_load((Path(__file__).resolve().parents[2] / "examples/erp/lot_gauges.yaml").read_text())
    data["sources"]["readings"]["columns"]["gauge_id"] = "instrument_type"
    wrong = client.post("/ontology/bindings", json=data).json()
    failed = submit(wrong["id"])
    assert run_once(installation)
    result = client.get(f"/ontology/runs/{failed['id']}").json()
    assert result["status"] == "failed" and "Unknown object reference in gauge_ref" in result["error"]
    assert client.get(PAIR).json()["id"] == valid["id"]


def test_empty_role_and_stale_endpoint(client, register, submit, installation):
    for name in ["erp/lots", "erp/gauges", "erp/lot_gauges"]:
        submit(register(name))
        assert run_once(installation)
    lots = installation.catalog.load_table("raw.erp_lots")
    original = lots.scan().to_arrow()

    lots.overwrite(original.filter(pc.not_equal(original["lot_no"], "LOT-8000")))
    submit(register("erp/lots"))
    assert run_once(installation)
    assert client.get(LOT).status_code == 404
    assert client.get("/ontology/objects/Gauge/G-MCH-C01-1/links/production_lots").status_code == 409
    lots.overwrite(original)
    submit(register("erp/lots"))
    assert run_once(installation)
    results = installation.catalog.load_table("raw.erp_results")
    rows = results.scan().to_arrow()
    results.overwrite(rows.filter(pc.not_equal(rows["gauge_id"], "G-MCH-C01-1")))
    submit(register("erp/lot_gauges"))
    assert run_once(installation)
    response = client.get("/ontology/objects/Gauge/G-MCH-C01-1/links/production_lots")
    assert response.json() == {"items": [], "next_cursor": None, "has_more": False}

@pytest.mark.parametrize(
    "changes, message",
    [
        ({"target": "Unknown"}, "Unknown endpoint"),
        ({"target_field": "lot_ref"}, "composite key"),
        ({"source_field": "unknown"}, "composite key"),
        ({"pipeline": "gauges@1"}, "dedicated pair pipeline"),
        ({"forward": "inspections"}, "Duplicate link role"),
    ],
)
def test_reject_broken_links_at_installation(client, tmp_path, monkeypatch, changes, message):
    root = Path(__file__).resolve().parents[2] / "examples"
    registry = yaml.safe_load((root / "registry.yaml").read_text())
    registry["links"]["InspectedWith"].update(changes)
    registry["pipeline_definitions"] = [str(root / file) for file in registry["pipeline_definitions"]]
    registry["runtimes"] = str(root / registry["runtimes"])
    path = tmp_path / "registry.yaml"
    path.write_text(yaml.safe_dump(registry))
    monkeypatch.setenv("ONTOLOGY_REGISTRY", str(path))
    with pytest.raises(ValueError, match=message):
        Installation()


def test_interval_link_keeps_one_pending_slot_until_slower_gauge_is_current(client, installation, factory, monkeypatch):
    # Exercise a session that reloads scheduled slots with a local UTC offset.
    monkeypatch.setenv("PGTZ", "America/New_York")
    get_engine().dispose()
    select_policy(client, LOT_PIPELINE, selection(factory[LOT_PIPELINE]))
    gauge = select_policy(client, GAUGE, selection(factory[GAUGE], mode="interval", interval_seconds=180))
    settings = selection(factory[LINK], mode="interval", interval_seconds=60)
    link = select_policy(client, LINK, settings)
    due = datetime.fromisoformat(link["next_due"])
    upstream_due = datetime.fromisoformat(gauge["next_due"])

    def decisions():
        return [row for row in client.get(DECISIONS, params={"pipeline": LINK}).json()["items"] if row["cause"] == "interval"]

    upload(client, "results", export_csv(datasets()["erp_results"]))
    assert run_once(installation)
    assert reconcile_once(installation, now=due) == []
    pending, = decisions()
    assert pending["slot_status"] == "pending" and pending["policy"]["decision"]["waiting_for"] == [GAUGE]
    assert reconcile_once(installation, now=due + timedelta(seconds=60)) == []
    get_engine().dispose()
    parent, = reconcile_once(installation, now=upstream_due)
    assert decisions() == [pending]
    assert run_once(installation)
    child, = reconcile_once(installation, now=upstream_due + RECHECK)
    final, = decisions()
    assert final["id"] == pending["id"] and final["scheduled_for"] == link["next_due"]
    assert final["slot_status"] == "submitted" and final["run_id"] == child
    assert final["policy"]["decision"]["parents"][GAUGE] == parent
    parent_run = client.get(f"{RUNS}/{parent}").json()
    child_run = client.get(f"{RUNS}/{child}").json()
    assert child_run["inputs"][RESULTS] == parent_run["inputs"][RESULTS]
    assert child_run["inputs"]["link:gauge_ref:gauges@1"] == parent_run["output"]
    assert datetime.fromisoformat(policies(client)[LINK]["next_due"]) == due + timedelta(seconds=180)
    assert run_once(installation)

    upload(client, "results", export_csv(datasets()["erp_results"]))
    assert run_once(installation)
    assert reconcile_once(installation, now=due + timedelta(seconds=180)) == []
    assert decisions()[0]["slot_status"] == "pending"
    select_policy(client, LINK, settings | {"expected_revision": 1, "enabled": False})
    assert decisions()[0]["slot_status"] == "superseded"
    assert policies(client)[LINK]["next_due"] is None
