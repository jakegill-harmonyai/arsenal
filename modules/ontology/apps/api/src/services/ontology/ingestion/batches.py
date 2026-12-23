"""Reserve one ordered range against one complete source checkpoint."""

import hashlib
import json
from typing import Annotated

from fastapi import Depends, HTTPException
from fastmcp.dependencies import Depends as Inject
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ontology.connectors import MAX_UPLOAD
from ontology.model import Snapshot
from src.lib.db.session import DbSession
from src.lib.installation import Installation, InstallationDep
from src.models.ontology.batches import ChangeBatch
from src.models.ontology.extraction import GroupMember
from src.models.ontology.model import OntologySync, OntologySyncRun
from src.models.ontology.registry import OntologyRunStatus as Status
from src.models.ontology.sources import SourceVersion
from src.schemas.ontology.batches import BatchHistory, BatchRead, BatchWrite
from src.schemas.ontology.catalog import SnapshotRead
from src.schemas.ontology.ingestion import SyncRunRead

from .delivery import attach_coverage, store_file
from .inventory import installed


def journal_name(sync: OntologySync) -> str:
    return f"history.changes_{sync.owner.hex}"


def checkpoint_batch(session: Session, sync: OntologySync) -> ChangeBatch | None:
    if not sync.checkpoint:
        return None
    return session.scalar(select(ChangeBatch).where(ChangeBatch.sync_id == sync.id, ChangeBatch.output_id == sync.checkpoint["snapshot_id"]))


def has_feed(session: Session, ids: list[int]) -> bool:
    # A rejected initial delivery must still allow an FDE to correct the baseline.
    query = (
        select(ChangeBatch.run_id)
        .join(OntologySyncRun, OntologySyncRun.id == ChangeBatch.run_id)
        .where(ChangeBatch.sync_id.in_(ids), OntologySyncRun.status != Status.FAILED)
        .limit(1)
    )
    return session.scalar(query) is not None


def _receipt(sync: OntologySync, batch: ChangeBatch, run: OntologySyncRun, version: int) -> BatchRead:
    journal = None
    if batch.journal_id is not None:
        journal = SnapshotRead(table=journal_name(sync), uuid=batch.journal_uuid, snapshot_id=str(batch.journal_id))
    return BatchRead(
        batch_id=run.request_id,
        extraction_id=batch.extraction_id,
        source_version=version,
        base_snapshot_id=str(batch.base_id),
        after=batch.after_position,
        through=batch.through_position,
        event_count=batch.event_count,
        applied_count=batch.applied_count,
        journal=journal,
        run=SyncRunRead.from_run(run, sync.name, batch),
    )


class BatchService:
    def __init__(self, session: Session, installation: Installation):
        self.session = session
        self.installation = installation
        self.catalog = installation.name

    def _sync(self, name: str) -> OntologySync:
        query = select(OntologySync).where(OntologySync.catalog == self.catalog, OntologySync.name == name)
        sync = self.session.scalar(query.with_for_update())
        if not sync:
            raise HTTPException(404, "Unknown sync")
        if self.session.get(GroupMember, sync.id) or sync.interval_seconds:
            raise HTTPException(409, "Batches require an independent unscheduled sync")
        return sync

    def submit(self, name: str, body: BatchWrite) -> BatchRead:
        sync = self._sync(name)
        payload = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode()
        if len(payload) > MAX_UPLOAD:
            raise HTTPException(413, "Change batch exceeds 32 MiB")
        digest = hashlib.sha256(payload).hexdigest()
        run = self.session.scalar(select(OntologySyncRun).where(OntologySyncRun.catalog == self.catalog, OntologySyncRun.request_id == body.batch_id))
        if run:
            batch = self.session.get(ChangeBatch, run.id)
            if not batch or run.sync_id != sync.id or run.digest != digest:
                raise HTTPException(409, "Batch ID already used for a different delivery")
            return _receipt(sync, batch, run, body.source_version)
        if not installed(self.installation, sync) or not sync.checkpoint or str(sync.checkpoint["snapshot_id"]) != body.base_snapshot_id:
            raise HTTPException(409, "Expected the installed sync's current baseline snapshot")
        version = self.session.scalar(
            select(SourceVersion)
            .where(SourceVersion.catalog == self.catalog, SourceVersion.table == sync.destination)
            .order_by(SourceVersion.version.desc())
            .limit(1)
        )
        if not version or version.version != body.source_version or version.table_uuid != sync.checkpoint["uuid"]:
            raise HTTPException(409, "Expected the current source version for this table")
        if version.update_mode == "snapshot":
            raise HTTPException(422, "Declare an append or changes source first")
        if (version.update_mode == "append" or version.correction_policy == "none") and any(event.op == "delete" for event in body.events):
            raise HTTPException(422, "The source does not accept deletions")
        active = select(OntologySyncRun.id).where(OntologySyncRun.sync_id == sync.id, OntologySyncRun.status.in_([Status.QUEUED, Status.RUNNING]))
        if self.session.scalar(active):
            raise HTTPException(409, "A delivery is already active")
        previous = checkpoint_batch(self.session, sync)
        if (previous.through_position if previous else 0) != body.after:
            raise HTTPException(409, "Batch must start at the committed cursor")
        run = self.session.scalar(
            insert(OntologySyncRun)
            .values(
                catalog=self.catalog,
                sync_id=sync.id,
                request_id=body.batch_id,
                status=Status.QUEUED,
                digest=digest,
                file_size=len(payload),
            )
            .on_conflict_do_nothing()
            .returning(OntologySyncRun)
        )
        if not run:
            raise HTTPException(409, "A delivery is active or the batch ID is in use")
        batch = ChangeBatch(
            run_id=run.id,
            sync_id=sync.id,
            definition_id=version.id,
            extraction_id=body.extraction_id,
            after_position=body.after,
            through_position=body.through,
            base_id=int(body.base_snapshot_id),
            event_count=len(body.events),
        )
        self.session.add(batch)
        if body.complete_through is not None:
            attach_coverage(self.session, sync, run.id, version.version, body.complete_through)
        store_file(self.installation, sync, digest, payload)
        result = _receipt(sync, batch, run, version.version)
        self.session.commit()
        return result

    def history(self, name: str, before: int | None, limit: int) -> BatchHistory:
        sync = self._sync(name)
        current = checkpoint_batch(self.session, sync)
        query = (
            select(ChangeBatch, OntologySyncRun, SourceVersion.version)
            .join(OntologySyncRun, OntologySyncRun.id == ChangeBatch.run_id)
            .join(SourceVersion, SourceVersion.id == ChangeBatch.definition_id)
            .where(ChangeBatch.sync_id == sync.id)
        )
        if before is not None:
            query = query.where(ChangeBatch.run_id < before)
        rows = self.session.execute(query.order_by(ChangeBatch.run_id.desc()).limit(limit))
        return BatchHistory(
            cursor=current.through_position if current else 0,
            checkpoint=SnapshotRead.to_snapshot_read(Snapshot.model_validate(sync.checkpoint)) if sync.checkpoint else None,
            batches=[_receipt(sync, *row) for row in rows],
        )


def get_batch_service(session: DbSession, installation: InstallationDep) -> BatchService:
    return BatchService(session, installation)


BatchServiceDep = Annotated[BatchService, Depends(get_batch_service), Inject(get_batch_service)]
