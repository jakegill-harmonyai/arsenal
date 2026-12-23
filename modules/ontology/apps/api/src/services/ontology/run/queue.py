"""Insert a pinned run in the caller's ledger transaction."""

from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ontology.model import Snapshot
from src.models.ontology.model import OntologyRun
from src.models.ontology.registry import OntologyRunKind, OntologyRunStatus
from src.services.ontology.run.sources import pin_sources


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
        )
        .on_conflict_do_nothing(index_elements=["catalog", "request_id"])
        .returning(OntologyRun.id)
    )
    run_id = session.scalar(statement)
    if run_id is not None:
        pin_sources(session, run_id, catalog, inputs, replay_of)
    return run_id
