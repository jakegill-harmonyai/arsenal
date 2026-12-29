"""Register full refreshes, accept immutable files and queue idempotent sync runs."""

import hashlib
from datetime import datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ontology.connectors import DRIVERS, FileConnection, SourceError, describe
from src.lib.db.session import DbSession
from src.lib.installation import Installation, InstallationDep
from src.models.ontology.batches import ChangeBatch
from src.models.ontology.extraction import GroupMember
from src.models.ontology.model import OntologySync, OntologySyncRun
from src.models.ontology.population import ConnectionProfile
from src.models.ontology.registry import OntologyRunStatus
from src.models.ontology.sources import SourceVersion, SyncCoverage
from src.schemas.ontology.ingestion import ConnectionRead, ConnectorRead, ResourceRead, SyncRead, SyncRunRead, SyncWrite

from .batches import has_feed
from .delivery import attach_coverage, store_file
from .inventory import definition, installed, sync_inventory


class IngestionService:
    def __init__(self, session: Session, installation: Installation):
        self.session = session
        self.installation = installation
        self.catalog = installation.name

    def get_connectors(self) -> list[ConnectorRead]:
        return [
            *(ConnectorRead(name=name, delivery="pull") for name in DRIVERS),
            ConnectorRead(name="files", delivery="upload", formats=["csv", "xlsx", "parquet"]),
        ]

    def get_connections(self) -> list[ConnectionRead]:
        return [
            ConnectionRead(name=name, connector=config.connector, resources=list(config.resources))
            for name, config in self.installation.connections.items()
        ]

    def get_resources(self, name: str) -> list[ResourceRead]:
        config = self.installation.connections.get(name)
        if config is None:
            raise HTTPException(404, "Unknown connection")
        if isinstance(config, FileConnection):
            return [ResourceRead(name=key, **value.model_dump()) for key, value in config.resources.items()]
        try:
            return [ResourceRead(name=key, fields=describe(config, key)) for key in config.resources]
        except SourceError as error:
            raise HTTPException(409, str(error)) from None
        except Exception:  # noqa: BLE001 - drivers may include credentials in their diagnostics
            raise HTTPException(409, "Cannot inspect the approved SQL resources") from None

    def get_syncs(self) -> list[SyncRead]:
        return [
            SyncRead.from_sync(sync, run, installed(self.installation, sync), last_success, group, batch)
            for sync, run, last_success, group, batch in self.session.execute(
                sync_inventory(self.catalog).outerjoin(ChangeBatch, ChangeBatch.run_id == OntologySyncRun.id).add_columns(ChangeBatch)
            )
        ]

    def append_sync(self, body: SyncWrite) -> SyncRead:
        managed = self.session.get(ConnectionProfile, (self.catalog, body.connection), with_for_update=True)
        if managed and managed.version != self.installation.connection_versions.get(body.connection):
            raise HTTPException(409, "Resource changed. Reload the connection before creating the sync.")
        config = self.installation.connections.get(body.connection)
        if config is None or body.resource not in config.resources:
            raise HTTPException(404, "Unknown connection or resource")
        if isinstance(config, FileConnection) and body.interval_seconds is not None:
            raise HTTPException(422, "Files refresh on upload")
        if isinstance(config, FileConnection) and (body.cursor or body.since):
            raise HTTPException(422, "Only a SQL sync can select rows")
        if body.destination in self.installation.tables or self.installation.catalog.table_exists(body.destination):
            raise HTTPException(409, "Destination already exists")
        row = self.session.scalar(
            insert(OntologySync)
            .values(
                **body.model_dump(mode="json", exclude={"mode"}),
                catalog=self.catalog,
                owner=uuid4(),
                definition=definition(config, body.resource),
                next_due=func.now() if body.interval_seconds else None,
            )
            .on_conflict_do_nothing()
            .returning(OntologySync)
        )
        if row is None:
            raise HTTPException(409, "Sync name or destination already registered")
        result = SyncRead.from_sync(row)
        self.session.commit()
        return result

    def append_run(
        self,
        name: str,
        request_id: UUID,
        data: bytes | bytearray | None = None,
        filename: str | None = None,
        *,
        source_version: int | None = None,
        complete_through: datetime | None = None,
        reload: bool = False,
    ) -> SyncRunRead:
        sync = self.session.scalar(select(OntologySync).where(OntologySync.catalog == self.catalog, OntologySync.name == name).with_for_update())
        if sync is None:
            raise HTTPException(404, "Unknown sync")
        if has_feed(self.session, [sync.id]):
            raise HTTPException(409, "This sync accepts ordered batches. Use a separate sync for a new baseline")
        if self.session.get(GroupMember, sync.id):
            raise HTTPException(409, "Submit the complete extraction group")
        if not installed(self.installation, sync):
            raise HTTPException(409, "The installed resource changed")
        if (data is not None) != isinstance(self.installation.connections[sync.connection], FileConnection):
            raise HTTPException(422, "File syncs require an upload and SQL syncs require a run request")
        if reload and not sync.cursor:
            raise HTTPException(422, "Every run of this sync already reads all rows")
        if (source_version is None) != (complete_through is None):
            raise HTTPException(422, "Supply both source_version and complete_through")
        digest = hashlib.sha256(data).hexdigest() if data is not None else None
        # A display label only. Storage and retries are always keyed by the digest.
        label = (filename or "").replace("\\", "/").split("/")[-1].strip()
        run = self.session.scalar(
            insert(OntologySyncRun)
            .values(
                catalog=self.catalog,
                sync_id=sync.id,
                request_id=request_id,
                digest=digest,
                file_name=label if data is not None and label.isprintable() and label not in ("", ".", "..") else None,
                file_size=len(data) if data is not None else None,
                reload=reload,
                status=OntologyRunStatus.QUEUED,
            )
            .on_conflict_do_nothing()
            .returning(OntologySyncRun)
        )
        created = run is not None
        if run is None:
            run = self.session.scalar(
                select(OntologySyncRun).where(OntologySyncRun.catalog == self.catalog, OntologySyncRun.request_id == request_id)
            )
            if run is None:
                raise HTTPException(409, "A refresh is already active for this sync")
            if (run.sync_id, run.digest, run.reload) != (sync.id, digest, reload):
                raise HTTPException(409, "Request ID already used for a different refresh")
            prior = self.session.execute(
                select(SourceVersion.version, SyncCoverage.complete_through)
                .join(SyncCoverage, SyncCoverage.definition_id == SourceVersion.id)
                .where(SyncCoverage.sync_run_id == run.id)
            ).one_or_none()
            if (prior or (None, None)) != (source_version, complete_through):
                raise HTTPException(409, "Request ID already used with different coverage")
        elif complete_through is not None:
            attach_coverage(self.session, sync, run.id, source_version, complete_through)
        if created and data is not None:
            store_file(self.installation, sync, digest, data)
        result = SyncRunRead.from_run(run, name)
        self.session.commit()
        return result

    def get_runs(self, sync: str | None, before: int | None, limit: int) -> list[SyncRunRead]:
        query = (
            select(OntologySyncRun, OntologySync.name, ChangeBatch)
            .join(OntologySync, OntologySync.id == OntologySyncRun.sync_id)
            .outerjoin(ChangeBatch, ChangeBatch.run_id == OntologySyncRun.id)
            .where(OntologySyncRun.catalog == self.catalog)
        )
        if sync is not None:
            query = query.where(OntologySync.name == sync)
        if before is not None:
            query = query.where(OntologySyncRun.id < before)
        return [SyncRunRead.from_run(*row) for row in self.session.execute(query.order_by(OntologySyncRun.id.desc()).limit(limit))]

    def get_run(self, run_id: int) -> SyncRunRead:
        row = self.session.execute(
            select(OntologySyncRun, OntologySync.name, ChangeBatch)
            .join(OntologySync, OntologySync.id == OntologySyncRun.sync_id)
            .outerjoin(ChangeBatch, ChangeBatch.run_id == OntologySyncRun.id)
            .where(OntologySyncRun.catalog == self.catalog, OntologySyncRun.id == run_id)
        ).one_or_none()
        if not row:
            raise HTTPException(404, "Unknown sync run")
        return SyncRunRead.from_run(*row)


def get_ingestion_service(session: DbSession, installation: InstallationDep) -> IngestionService:
    return IngestionService(session, installation)


IngestionServiceDep = Annotated[IngestionService, Depends(get_ingestion_service)]
