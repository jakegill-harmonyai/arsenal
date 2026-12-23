"""Refresh planning works without a database, worker or Iceberg connection."""

from dataclasses import replace

import pytest

from ontology.model import Binding, Snapshot, Source
from src.services.ontology.refresh.planner import RunEvidence, SourceState, Target, plan_refreshes


def target(name, *parents):
    source = Source(table="raw.checks", columns={"ref": "id"})
    return Target(1, Binding(pipeline=name, sources={"input": source}), {}, {f"link:{p}": p for p in parents})


def test_reject_cycle_and_missing_parent_before_returning_any_decisions():
    graph = {"one": target("one", "two"), "two": target("two", "three")}
    with pytest.raises(ValueError, match="two requires a binding for three"):
        plan_refreshes(graph, {})
    graph["three"] = target("three", "one")
    with pytest.raises(ValueError, match=r"cycle: (one|two|three) -> .* -> .* -> \1"):
        plan_refreshes(graph, {})


def test_equality_uses_full_snapshot_identity_and_runtime_config():
    pin = Snapshot(table="raw.checks", uuid="abc", snapshot_id=2**62)
    output = Snapshot(table="derived.report", uuid="report", snapshot_id=14)
    published = RunEvidence(11, 1, {}, {"raw.checks": pin}, output)
    report = replace(target("report"), publication=published)

    def decide(checkpoint, **updates):
        return plan_refreshes({"report": replace(report, **updates)}, {"raw.checks": SourceState(checkpoint)})[0]

    assert decide(pin).state == "current"
    for change in [{"uuid": "def"}, {"snapshot_id": 1}, {"snapshot_id": pin.snapshot_id + 1}]:
        decision = decide(pin.model_copy(update=change))
        assert decision.state == "ready" and decision.changed_tables == ["raw.checks"]
    assert decide(pin, runtime_config={"threads": 4}).state == "ready"
    assert decide(pin, runtime_config=None).blockers[0].reason == "runtime_unavailable"
    assert decide(None).blockers[0].reason == "missing_checkpoint"
    assert decide(pin, active_run_id=12).state == "running"


def test_multiple_paths_propagate_one_cause_and_do_not_release_descendants_early():
    graph = {
        "consumer": target("consumer", "join"),
        "join": target("join", "left", "right"),
        "left": target("left"),
        "right": target("right"),
    }
    sources = {"raw.checks": SourceState(Snapshot(table="raw.checks", uuid="abc", snapshot_id=5))}
    result = plan_refreshes(graph, sources, frozenset({"raw.checks"}))
    assert result == plan_refreshes(dict(reversed(graph.items())), sources, frozenset({"raw.checks"}))
    assert [row.state for row in result] == ["ready", "ready", "waiting", "waiting"]
    assert result[2].waiting_for == ["left", "right"]
    assert result[3].affected_by == ["raw.checks"]
    assert result[3].waiting_for == ["join"]
