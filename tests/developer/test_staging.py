"""Portable plans can be inspected before staging creates a new draft."""

import json

import httpx
import pytest
from industrialize.ontology.management import Management, Target

SOURCE = Target("dev-local", "https://dev.test", "https://dev.test")
DEST = Target("staging", "https://stage.test", "https://stage.test")


def test_compare_dependencies_without_bindings():
    fields = {"name": "string", "weight": "decimal"}
    shape = {"fields": fields, "key": ["name"], "units": {"weight": "kg"}}
    spec = {
        "name": "items",
        "inputs": {"items": shape},
        "steps": [
            {
                "id": "trim",
                "input": "items",
                "operation": "project",
                "fields": list(fields),
            }
        ],
        "output": {"step": "trim", "key": ["name"]},
    }
    definition = {
        "id": "items@1",
        "interface": None,
        "inputs": spec["inputs"],
        "output": shape,
        "relationships": {},
        "measures": {},
        "engines": [],
    }

    def respond(req):
        assert req.method == "GET"
        source = req.url.host == "dev.test"
        if req.url.path.endswith("/items@1"):
            assert source
            return httpx.Response(
                200,
                json={
                    "definition": definition,
                    "spec": spec,
                    "retired": False,
                    "fingerprint": "example",
                    "bindings": [445],
                    "compiler": None,
                    "lineage": None,
                    "dependents": [],
                },
            )
        if req.url.path.endswith("/pipelines"):
            assert not source
            return httpx.Response(200, json=[])
        assert req.url.path.endswith("/management/model")
        revision = {
            "id": 1,
            "parent_id": None,
            "author": "engineer",
            "summary": "draft",
            "created_at": "2026-01-01T00:00:00Z",
        }
        model = {
            "quantity_kinds": {"mass": {"canonical_unit": "kg"}},
            "units": {"kg": {"quantity_kind": "mass", "scale": 1 if source else 2}},
        }
        if source:
            model.update(
                objects={
                    "Item": {
                        "implements": ["Named@1", "Weighed@1"],
                        "properties": {"name": {"type": "string"}},
                    },
                    "Unused": {"properties": {}},
                },
                interfaces={"Named@1": {"properties": {}}, "Weighed@1": {"properties": {}}},
                object_mappings={
                    "Item": {
                        "binding_id": 445,
                        "pipeline": "items@1",
                        "fields": {"name": "name"},
                    }
                },
            )
        return httpx.Response(200, json={"revision": revision, "definition": model})

    with (
        httpx.Client(transport=httpx.MockTransport(respond)) as http,
        Management(SOURCE, client=http) as dev,
        Management(DEST, client=http) as stage,
    ):
        report = stage.compare_pipeline(dev, "items@1")
        assert report["missing"] == [
            "interfaces.Named@1",
            "interfaces.Weighed@1",
            "objects.Item",
        ]
        assert "scale" in report["model_diff"]
        assert report["spec"] == spec
        assert "445" not in json.dumps(report) and "Unused" not in json.dumps(report)
        with pytest.raises(ValueError):
            dev.compare_pipeline(stage, "items@1")
