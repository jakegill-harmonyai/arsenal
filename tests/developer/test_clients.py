"""Exercise the public interfaces from the two installed SDK wheels."""

import json
from types import SimpleNamespace as Record
from uuid import uuid4

import httpx
import pytest
from industrialize.ontology.management import (
    Conflict,
    InvalidRequest,
    Management,
    Target,
    pages,
    wait_for,
)
from industrialize.ontology.sdk import Ontology

APP = str(uuid4())
ROOT = "http://spoke.test"
DEV = Target("dev-local", ROOT, ROOT)


def test_scoped_configuration(monkeypatch):
    monkeypatch.delenv("ONTOLOGY_URL", raising=False)
    monkeypatch.delenv("ONTOLOGY_APPLICATION_ID", raising=False)
    with pytest.raises(ValueError):
        Ontology()
    monkeypatch.setenv("ONTOLOGY_URL", ROOT)
    for bad in ("", "all", "../other"):
        monkeypatch.setenv("ONTOLOGY_APPLICATION_ID", bad)
        with pytest.raises(ValueError):
            Ontology()
    monkeypatch.setenv("ONTOLOGY_APPLICATION_ID", APP)
    with Ontology() as app:
        assert not hasattr(app, "pipelines")
        with pytest.raises(ValueError):
            app.publication("../other")
    for unsafe in [
        "http://user:secret@example.test",
        "file:///tmp",
        "https://example.test?token=private",
    ]:
        with pytest.raises(ValueError):
            Target("staging", unsafe, ROOT)


def test_named_inputs(monkeypatch):
    monkeypatch.setenv("ONTOLOGY_URL", ROOT)
    monkeypatch.setenv("ONTOLOGY_APPLICATION_ID", APP)

    def respond(req):
        base = f"/applications/{APP}/ontology/inputs"
        obj = {
            "run_id": 3,
            "object_type": "asset",
            "interface": "part",
            "ref": "a",
            "label": "A",
            "properties": {},
            "relationships": {},
        }
        if req.url.path == base:
            return httpx.Response(
                200,
                json=[
                    {"capability": "audit", "version": 1, "ready": True, "inputs": []}
                ],
            )
        if req.url.path == base + "/audit.part@1/objects/a":
            return httpx.Response(200, json=obj)
        assert req.url.path == base + "/audit.used@1/links/a"
        assert dict(req.url.params) == {
            "reverse": "true",
            "limit": "4",
            "cursor": "next page",
        }
        return httpx.Response(200, json={"items": [obj]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        with Ontology(client=http) as app:
            assert app.inputs.capabilities()[0].ready
            assert app.inputs.get_object("audit.part@1", "a").label == "A"
            assert (
                app.inputs.linked_objects(
                    "audit.used@1", "a", reverse=True, limit=4, cursor="next page"
                )
                .items[0]
                .ref
                == "a"
            )
        assert not http.is_closed


def test_truncation_and_run_pin():
    def respond(req):
        assert (
            req.url.path
            == f"/applications/{APP}/ontology/publications/audit.rows@1/query"
        )
        run = json.loads(req.content)["run_id"]
        return httpx.Response(
            200, json={"rows": [], "truncated": True, "run_id": 10 if run == 9 else run}
        )

    with (
        httpx.Client(transport=httpx.MockTransport(respond)) as http,
        Ontology(ROOT, application_id=APP, client=http) as app,
    ):
        with pytest.raises(ValueError, match="Incomplete"):
            app.inputs.publication("audit.rows@1", run_id=10).query().complete()
        with pytest.raises(ValueError, match="different"):
            app.publication("audit.rows@1", run_id=9).query()


@pytest.mark.parametrize(("code", "error"), [(409, Conflict), (422, InvalidRequest)])
def test_failed_edit_is_not_retried(code, error):
    requests = []

    def respond(req):
        requests.append(req)
        return httpx.Response(code, json={"detail": "recheck"})

    with (
        httpx.Client(transport=httpx.MockTransport(respond)) as http,
        Management(DEV, client=http) as admin,
    ):
        with pytest.raises(error) as exc:
            admin.pipelines.edit(7, 3, name="test")
        assert exc.value.response.json()["detail"] == "recheck"
    assert len(requests) == 1 and json.loads(requests[0].content)["version"] == 3


def test_poll_and_pagination():
    with pytest.raises(TimeoutError, match="job 7"):
        wait_for(lambda: Record(id=7, status="running"), timeout=0)
    assert wait_for(lambda: Record(status="failed")).status == "failed"
    assert list(
        pages(
            lambda cursor=None: Record(
                has_more=not cursor, items=[cursor], next_cursor="b"
            )
        )
    ) == [None, "b"]
    with pytest.raises(ValueError):
        list(
            pages(lambda cursor=None: Record(has_more=True, items=[], next_cursor="b"))
        )


def test_review_uses_registrar():
    def respond(req):
        assert req.method == "POST"
        assert req.url.path == f"/registrar/applications/{APP}/contract/review-dataset"
        assert req.url.params["pipeline"] == "events@1"
        return httpx.Response(
            200,
            json={
                "application_id": APP,
                "draft": {"revision": 4, "resources": []},
                "diff": "review",
                "evaluation": {"requirements": None, "capabilities": []},
            },
        )

    with (
        httpx.Client(transport=httpx.MockTransport(respond)) as http,
        Management(DEV, client=http) as admin,
    ):
        assert admin.review_dataset(APP, "events@1")["diff"] == "review"


def test_production_sdk_is_inspection_only():
    with Management(Target("production", ROOT, ROOT)) as admin:
        with pytest.raises(PermissionError):
            admin.ontology.create_connection({"name": "files"})
        with pytest.raises(PermissionError):
            admin.registrar.save_contract({}, application_id=APP)
