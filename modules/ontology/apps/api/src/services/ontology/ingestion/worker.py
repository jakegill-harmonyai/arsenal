"""Land complete extractions in Iceberg and publish their checkpoints through PostgreSQL."""

import hashlib
import logging
from contextlib import nullcontext
from dataclasses import dataclass, replace
from datetime import timedelta
from itertools import chain
from typing import Any
from uuid import UUID, uuid4

import pyarrow as pa
import pyarrow.compute as pc
from pyiceberg.exceptions import NoSuchTableError
from pyiceberg.table import Table, Transaction
from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from ontology.connectors import Selection, Since, SourceError, SQLConnection, consistent_read, read
from ontology.model import Snapshot
from src.lib.db.session import get_engine
from src.lib.installation import Installation
from src.models.ontology.batches import ChangeBatch
from src.models.ontology.extraction import Extraction, ExtractionGroup, ExtractionPart
from src.models.ontology.model import OntologySync, OntologySyncRun
from src.models.ontology.registry import OntologyRunStatus as Status
from src.models.ontology.sources import SourceCoverage, SyncCoverage
from src.services.ontology.run.attempt import LEASE, MAX_ATTEMPTS

from .changes import OWNER, REQUEST, PreparedBatch, commit_journal, prepare_batch
from .groups import schedule_groups
from .inventory import installed

logger = logging.getLogger(__name__)
Prepared = Transaction | Table | PreparedBatch


@dataclass(frozen=True)
class SyncAttempt:
    run_id: int
    request_id: UUID
    claim_id: UUID
    sync: OntologySync
    digest: str | None
    group_id: int | None = None
    others: tuple["SyncAttempt", ...] = ()
    incremental: bool = False
    reload: bool = False


def _schedule(session: Session, installation: Installation) -> None:
    """Coalesce missed intervals and let the active-run index prevent overlapping refreshes."""
    due = session.scalars(
        select(OntologySync)
        .where(OntologySync.catalog == installation.name, OntologySync.next_due <= func.now())
        .order_by(OntologySync.next_due)
        .limit(20)
        .with_for_update(skip_locked=True)
    )
    for sync in due:
        sync.next_due = func.now() + timedelta(seconds=sync.interval_seconds)
        if installed(installation, sync):
            session.execute(
                insert(OntologySyncRun)
                .values(catalog=sync.catalog, sync_id=sync.id, request_id=uuid4(), status=Status.QUEUED)
                .on_conflict_do_nothing()
            )


def claim(installation: Installation) -> SyncAttempt | None:
    with Session(get_engine()) as session, session.begin():
        _schedule(session, installation)
        schedule_groups(session, installation)
        # One queue entry owns every part. A follower can never be claimed alone.
        follower = exists().where(ExtractionPart.run_id == OntologySyncRun.id, ExtractionPart.extraction_id != OntologySyncRun.id)
        run = session.scalar(
            select(OntologySyncRun)
            .where(
                OntologySyncRun.catalog == installation.name,
                ~follower,
                or_(
                    OntologySyncRun.status == Status.QUEUED, (OntologySyncRun.status == Status.RUNNING) & (OntologySyncRun.lease_until <= func.now())
                ),
            )
            .order_by(OntologySyncRun.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if run is None:
            return None
        extraction = session.get(Extraction, run.id)
        group_id = extraction.group_id if extraction else None
        runs = [run]
        if extraction:
            runs = list(
                session.scalars(
                    select(OntologySyncRun)
                    .join(ExtractionPart)
                    .where(ExtractionPart.extraction_id == run.id)
                    .order_by(OntologySyncRun.id)
                    .with_for_update(of=OntologySyncRun)
                )
            )
        if run.attempt >= MAX_ATTEMPTS:
            for part in runs:
                part.status = Status.FAILED
                part.error = "Worker lease expired too many times"
                part.finished_at = func.now()
                part.lease_until = part.claim_id = None
            return None
        claim_id = uuid4()
        attempts = []
        for part in runs:
            sync = session.get(OntologySync, part.sync_id)
            session.expunge(sync)
            part.status = Status.RUNNING
            part.attempt += 1
            part.claim_id = claim_id
            part.started_at = part.started_at or func.now()
            part.lease_until = func.clock_timestamp() + LEASE
            attempts.append(SyncAttempt(part.id, part.request_id, claim_id, sync, part.digest, group_id, reload=part.reload))
        leader, *others = attempts
        return replace(leader, others=tuple(others), incremental=not extraction and session.get(ChangeBatch, leader.run_id) is not None)


def _live(attempt: SyncAttempt):
    return (
        OntologySyncRun.id == attempt.run_id,
        OntologySyncRun.claim_id == attempt.claim_id,
        OntologySyncRun.status == Status.RUNNING,
        OntologySyncRun.lease_until > func.clock_timestamp(),
    )


def renew(session: Session, attempt: SyncAttempt) -> bool:
    statement = update(OntologySyncRun).where(*_live(attempt)).values(lease_until=func.clock_timestamp() + LEASE).returning(OntologySyncRun.id)
    changed = session.scalar(statement)
    if changed and attempt.others:
        session.execute(
            update(OntologySyncRun)
            .where(
                OntologySyncRun.id.in_([part.run_id for part in attempt.others]),
                OntologySyncRun.claim_id == attempt.claim_id,
            )
            .values(lease_until=func.clock_timestamp() + LEASE)
        )
    session.commit()
    return changed is not None


def _storage_type(kind: pa.DataType) -> pa.DataType:
    """Iceberg represents both Arrow offset widths using the same logical types."""
    if pa.types.is_string(kind):
        return pa.large_string()
    if pa.types.is_binary(kind):
        return pa.large_binary()
    return kind


def _highest(table: Table, cursor: str) -> Any:
    """Read one column. The table head can be ahead of the checkpoint after a lost claim, and its rows must not load twice."""
    batches = table.scan(selected_fields=(cursor,)).to_arrow_batch_reader()
    return max((value for batch in batches if (value := pc.max(batch[cursor]).as_py()) is not None), default=None)


def _prepare(installation: Installation, attempt: SyncAttempt, session: Connection | None = None) -> Prepared:
    """Stage files before taking the final claim lock. Reuse a commit that outlived its worker."""
    sync = attempt.sync
    catalog = installation.catalog
    try:
        table = catalog.load_table(sync.destination)
    except NoSuchTableError:
        if sync.checkpoint:
            raise SourceError("Managed table is missing") from None
        table = None
    if table is not None:
        if table.properties.get(OWNER) != str(sync.owner) or (sync.checkpoint and sync.checkpoint["uuid"] != str(table.metadata.table_uuid)):
            raise SourceError("Destination belongs to another writer")
        head = table.current_snapshot()
        # A partially committed group must be read again in full under a single new SQL snapshot.
        if not attempt.group_id and not attempt.incremental and head and head.summary and head.summary.get(REQUEST) == str(attempt.request_id):
            return table
    path = None
    if attempt.digest:
        path = installation.uploads / sync.owner.hex / attempt.digest
        with path.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != attempt.digest:
                raise SourceError("Uploaded file no longer matches its receipt")
    if attempt.incremental:
        return prepare_batch(catalog, sync, table, attempt.run_id, path)
    properties = {REQUEST: str(attempt.request_id)}
    adding = sync.cursor is not None and table is not None and not attempt.reload
    since = Since.model_validate(sync.since) if sync.since else None
    selection = Selection(since, sync.cursor, _highest(table, sync.cursor) if adding else None)
    with read(installation.connections[sync.connection], sync.resource, path, session=session, selection=selection) as reader:
        schema = reader.schema
        if not schema.names or any(not name.strip() for name in schema.names) or len(set(schema.names)) != len(schema):
            raise SourceError("Expected distinct, non-empty column names")
        if any(pa.types.is_null(field.type) for field in schema):
            raise SourceError("Untyped column. Supply typed data or a Parquet schema")
        if sync.cursor and not (pa.types.is_integer(kind := schema.field(sync.cursor).type) or pa.types.is_decimal(kind)):
            raise SourceError("The cursor must be a number that grows with every new row")
        if table is None:
            catalog.create_namespace_if_not_exists("raw")
            transaction = catalog.create_table_transaction(
                sync.destination, schema=schema, properties={"format-version": "2", OWNER: str(sync.owner)}
            )
            transaction.append(reader, snapshot_properties=properties)
        else:
            expected = table.schema().as_arrow()
            if expected.names != schema.names or expected.types != [_storage_type(kind) for kind in schema.types]:
                raise SourceError("Source schema changed. Check column names, order and types")
            if adding and (first := next((batch for batch in reader if batch.num_rows), None)) is None:
                return table
            transaction = table.transaction()
            if adding:
                added = pa.RecordBatchReader.from_batches(schema, chain([first], reader))
                transaction.append(added, snapshot_properties=properties)
            else:
                transaction.overwrite(reader, snapshot_properties=properties)
    return transaction


def _publish(session: Session, run: OntologySyncRun, attempt: SyncAttempt, prepared: Prepared) -> None:
    batch = None
    if isinstance(prepared, PreparedBatch):
        batch = commit_journal(session, run.id, prepared, str(attempt.request_id))
        prepared = prepared.current
    # A table means there was nothing left to commit: an earlier attempt did, or the source has no new rows.
    table = prepared if isinstance(prepared, Table) else prepared.commit_transaction()
    head = table.current_snapshot()
    if not head or not head.summary or (table is not prepared and head.summary.get(REQUEST) != str(attempt.request_id)):
        raise SourceError("The extraction could not be verified")
    run.output = Snapshot(table=attempt.sync.destination, uuid=str(table.metadata.table_uuid), snapshot_id=head.snapshot_id).model_dump()
    if batch:
        batch.output_id = head.snapshot_id
    run.row_count = int(head.summary["total-records"])
    run.status = Status.SUCCEEDED
    if attempt.group_id:
        part = session.get(ExtractionPart, run.id)
        part.table_uuid = run.output["uuid"]
        part.snapshot_id = head.snapshot_id
    session.get(OntologySync, run.sync_id).checkpoint = run.output
    coverage = session.get(SyncCoverage, run.id)
    if coverage:
        session.add(SourceCoverage(definition_id=coverage.definition_id, snapshot_id=head.snapshot_id, complete_through=coverage.complete_through))


def _finish(attempt: SyncAttempt, prepared: Prepared | None, error: str | None = None, others: tuple[Prepared, ...] = ()) -> bool:
    """Only the live group leader can publish. All checkpoint writes share this transaction."""
    with Session(get_engine()) as session, session.begin():
        leader = session.scalar(select(OntologySyncRun).where(*_live(attempt)).with_for_update())
        if leader is None:
            return False
        parts = (attempt, *attempt.others)
        runs = [leader] + [session.get(OntologySyncRun, part.run_id, with_for_update=True) for part in attempt.others]
        if any(run.claim_id != attempt.claim_id or run.status != Status.RUNNING for run in runs):
            return False
        if prepared is None:
            for run in runs:
                run.status = Status.FAILED
                run.error = error
        else:
            for run, part, staged in zip(runs, parts, (prepared, *others), strict=True):
                _publish(session, run, part, staged)
            if attempt.group_id:
                session.get(ExtractionGroup, attempt.group_id).ready = True
        finished = session.scalar(select(func.clock_timestamp()))
        for run in runs:
            run.finished_at = finished
            run.claim_id = run.lease_until = None
        return True


def execute(installation: Installation, attempt: SyncAttempt) -> bool:
    part = attempt
    try:
        members = (attempt, *attempt.others)
        for part in members:
            if not installed(installation, part.sync):
                raise SourceError("The installed resource or destination changed")
        part = attempt
        config = installation.connections[attempt.sync.connection]
        shared = attempt.group_id and isinstance(config, SQLConnection)
        context = consistent_read(config, [member.sync.resource for member in members]) if shared else nullcontext()
        staged = []
        with context as connection:
            for part in members:
                staged.append(_prepare(installation, part, connection))
    except SourceError as error:
        reason = f"{part.sync.name}: {error}" if attempt.group_id else str(error)
        return _finish(attempt, None, reason)
    except Exception as error:  # noqa: BLE001 - keep driver diagnostics out of the ledger and logs
        logger.warning("Sync run %s could not read its input (%s)", part.run_id, type(error).__name__)
        reason = "Read failed. Check the source, format, schema and worker configuration"
        return _finish(attempt, None, f"{part.sync.name}: {reason}" if attempt.group_id else reason)
    try:
        return _finish(attempt, staged[0], others=tuple(staged[1:]))
    except Exception as error:  # noqa: BLE001 - preserve the claim for reconciliation after an ambiguous commit
        logger.warning("Sync run %s awaiting commit recovery (%s)", attempt.run_id, type(error).__name__)
        return False
