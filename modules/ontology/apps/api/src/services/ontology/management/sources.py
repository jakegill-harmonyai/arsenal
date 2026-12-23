"""Manage declarations only for registered raw tables, including managed sync checkpoints."""

from typing import Annotated

from fastapi import Depends, HTTPException
from fastmcp.dependencies import Depends as Inject
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.lib.db.session import DbSession
from src.models.ontology.model import OntologySync
from src.models.ontology.sources import SourceCoverage, SourceVersion
from src.schemas.ontology.catalog import SourceRead
from src.schemas.ontology.sources import CoverageRead, CoverageWrite, SourceDefinition, SourceVersionRead, SourceWrite
from src.services.ontology.catalog.service import CatalogService, CatalogServiceDep
from src.services.ontology.ingestion.batches import has_feed


class SourceService:
    def __init__(self, session: Session, catalog: CatalogService):
        self.session = session
        self.catalog = catalog
        self.name = catalog.installation.name

    def list_versions(self) -> list[SourceVersionRead]:
        latest = (
            select(SourceVersion)
            .where(SourceVersion.catalog == self.name)
            .distinct(SourceVersion.table)
            .order_by(SourceVersion.table, SourceVersion.version.desc())
        )
        return [SourceVersionRead.model_validate(row, from_attributes=True) for row in self.session.scalars(latest)]

    def read_version(self, table: str, version: int | None) -> SourceVersionRead:
        return SourceVersionRead.model_validate(self.version(table, version), from_attributes=True)

    def version(self, table: str, version: int | None = None) -> SourceVersion:
        query = select(SourceVersion).where(SourceVersion.catalog == self.name, SourceVersion.table == table)
        if version is not None:
            query = query.where(SourceVersion.version == version)
        row = self.session.scalar(query.order_by(SourceVersion.version.desc()).limit(1))
        if row is None:
            raise HTTPException(404, "Unknown source definition")
        return row

    @staticmethod
    def _validate(source: SourceRead, definition: SourceDefinition):
        try:
            definition.check_fields(source.fields)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    def save(self, table: str, body: SourceWrite) -> SourceVersionRead:
        source = self.catalog.get_source(table)
        if source.snapshot.uuid != body.table_uuid:
            raise HTTPException(409, "The source table was replaced")
        self._validate(source, body)
        sync = self.session.scalar(select(OntologySync).where(OntologySync.catalog == self.name, OntologySync.destination == table).with_for_update())
        if sync and has_feed(self.session, [sync.id]):
            current = self.version(table)
            if any(getattr(current, attr) != getattr(body, attr) for attr in ("table_uuid", "natural_key", "update_mode", "correction_policy")):
                raise HTTPException(409, "Changing feed identity or correction rules requires a new baseline")
        latest = self.session.scalar(select(func.max(SourceVersion.version)).where(SourceVersion.catalog == self.name, SourceVersion.table == table))
        if body.expected_version != (latest or 0):
            raise HTTPException(409, "Source version changed")
        # The unique version also excludes competing first writes and concurrent replacements.
        row = self.session.scalar(
            insert(SourceVersion)
            .values(catalog=self.name, table=table, version=body.expected_version + 1, **body.model_dump(exclude={"expected_version"}))
            .on_conflict_do_nothing()
            .returning(SourceVersion)
        )
        if row is None:
            raise HTTPException(409, "Source version changed")
        result = SourceVersionRead.model_validate(row, from_attributes=True)
        self.session.commit()
        return result

    def current_coverage(self, table: str) -> CoverageRead:
        snapshot = self.catalog.get_source(table).snapshot
        definition = self.version(table)
        row = self.session.get(SourceCoverage, (definition.id, int(snapshot.snapshot_id)))
        if row is None or snapshot.uuid != definition.table_uuid:
            raise HTTPException(404, "No coverage declared for this version and snapshot")
        return CoverageRead(
            table=table,
            table_uuid=snapshot.uuid,
            snapshot_id=snapshot.snapshot_id,
            version=definition.version,
            complete_through=row.complete_through,
            recorded_at=row.recorded_at,
        )

    def declare(self, table: str, body: CoverageWrite) -> CoverageRead:
        source = self.catalog.get_source(table)
        if (body.table_uuid, body.snapshot_id) != (source.snapshot.uuid, source.snapshot.snapshot_id):
            raise HTTPException(409, "Expected the registered source snapshot")
        definition = self.version(table)
        if definition.version != body.version or definition.table_uuid != body.table_uuid:
            raise HTTPException(409, "Source version changed")
        self._validate(source, SourceVersionRead.model_validate(definition, from_attributes=True))
        if body.complete_through > min(source.committed_at, self.session.scalar(select(func.now()))):
            raise HTTPException(422, "Coverage cannot extend beyond the snapshot commit or the current time")
        snapshot = int(body.snapshot_id)
        self.session.execute(
            insert(SourceCoverage)
            .values(definition_id=definition.id, snapshot_id=snapshot, complete_through=body.complete_through)
            .on_conflict_do_nothing()
        )
        row = self.session.get(SourceCoverage, (definition.id, snapshot))
        if row.complete_through != body.complete_through:
            raise HTTPException(409, "Coverage already declared for this version and snapshot")
        result = CoverageRead(table=table, recorded_at=row.recorded_at, **body.model_dump())
        self.session.commit()
        return result


def get_source_service(session: DbSession, catalog: CatalogServiceDep) -> SourceService:
    return SourceService(session, catalog)


SourceServiceDep = Annotated[SourceService, Depends(get_source_service), Inject(get_source_service)]
