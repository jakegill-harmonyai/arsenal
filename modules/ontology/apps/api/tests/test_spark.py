"""Spark adapter checks that require no running server or catalog."""

import pytest

from ontology.engines import connect
from ontology.model import Spark
from ontology.relational import DISTRIBUTED_SQL


def test_missing_endpoint(monkeypatch):
    profile = Spark(engine="spark", catalog="warehouse", endpoint_env="EXAMPLE_ENDPOINT")
    monkeypatch.delenv(profile.endpoint_env, raising=False)
    with pytest.raises(ValueError, match=profile.endpoint_env), connect(profile, None):
        pytest.fail("Missing endpoint was accepted")


def test_spark_string_literal_is_independent_of_parser_escape_settings():
    value = "O'Brien \\ 工厂"
    assert DISTRIBUTED_SQL.literal(value) == f"decode(unhex('{value.encode().hex()}'), 'UTF-8')"


def test_distributed_lowering_of_managed_plan():
    from ontology.model import Input, QueryPlan
    from ontology.relational import render

    plan = QueryPlan(
        steps=[
            {"id": "typed", "input": "events", "operation": "convert", "target": "instant", "field": "timestamp"},
            {"id": "subset", "input": "typed", "operation": "project", "fields": ["timestamp", "order"]},
        ],
        output="subset",
    )
    sql = render(plan, {"events": Input(fields={"timestamp": "string", "order": "string"}, key=["order"])}, DISTRIBUTED_SQL)
    assert "CAST(`timestamp` AS TIMESTAMP)" in sql and "`order`" in sql
    assert "REPLACE" not in sql and "TIMESTAMPTZ" not in sql
