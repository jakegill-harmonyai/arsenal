"""The HTTP adapter must preserve published types and application-owned readiness limits."""

import pytest
from pydantic import ValidationError

from src.schemas.contract import ContractWrite, PublishedResource


def test_typed_input_round_trip():
    field = {"type": "decimal", "value_type": "Diameter@1", "unit": "mm"}
    resource = PublishedResource.model_validate(
        {"kind": "dataset", "name": "parts@1", "pipeline": "parts@1", "fields": ["diameter"], "columns": {"diameter": field}}
    )
    assert resource.columns["diameter"].value_type == "Diameter@1"
    # An Ontology from before multiple interfaces omits the list.
    assert resource.interfaces == []
    lot = {"kind": "object", "name": "Lot", "pipeline": "lots@1", "fields": [], "interface": "A@1", "interfaces": ["A@1", "B@1"]}
    assert PublishedResource.model_validate(lot).interfaces == ["A@1", "B@1"]
    requirement = {
        "name": "measurements",
        "kind": "dataset",
        "key": ["part"],
        "fields": {"part": {"type": "string"}, "diameter": field},
        "max_source_age_seconds": 3600,
    }
    draft = {
        "revision": 0,
        "resources": [],
        "requirements": {"capabilities": [{"name": "inspect", "version": 1, "title": "Inspect", "inputs": [requirement]}]},
    }
    contract = ContractWrite.model_validate(draft)
    assert contract.model_dump(exclude_unset=True) == draft
    fields = contract.model_dump()["requirements"]["capabilities"][0]["inputs"][0]["fields"]
    assert "value_type" not in fields["part"]

    requirement["max_source_age_seconds"] = 0
    with pytest.raises(ValidationError):
        ContractWrite.model_validate(draft)
