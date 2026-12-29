'''Read validated snapshots and navigate installed object relationships.'''

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import Depends, HTTPException
from pyiceberg.exceptions import NoSuchTableError
from sqlalchemy import Select, select
from sqlalchemy.orm import Session, contains_eager

from ontology.iceberg import resolve
from ontology.model import PipelineDefinition, Snapshot
from src.lib.db.pagination import Page, decode_cursor, encode_cursor
from src.lib.db.session import DbSession, release_db_connection
from src.models.ontology.model import OntologyBinding, OntologyRun
from src.models.ontology.registry import OntologyRunStatus
from src.schemas.ontology.publication import ChartQuery, DatasetRead, PublicationBatch, PublicationExtract, PublicationQuery
from src.schemas.ontology.run import ObjectRead, ObjectReferenceRead, RowsRead, RunDetailRead
from src.services.ontology.catalog.service import CatalogService, CatalogServiceDep
from src.services.ontology.publication.pins import current_pins, published
from src.services.ontology.publication.reader import PublicationReader
from src.services.ontology.run.sources import run_detail


class PublicationService:
    """Read current selections and immutable publication history."""

    def __init__(self, db_session: Session, catalog: CatalogService):
        self.db_session = db_session
        self.catalog = catalog

    # region Core - Publications

    def get_current_runs(self, pipelines: set[str] | None = None) -> list[OntologyRun]:
        """Use the same successful refreshes for planning and published reads."""
        query = self._publications().distinct(OntologyBinding.pipeline).order_by(OntologyBinding.pipeline, OntologyRun.id.desc())
        if pipelines is not None:
            query = query.where(OntologyBinding.pipeline.in_(pipelines))
        return list(self.db_session.scalars(query))

    def get_datasets(self, pipelines: set[str] | None = None) -> list[DatasetRead]:
        '''Only successful published refreshes appear in the product catalog.'''
        return self.describe_runs(self.get_current_runs(pipelines))

    @staticmethod
    def describe_runs(runs: list[OntologyRun]) -> list[DatasetRead]:
        datasets = []
        for run in runs:
            pipeline_definition = PipelineDefinition.model_validate(run.binding.pipeline_definition)
            datasets.append(
                DatasetRead(
                    pipeline=pipeline_definition.identifier,
                    run_id=run.id,
                    binding_id=run.binding_id,
                    snapshot_id=str(Snapshot.model_validate(run.output).snapshot_id),
                    finished_at=run.finished_at,
                    interface=pipeline_definition.interface,
                    output=pipeline_definition.output,
                    measures=pipeline_definition.measures,
                    relationships=pipeline_definition.relationships,
                )
            )
        return datasets

    def get_publication(self, pipeline: str) -> RunDetailRead:
        run = self._query_publication(pipeline)
        return run_detail(self.db_session, run)

    def get_publication_rows(self, pipeline: str, body: PublicationQuery, *, expected: DatasetRead | None = None, columns: dict[str, str] | None = None) -> RowsRead:
        with self._reader(self._query_publication(pipeline, body.run_id, expected), columns) as reader:
            return reader.query(body)

    def query_batch(self, pipeline: str, body: PublicationBatch, *, expected: DatasetRead | None = None, columns: dict[str, str] | None = None) -> dict[str, RowsRead]:
        '''Resolve the publication once so a concurrent refresh cannot split a dashboard.'''
        with self._reader(self._query_publication(pipeline, body.run_id, expected), columns) as reader:
            return {name: reader.query(query) for name, query in body.queries.items()}

    def extract(self, pipeline: str, body: PublicationExtract, *, expected: DatasetRead | None = None, columns: dict[str, str] | None = None) -> tuple[int, int, memoryview]:
        with self._reader(self._query_publication(pipeline, body.run_id, expected), columns) as reader:
            return reader.run_id, reader.snapshot.snapshot_id, reader.extract(body)

    def get_run_rows(self, run_id: int, limit: int) -> RowsRead:
        '''Successful validation and replay results remain available by run ID.'''
        run = self._query_run(run_id)
        if run.status != OntologyRunStatus.SUCCEEDED:
            raise HTTPException(409, "Run has no validated output")
        with self._reader(run) as reader:
            return reader.query(ChartQuery(limit=limit))

    def get_object(self, object_type: str, ref: str) -> ObjectRead:
        '''Resolve references within the installed object type.'''
        definition = self.catalog.installation.types.get(object_type)
        if definition is None:
            raise HTTPException(404, "Unknown object type")
        pipeline = definition.pipeline
        run = self._query_publication(pipeline)
        pipeline_definition = PipelineDefinition.model_validate(run.binding.pipeline_definition)
        if pipeline_definition != self.catalog.get_pipeline_definition(pipeline):
            raise HTTPException(409, "Current publication uses a different pipeline definition")
        key = pipeline_definition.output.key[0]
        with self._reader(run) as reader:
            result = reader.query(ChartQuery(equals={key: ref}, limit=1))
        if not result.rows:
            raise HTTPException(404, "Unknown object")
        return self._object(object_type, result.run_id, pipeline_definition, result.rows[0])

    def _object(self, object_type: str, run_id: int, pipeline_definition: PipelineDefinition, properties: dict) -> ObjectRead:
        installation = self.catalog.installation
        definition = installation.types[object_type]
        if projection := installation.projections.get(object_type):
            values = {name: properties[column] for name, column in projection.columns.items()}
            return ObjectRead(
                object_type=object_type,
                interface=projection.interface,
                interfaces=definition.interfaces,
                run_id=run_id,
                ref=values.pop("ref"),
                label=values.pop("label"),
                properties=values,
                relationships={
                    link.forward: ObjectReferenceRead(object_type=link.target, ref=properties[link.target_field])
                    for link in installation.links
                    if link.source == object_type and link.backing == "foreign_key"
                },
            )
        relationships = {
            name: ObjectReferenceRead(object_type=definition.targets[name], ref=properties[link.field])
            for name, link in pipeline_definition.relationships.items()
        }
        return ObjectRead(
            relationships=relationships,
            run_id=run_id,
            object_type=object_type,
            interface=pipeline_definition.interface,
            interfaces=definition.interfaces,
            ref=properties.pop("ref"),
            label=properties.pop("label"),
            properties=properties,
        )

    def get_linked_objects(self, object_type: str, ref: str, role: str, limit: int, cursor: str | None) -> Page[ObjectRead]:
        '''Resolve all publications together and reject stale cursors.'''
        installation = self.catalog.installation
        for link in installation.links:
            if (object_type, role) == (link.source, link.forward):
                target, field, other = link.target, link.source_field, link.target_field
                break
            if (object_type, role) == (link.target, link.reverse):
                target, field, other = link.source, link.target_field, link.source_field
                break
        else:
            raise HTTPException(404, "Unknown link role")

        origin = installation.types[object_type].pipeline
        destination = installation.types[target].pipeline
        pins = current_pins(self.db_session, installation, {origin, link.pipeline, destination})
        release_db_connection(self.db_session)
        versions = {name: pin.run_id for name, pin in pins.items()}
        fingerprint = json.dumps([installation.name, object_type, ref, role, link.model_dump(), versions], sort_keys=True)
        after = None
        if cursor is not None:
            after = decode_cursor(cursor, fingerprint).get("after")
            if not isinstance(after, str):
                raise HTTPException(400, "Invalid link cursor")
        try:
            readers = {
                name: PublicationReader(pin.run_id, pin.definition, pin.snapshot, resolve(installation.catalog, pin.snapshot))
                for name, pin in pins.items()
            }
            key = readers[origin].definition.output.key[0]
            if not readers[origin].query(ChartQuery(fields=[key], equals={key: ref}, limit=1)).rows:
                raise HTTPException(404, "Unknown object")
            refs = readers[link.pipeline].linked_refs(field, ref, other, after, limit + 1)
            reader = readers[destination]
            rows = reader.objects(refs[:limit], reader.definition.output.key[0])
        except (NoSuchTableError, ValueError, FileNotFoundError) as error:
            raise HTTPException(409, "Linked publication unavailable") from error
        next_cursor = encode_cursor({"after": refs[limit - 1]}, fingerprint) if len(refs) > limit else None
        return Page(
            items=[self._object(target, reader.run_id, reader.definition, row) for row in rows],
            has_more=next_cursor is not None,
            next_cursor=next_cursor,
        )

    def get_related_object(self, object_type: str, ref: str, relationship: str) -> ObjectRead:
        '''Follow the configured target type within this installation.'''
        source = self.get_object(object_type, ref)
        target = source.relationships.get(relationship)
        if target is None:
            raise HTTPException(404, "Unknown relationship")
        return self.get_object(target.object_type, target.ref)

    @contextmanager
    def _reader(self, run: OntologyRun, columns: dict[str, str] | None = None) -> Iterator[PublicationReader]:
        '''Release the metadata connection before resolving any Iceberg files.'''
        pipeline_definition = PipelineDefinition.model_validate(run.binding.pipeline_definition)
        snapshot = Snapshot.model_validate(run.output)
        run_id = run.id
        release_db_connection(self.db_session)
        try:
            table = resolve(self.catalog.installation.catalog, snapshot)
            yield PublicationReader(run_id, pipeline_definition, snapshot, table, columns)
        except (NoSuchTableError, ValueError, FileNotFoundError) as error:
            raise HTTPException(409, "Published snapshot unavailable") from error

    # endregion

    # region Helper - Queries

    def _publications(self, *, historical: bool = False) -> Select[tuple[OntologyRun]]:
        return (
            select(OntologyRun)
            .join(OntologyRun.binding)
            .options(contains_eager(OntologyRun.binding))
            .where(
                OntologyRun.catalog == self.catalog.installation.name,
                OntologyRun.status == OntologyRunStatus.SUCCEEDED,
                published(self.catalog.installation.model_revision, historical=historical),
            )
        )

    def _query_publication(self, pipeline: str, run_id: int | None = None, expected: DatasetRead | None = None) -> OntologyRun:
        '''A pin always belongs to the requested catalog and pipeline. Never substitute a newer result.'''
        query = self._publications(historical=run_id is not None or expected is not None).where(OntologyBinding.pipeline == pipeline)
        if expected is not None and run_id is None:
            run_id = expected.run_id
        if run_id is not None:
            query = query.where(OntologyRun.id == run_id)
        run = self.db_session.scalar(query.order_by(OntologyRun.id.desc()).limit(1))
        if run is None:
            raise HTTPException(404, "No published result")
        if expected is not None and run.id != expected.run_id:
            definition = PipelineDefinition.model_validate(run.binding.pipeline_definition)
            schema = {"interface", "output", "measures", "relationships"}
            if definition.model_dump(include=schema) != expected.model_dump(include=schema):
                raise HTTPException(404, "Publication version unavailable")
        return run

    def _query_run(self, run_id: int) -> OntologyRun:
        '''Historical results retain the binding used to produce them.'''
        run = self.db_session.scalar(
            select(OntologyRun)
            .join(OntologyRun.binding)
            .options(contains_eager(OntologyRun.binding))
            .where(OntologyRun.catalog == self.catalog.installation.name, OntologyRun.id == run_id)
        )
        if run is None:
            raise HTTPException(404, "Unknown run")
        return run

    # endregion


def get_publication_service(db_session: DbSession, catalog: CatalogServiceDep) -> PublicationService:
    return PublicationService(db_session, catalog)


PublicationServiceDep = Annotated[PublicationService, Depends(get_publication_service)]
