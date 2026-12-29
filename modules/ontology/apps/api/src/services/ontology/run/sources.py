"""Freeze the evidence available at submission. Read it without opening the source."""

from collections import defaultdict

from sqlalchemy import and_, insert, literal, select, tuple_
from sqlalchemy.orm import Session

from ontology.iceberg import is_publication
from ontology.model import Snapshot
from src.models.ontology.batches import ChangeBatch, PartialRefresh, RunStep
from src.models.ontology.extraction import ExtractionPart
from src.models.ontology.model import OntologyRun, OntologySync, OntologySyncRun
from src.models.ontology.sources import RunSource, SourceCoverage, SourceVersion
from src.schemas.ontology.run import BatchPin, IncrementalRead, RunDetailRead
from src.schemas.ontology.sources import PinnedSource, SourceVersionRead


def run_detail(session: Session, run: OntologyRun) -> RunDetailRead:
    """Preserve the original export identity across subsequent deliveries and replays."""
    pins = [(name, ref["uuid"], ref["snapshot_id"]) for name, ref in run.inputs.items() if not is_publication(name)]
    exports = {}
    batches = {}
    if pins:
        query = (
            select(OntologySync.destination, ExtractionPart.extraction_id)
            .select_from(ExtractionPart)
            .join(OntologySyncRun, OntologySyncRun.id == ExtractionPart.run_id)
            .join(OntologySync, OntologySync.id == OntologySyncRun.sync_id)
            .where(
                OntologySync.catalog == run.catalog,
                tuple_(OntologySync.destination, ExtractionPart.table_uuid, ExtractionPart.snapshot_id).in_(pins),
            )
        )
        exports = dict(session.execute(query).all())
        batch_query = (
            select(OntologySync.destination, OntologySyncRun.request_id, ChangeBatch.extraction_id, ChangeBatch.through_position)
            .select_from(ChangeBatch)
            .join(OntologySync, OntologySync.id == ChangeBatch.sync_id)
            .join(OntologySyncRun, OntologySyncRun.id == ChangeBatch.run_id)
            .join(SourceVersion, SourceVersion.id == ChangeBatch.definition_id)
            .where(
                OntologySync.catalog == run.catalog,
                tuple_(OntologySync.destination, SourceVersion.table_uuid, ChangeBatch.output_id).in_(pins),
            )
        )
        for table, batch, extraction, position in session.execute(batch_query):
            batches[table] = BatchPin(batch_id=batch, extraction_id=extraction, through=position)
    partial = session.get(PartialRefresh, run.id)
    return RunDetailRead.to_run_detail_read(
        run,
        pinned_sources(session, [run.id])[run.id],
        exports,
        batches,
        IncrementalRead.model_validate(partial) if partial else None,
        dict(session.execute(select(RunStep.node, RunStep.rows).where(RunStep.run_id == run.id)).all()),
    )


def pin_sources(session: Session, run_id: int, catalog: str, inputs: dict[str, Snapshot], replay_of: int | None) -> None:
    if replay_of is not None:
        session.execute(
            insert(RunSource).from_select(
                ["run_id", "definition_id", "coverage_snapshot_id"],
                select(literal(run_id), RunSource.definition_id, RunSource.coverage_snapshot_id).where(RunSource.run_id == replay_of),
            )
        )
        return
    pins = {name: ref for name, ref in inputs.items() if not is_publication(name)}
    if not pins:
        return
    # Select all definitions and matching declarations in one PostgreSQL statement.
    match = [(name, ref.uuid, ref.snapshot_id) for name, ref in pins.items()]
    query = (
        select(SourceVersion.id, SourceCoverage.snapshot_id)
        .outerjoin(
            SourceCoverage,
            and_(
                SourceCoverage.definition_id == SourceVersion.id,
                tuple_(SourceVersion.table, SourceVersion.table_uuid, SourceCoverage.snapshot_id).in_(match),
            ),
        )
        .where(SourceVersion.catalog == catalog, SourceVersion.table.in_(pins))
        .distinct(SourceVersion.table)
        .order_by(SourceVersion.table, SourceVersion.version.desc())
    )
    for version, snapshot in session.execute(query):
        session.add(RunSource(run_id=run_id, definition_id=version, coverage_snapshot_id=snapshot))


def pinned_sources(session: Session, run_ids: list[int]) -> dict[int, dict[str, PinnedSource]]:
    result = defaultdict(dict)
    if run_ids:
        query = (
            select(RunSource.run_id, SourceVersion, SourceCoverage.complete_through)
            .select_from(RunSource)
            .join(SourceVersion, RunSource.definition_id == SourceVersion.id)
            .outerjoin(
                SourceCoverage,
                and_(
                    SourceCoverage.definition_id == RunSource.definition_id,
                    SourceCoverage.snapshot_id == RunSource.coverage_snapshot_id,
                ),
            )
            .where(RunSource.run_id.in_(run_ids))
        )
        for run_id, version, cutoff in session.execute(query):
            result[run_id][version.table] = PinnedSource(
                definition=SourceVersionRead.model_validate(version, from_attributes=True), complete_through=cutoff
            )
    return result
