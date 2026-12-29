"""Insert a pinned run in the caller's ledger transaction."""

from collections.abc import Mapping
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ontology.model import SUBMITTED_AT, PipelineDefinition, PythonPlan, Snapshot
from src.models.ontology.model import OntologyRun
from src.models.ontology.registry import OntologyRunKind, OntologyRunStatus
from src.services.ontology.run.sources import pin_sources

_PARSE = {"date": date.fromisoformat, "datetime": datetime.fromisoformat, "int": int, "str": str}


def chosen_parameters(definition: PipelineDefinition) -> dict[str, str]:
    """The values a person must supply. A pipeline that needs one cannot refresh on a schedule."""
    plan = definition.query
    if not isinstance(plan, PythonPlan):
        return {}
    return {name: kind for name, kind in plan.parameters.items() if name != SUBMITTED_AT and name not in plan.defaults}


def same_parameters(definition: PipelineDefinition, saved: Mapping[str, str], given: Mapping[str, str]) -> bool:
    """Whether a repeated request asks for the same values. It may leave out only those the service fills in."""
    return given.items() <= saved.items() and chosen_parameters(definition).keys() <= given.keys()


def run_parameters(session: Session, definition: PipelineDefinition, given: Mapping[str, str]) -> dict[str, str]:
    """Check every supplied value now, and fill in the rest from the submission time."""
    required = chosen_parameters(definition)
    declared, defaults = (definition.query.parameters, definition.query.defaults) if isinstance(definition.query, PythonPlan) else ({}, {})
    if required.keys() - given.keys() or given.keys() - required.keys() - defaults.keys():
        raise ValueError(f"Expected parameters {sorted(required)}, received {sorted(given)}")
    for name, value in given.items():
        try:
            _PARSE[declared[name]](value)
        except ValueError as error:
            raise ValueError(f"{name} is not a valid {declared[name]}") from error
    if not defaults and SUBMITTED_AT not in declared:
        return dict(given)
    now = session.scalar(select(func.clock_timestamp())).astimezone(UTC)
    filled = {name: now.date().isoformat() for name in defaults}
    if SUBMITTED_AT in declared:
        filled[SUBMITTED_AT] = now.isoformat()
    return {**filled, **given}


def enqueue(
    session: Session,
    *,
    catalog: str,
    ontology_revision: int | None,
    binding_id: int,
    request_id: UUID,
    kind: OntologyRunKind,
    runtime: str,
    runtime_config: dict,
    inputs: dict[str, Snapshot],
    parameters: dict[str, str],
    replay_of: int | None = None,
) -> int | None:
    """Return the new run ID. On a duplicate request the caller must check the original intent."""
    statement = (
        insert(OntologyRun)
        .values(
            catalog=catalog,
            ontology_revision=ontology_revision,
            binding_id=binding_id,
            request_id=request_id,
            kind=kind,
            replay_of=replay_of,
            status=OntologyRunStatus.QUEUED,
            runtime=runtime,
            runtime_config=runtime_config,
            inputs={name: snapshot.model_dump() for name, snapshot in inputs.items()},
            parameters=parameters,
        )
        .on_conflict_do_nothing(index_elements=["catalog", "request_id"])
        .returning(OntologyRun.id)
    )
    run_id = session.scalar(statement)
    if run_id is not None:
        pin_sources(session, run_id, catalog, inputs, replay_of)
    return run_id
