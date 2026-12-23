'''Mappings can use only the inventory installed in this spoke.'''

from datetime import UTC, datetime
from functools import cached_property
from typing import Annotated

from fastapi import Depends, HTTPException
from fastmcp.dependencies import Depends as Inject
from pyiceberg.exceptions import NoSuchTableError

from ontology import model
from ontology.iceberg import fields, pin, projection, resolve, tables
from ontology.model import Binding, DuckDB, Snapshot, Spark
from src.lib.installation import Installation, InstallationDep
from src.schemas.ontology.catalog import LinkType, ObjectType, PipelineDefinition, RuntimeRead, SnapshotRead, SourcePreviewRead, SourceRead
from src.services.ontology.ingestion.inventory import managed_inputs, registered_sources


class CatalogService:
    '''Expose installed pipelines, runtimes and raw Iceberg tables.'''

    def __init__(self, installation: Installation):
        self.installation = installation

    # region Core - Catalog

    def get_pipelines(self) -> list[PipelineDefinition]:
        return [
            PipelineDefinition.from_model(definition, self.installation.runtimes)
            for definition in self.installation.pipeline_definitions.values()
            if definition.identifier not in self.installation.retired
        ]

    @cached_property
    def managed(self) -> dict[str, Snapshot]:
        return managed_inputs(self.installation)

    def get_sources(self) -> list[str]:
        return list(dict.fromkeys([*self.installation.tables, *self.managed]))

    def _pin(self, table: str) -> Snapshot:
        return self.managed.get(table) or pin(self.installation.catalog, table)

    def get_object_types(self) -> dict[str, ObjectType]:
        return self.installation.types

    def get_link_types(self) -> list[LinkType]:
        return self.installation.links

    def get_runtimes(self) -> list[RuntimeRead]:
        '''Operators can distinguish installed runtimes from configured ones.'''
        return [
            RuntimeRead(name=name, engine=config.engine, configured=self.installation.is_runtime_configured(config))
            for name, config in self.installation.runtimes.installed.items()
        ]

    def get_pipeline_definition(self, pipeline: str) -> model.PipelineDefinition:
        definition = self.installation.pipeline_definitions.get(pipeline)
        if definition is None:
            raise HTTPException(404, "Unknown pipeline")
        return definition

    def get_runtime(self, name: str, pipeline: model.PipelineDefinition) -> DuckDB | Spark:
        '''The selected runtime must be configured and supported by the pipeline.'''
        try:
            config = self.installation.runtimes.resolve(name, pipeline)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        if not self.installation.is_runtime_configured(config):
            raise HTTPException(409, "Runtime is not configured")
        return config

    def get_source(self, table: str, preview_limit: int | None = None) -> SourceRead:
        '''Read metadata and optional sample rows from a single registered Iceberg snapshot.'''
        if table not in self.get_sources():
            raise HTTPException(404, "Unknown source")
        catalog = self.installation.catalog
        try:
            snapshot = self._pin(table)
            source = resolve(catalog, snapshot)
            committed = source.snapshot_by_id(snapshot.snapshot_id).timestamp_ms
            result = SourceRead(
                snapshot=SnapshotRead.to_snapshot_read(snapshot),
                fields=fields(source, snapshot),
                committed_at=datetime.fromtimestamp(committed / 1000, UTC),
            )
            if preview_limit is not None:
                sample = source.scan(snapshot_id=snapshot.snapshot_id, limit=preview_limit + 1).to_arrow()
                result.preview = SourcePreviewRead(rows=sample.slice(0, preview_limit).to_pylist(), truncated=sample.num_rows > preview_limit)
            return result
        except (NoSuchTableError, ValueError, FileNotFoundError) as error:
            raise HTTPException(409, "Source snapshot unavailable") from error

    def refuse_uninstalled_binding(self, binding: Binding, definition: model.PipelineDefinition, *, replay: bool = False) -> None:
        '''A saved binding must still match its installed pipeline definition and approved sources.'''
        if self.get_pipeline_definition(binding.pipeline) != definition:
            raise HTTPException(409, "The installed pipeline definition changed. Install a new version and register a new binding")
        available = registered_sources(self.installation) if replay else set(self.get_sources())
        if set(tables(binding)) - available:
            raise HTTPException(422, "Every source and lookup must be registered in this installation")

    def get_inputs(self, binding: Binding, definition: model.PipelineDefinition) -> dict[str, Snapshot]:
        inputs, _ = self.get_input_projection(binding, definition)
        return inputs

    def get_input_projection(self, binding: Binding, definition: model.PipelineDefinition) -> tuple[dict[str, Snapshot], dict[str, list[str]]]:
        '''Validate every referenced column against the snapshots selected for this run.'''
        self.refuse_uninstalled_binding(binding, definition)
        try:
            binding.check(definition)
            inputs = {name: self._pin(name) for name in tables(binding)}
            columns = projection(self.installation.catalog, definition, binding, inputs)
        except NoSuchTableError as error:
            raise HTTPException(409, "Registered source table unavailable") from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return inputs, columns

    # endregion


def get_catalog_service(installation: InstallationDep) -> CatalogService:
    return CatalogService(installation)


CatalogServiceDep = Annotated[CatalogService, Depends(get_catalog_service), Inject(get_catalog_service)]
