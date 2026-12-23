"""A clock for a sampled series is a declared property of its pipeline definition."""

import pytest
from industrialize.ontology.sdk.models import Relation as PublishedRelation
from pydantic import ValidationError

from ontology.model import Relation


def test_only_declared_clocks_identify_samples():
    fields = {"id": "int", "sample": "instant", "created": "instant"}
    ordinary = Relation(fields=fields, key=["id"])
    assert "time_series" not in ordinary.model_dump()
    assert PublishedRelation.model_validate(ordinary.model_dump()).time_series == []
    signal = Relation(fields=fields, key=["id"], time_series=["sample"])
    assert PublishedRelation.model_validate(signal.model_dump()).time_series == ["sample"]
    for invalid in (["unknown"], ["id"], ["created", "created"]):
        with pytest.raises(ValidationError, match="distinct instant"):
            Relation(fields=fields, key=["id"], time_series=invalid)
