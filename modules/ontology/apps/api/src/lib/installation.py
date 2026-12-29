'''The installation defines one inventory of pipeline definitions, object types, sources and runtimes.'''

import os
from importlib.util import find_spec
from pathlib import Path
from typing import Annotated

import yaml
from fastapi import Depends, Request
from sqlalchemy.orm import Session

from ontology.iceberg import open_catalog, tables
from ontology.model import PUBLISHED, Binding, PipelineDefinition, Runtime, Runtimes, Spark
from src.lib.db.session import get_engine
from src.schemas.ontology.catalog import LinkBinding, LinkType, ObjectType, OntologySeed, Registry
from src.services.ontology.management.store import installed
from src.services.ontology.pipeline.compiler import refuse_invalid_plan


class Installation:
    '''The API and worker load the same trusted inventory at startup.'''

    def __init__(self, *, seed: bool = True):
        '''Each pipeline version must identify exactly one installed pipeline definition.'''
        path = Path(os.getenv("ONTOLOGY_REGISTRY", "examples/registry.yaml"))
        config = yaml.safe_load(path.read_text())
        self._seed = {key: config.pop(key) for key in ("types", "links") if key in config}
        registry = Registry.model_validate(config)
        self.tables = registry.tables
        self.connection_versions = {}
        self.connections = registry.connections
        self.sql_profiles = registry.sql_profiles
        if self.connections.keys() & self.sql_profiles.keys():
            raise ValueError("Profile and connection names must be distinct")
        self.types: dict[str, ObjectType] = {}
        self.links: list[LinkType] = []
        self.model_revision: int | None = None
        self.compiled = None
        self.managed_cache = {}
        self.managed = set()
        self.retired = set()
        self.projections = {}
        self.selected_bindings = {}
        self.runtimes = Runtimes.load(path.parent / registry.runtimes)
        self.models = registry.models
        self.pipeline_definitions: dict[str, PipelineDefinition] = {}
        for filename in self._definition_files(path.parent, registry.pipeline_definitions):
            pipeline_definition = PipelineDefinition.load(filename)
            if pipeline_definition.identifier in self.pipeline_definitions:
                raise ValueError(f"Duplicate pipeline {pipeline_definition.identifier}")
            refuse_invalid_plan(pipeline_definition)
            self.pipeline_definitions[pipeline_definition.identifier] = pipeline_definition
        if seed:
            self.load_seed()
        self.name = os.getenv("ONTOLOGY_CATALOG", "local")
        home = Path(os.getenv("ONTOLOGY_HOME", ".ontology"))
        if self.name == "local":
            home.mkdir(parents=True, exist_ok=True)
        self.uploads = home / "uploads"
        self.catalog = open_catalog(home, self.name)

    @staticmethod
    def _definition_files(folder: Path, entries: list[str]) -> list[Path]:
        """An entry with a wildcard selects every definition that an image installed in that folder."""
        return [file for entry in entries for file in (sorted(folder.glob(entry)) if "*" in entry else [folder / entry])]

    def load_seed(self) -> None:
        """Legacy declarations seed the first revision only."""
        registry = OntologySeed.model_validate(self._seed)
        self.types = registry.types
        for name, definition in self.types.items():
            if definition.interfaces:
                raise ValueError(f"{name} takes its first interface from its pipeline. Add others with a management change.")
            pipeline_definition = self.pipeline_definitions.get(definition.pipeline)
            definition.interfaces = [pipeline_definition.interface] if pipeline_definition and pipeline_definition.interface else []
        self._refuse_invalid_types()
        self.links = self._resolve_links(registry.links)

    def _refuse_invalid_types(self) -> None:
        '''Every relationship must target a local type with the required interface.'''
        for name, definition in self.types.items():
            pipeline_definition = self.pipeline_definitions.get(definition.pipeline)
            if name in self.projections:
                continue
            if not pipeline_definition or not pipeline_definition.interface:
                raise ValueError(f"Missing object interface for {name}")
            if definition.targets.keys() != pipeline_definition.relationships.keys():
                raise ValueError(f"Bind every relationship for {name}")
            if definition.inverses.keys() - definition.targets.keys():
                raise ValueError(f"Unknown inverse relationship for {name}")
            for role, target in definition.targets.items():
                target_type = self.types.get(target)
                if not target_type or pipeline_definition.relationships[role].interface not in target_type.interfaces:
                    raise ValueError(f"Incompatible target for {name}.{role}")

    def _resolve_links(self, bindings: dict[str, LinkBinding]) -> list[LinkType]:
        '''Expose stored references and published pairs through one catalog.'''
        links = []
        for source, definition in self.types.items():
            pipeline_definition = self.pipeline_definitions[definition.pipeline]
            if source in self.projections:
                continue
            for role, target in definition.targets.items():
                field = pipeline_definition.relationships[role].field
                links.append(
                    LinkType(
                        name=f"{source}.{role}",
                        source=source,
                        target=target,
                        forward=role,
                        reverse=definition.inverses.get(role, f"inverse_{source.lower()}_{role}"),
                        pipeline=definition.pipeline,
                        source_field="ref",
                        target_field=field,
                        backing="foreign_key",
                        cardinality="one_to_one" if field == "ref" else "many_to_one",
                    )
                )
        pipelines = set()
        for name, binding in bindings.items():
            pipeline_definition = self.pipeline_definitions.get(binding.pipeline)
            if not name.isidentifier() or name in self.types:
                raise ValueError(f"Invalid or conflicting link type name {name}")
            if binding.source not in self.types or binding.target not in self.types:
                raise ValueError(f"Unknown endpoint for link {name}")
            if not pipeline_definition or pipeline_definition.interface or binding.pipeline in pipelines:
                raise ValueError(f"Expected a dedicated pair pipeline for {name}")
            pipelines.add(binding.pipeline)
            fields = {binding.source_field, binding.target_field}
            output = pipeline_definition.output
            if len(fields) != 2 or fields != set(output.key) or output.fields != dict.fromkeys(fields, "string"):
                raise ValueError(f"Link {name} requires two distinct string references as its composite key")
            links.append(LinkType(name=name, **binding.model_dump(), backing="join_table", cardinality="many_to_many"))
        roles = set()
        for link in links:
            for endpoint in [(link.source, link.forward), (link.target, link.reverse)]:
                if endpoint in roles:
                    raise ValueError(f"Duplicate link role {endpoint[0]}.{endpoint[1]}")
                roles.add(endpoint)
        return links

    def link_endpoints(self, pipeline: str) -> dict[str, str]:
        '''Return the endpoint publication required by each column of a pair output.'''
        for link in self.links:
            if link.backing == "join_table" and link.pipeline == pipeline:
                return {
                    link.source_field: self.types[link.source].pipeline,
                    link.target_field: self.types[link.target].pipeline,
                }
        endpoints = {}
        for link in self.links:
            if link.pipeline == pipeline and link.source in self.projections:
                target = self.types[link.target].pipeline
                if endpoints.setdefault(link.target_field, target) != target:
                    raise ValueError(f"Conflicting targets for {link.target_field}")
        return endpoints

    def link_input_keys(self, pipeline: str) -> dict[str, str]:
        '''Keep endpoint pins distinct from raw table names and detect changes to either endpoint.'''
        return {field: f"link:{field}:{target}" for field, target in self.link_endpoints(pipeline).items()}

    def producer(self, table: str) -> str | None:
        '''A published table belongs to the newest installed version of the pipeline it is named after.'''
        name = table.removeprefix(PUBLISHED)
        versions = [item for item in self.pipeline_definitions.values() if item.name == name and item.identifier not in self.retired]
        return max(versions, key=lambda item: item.version).identifier if versions else None

    def upstream(self, binding: Binding) -> dict[str, str]:
        '''Every publication this binding reads, and the pipeline that must publish it first. A previous result is not one of them.'''
        endpoints = self.link_endpoints(binding.pipeline)
        parents = {key: endpoints[field] for field, key in self.link_input_keys(binding.pipeline).items()}
        for table in tables(binding):
            if table.startswith(PUBLISHED) and table != binding.previous and (parent := self.producer(table)):
                parents[table] = parent
        return parents

    @staticmethod
    def is_runtime_configured(config: Runtime) -> bool:
        '''Spark requires both a client and an endpoint setting. Only a worker that can start containers claims a run in an image.'''
        return not isinstance(config, Spark) or bool(os.getenv(config.endpoint_env) and find_spec("pyspark"))


def get_installation(request: Request) -> Installation:
    with Session(get_engine()) as session:
        return installed(session, request.app.state.installation)


InstallationDep = Annotated[Installation, Depends(get_installation)]
