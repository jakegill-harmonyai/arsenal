"""Land complete extractions in Iceberg and publish their checkpoints through PostgreSQL."""

import hashlib
import logging
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

import pyarrow as pa
from pyiceberg.exceptions import NoSuchTableError
from pyiceberg.table import Table, Transaction
from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ontology.connectors import SourceError, read
from ontology.model import Snapshot
from src.lib.db.session import get_engine
from src.lib.installation import Installation
from src.models.ontology.model import OntologySync, OntologySyncRun
from src.models.ontology.registry import OntologyRunStatus as Status
from src.services.ontology.run.attempt import LEASE, MAX_ATTEMPTS

from .inventory import installed

logger = logging.getLogger(__name__)
OWNER = "shipyard.sync-owner"
REQUEST = "shipyard.extraction"


@dataclass(frozen=True)
class SyncAttempt:
    run_id: int
    request_id: UUID
    claim_id: UUID
    sync: OntologySync
    digest: str | None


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
        run = session.scalar(
            select(OntologySyncRun)
            .where(
                OntologySyncRun.catalog == installation.name,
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
        if run.attempt >= MAX_ATTEMPTS:
            run.status = Status.FAILED
            run.error = "Worker lease expired too many times"
            run.finished_at = func.now()
            run.lease_until = run.claim_id = None
            return None
        sync = session.get(OntologySync, run.sync_id)
        session.expunge(sync)
        run.status = Status.RUNNING
        run.attempt += 1
        run.claim_id = uuid4()
        run.started_at = run.started_at or func.now()
        run.lease_until = func.clock_timestamp() + LEASE
        return SyncAttempt(run.id, run.request_id, run.claim_id, sync, run.digest)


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
    session.commit()
    return changed is not None


def _storage_type(kind: pa.DataType) -> pa.DataType:
    """Iceberg represents both Arrow offset widths using the same logical types."""
    if pa.types.is_string(kind):
        return pa.large_string()
    if pa.types.is_binary(kind):
        return pa.large_binary()
    return kind


def _prepare(installation: Installation, attempt: SyncAttempt) -> Transaction | Table:
    """Stage files before taking the final claim lock. Reuse a commit that outlived its worker."""
    sync = attempt.sync
    if not installed(installation, sync):
        raise SourceError("The installed resource or destination changed")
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
        if head and head.summary and head.summary.get(REQUEST) == str(attempt.request_id):
            return table
    path = None
    if attempt.digest:
        path = installation.uploads / sync.owner.hex / attempt.digest
        with path.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != attempt.digest:
                raise SourceError("Uploaded file no longer matches its receipt")
    properties = {REQUEST: str(attempt.request_id)}
    with read(installation.connections[sync.connection], sync.resource, path) as reader:
        schema = reader.schema
        if not schema.names or any(not name.strip() for name in schema.names) or len(set(schema.names)) != len(schema):
            raise SourceError("Expected distinct, non-empty column names")
        if any(pa.types.is_null(field.type) for field in schema):
            raise SourceError("Untyped column. Supply typed data or a Parquet schema")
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
            transaction = table.transaction()
            transaction.overwrite(reader, snapshot_properties=properties)
    return transaction


def _finish(attempt: SyncAttempt, prepared: Transaction | Table | None, error: str | None = None) -> bool:
    """Only a current claim may commit. A crash between commits leaves the previous checkpoint visible."""
    with Session(get_engine()) as session, session.begin():
        run = session.scalar(select(OntologySyncRun).where(*_live(attempt)).with_for_update())
        if run is None:
            return False
        if prepared is None:
            run.status = Status.FAILED
            run.error = error
        else:
            table = prepared if isinstance(prepared, Table) else prepared.commit_transaction()
            head = table.current_snapshot()
            if not head or not head.summary or head.summary.get(REQUEST) != str(attempt.request_id):
                raise SourceError("The extraction could not be verified")
            run.output = Snapshot(table=attempt.sync.destination, uuid=str(table.metadata.table_uuid), snapshot_id=head.snapshot_id).model_dump()
            run.row_count = int(head.summary["total-records"])
            run.status = Status.SUCCEEDED
            session.get(OntologySync, run.sync_id).checkpoint = run.output
        run.finished_at = func.clock_timestamp()
        run.claim_id = run.lease_until = None
        return True


def execute(installation: Installation, attempt: SyncAttempt) -> bool:
    try:
        prepared = _prepare(installation, attempt)
    except SourceError as error:
        return _finish(attempt, None, str(error))
    except Exception as error:  # noqa: BLE001 - keep driver diagnostics out of the ledger and logs
        logger.warning("Sync run %s could not read its input (%s)", attempt.run_id, type(error).__name__)
        return _finish(attempt, None, "Read failed. Check the source, format, schema and worker configuration")
    try:
        return _finish(attempt, prepared)
    except Exception as error:  # noqa: BLE001 - preserve the claim for reconciliation after an ambiguous commit
        logger.warning("Sync run %s awaiting commit recovery (%s)", attempt.run_id, type(error).__name__)
        return False
