"""Rebuild the typed graph from immutable rows and verify its compiler before serving it."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ontology.relational import LOCAL_SQL, render
from src.models.ontology.population import PipelineEdge, PipelineField, PipelineNode, PipelineVersion
from src.models.ontology.values import PipelineUnits
from src.schemas.ontology.pipeline import PipelineSpec
from src.services.ontology.ingestion.profiles import with_connections
from src.services.ontology.management.resolve import digest
from src.services.ontology.management.values import load_units

from .compiler import COMPILER, Compiled, analyze

LEGACY_COMPILER = "duckdb-v1"


def fingerprint(definition, compiler=COMPILER):
    return digest([compiler, definition.model_dump(mode="json")])


def save_graph(session: Session, row: PipelineVersion, spec: PipelineSpec, output):
    for index, (name, relation) in enumerate(spec.inputs.items()):
        settings = relation.model_dump(exclude={"fields", "key", "nullable"})
        session.add(PipelineNode(pipeline=row.id, name=name, operation="input", position=index, settings=settings))
    for index, step in enumerate(spec.steps):
        settings = step.model_dump(exclude={"id", "operation", "input", "right"})
        session.add(PipelineNode(pipeline=row.id, name=step.id, operation=step.operation, position=index, settings=settings))
    session.flush()
    for step in spec.steps:
        for role in ("input", "right"):
            if source := getattr(step, role, None):
                session.add(PipelineEdge(pipeline=row.id, node=step.id, role=role, source=source))
    for name, relation in {**spec.inputs, row.output_step: output}.items():
        for index, (field, kind) in enumerate(relation.fields.items()):
            session.add(
                PipelineField(
                    pipeline=row.id,
                    node=name,
                    name=field,
                    kind=kind,
                    position=index,
                    nullable=field in relation.nullable,
                    key_order=relation.key.index(field) if field in relation.key else None,
                )
            )


def read_graph(session: Session, row: PipelineVersion) -> PipelineSpec:
    nodes = session.scalars(select(PipelineNode).where(PipelineNode.pipeline == row.id).order_by(PipelineNode.position))
    inputs, steps = {}, {}
    for node in nodes:
        if node.operation == "input":
            inputs[node.name] = dict(**node.settings, fields={}, nullable=[], key=[])
        else:
            steps[node.name] = dict(**node.settings, id=node.name, operation=node.operation)
    for edge in session.scalars(select(PipelineEdge).where(PipelineEdge.pipeline == row.id)):
        steps[edge.node][edge.role] = edge.source
    output = {"step": row.output_step, "key": []}
    keys = {name: [] for name in (*inputs, row.output_step)}
    for field in session.scalars(select(PipelineField).where(PipelineField.pipeline == row.id).order_by(PipelineField.position)):
        if field.key_order is not None:
            keys[field.node].append((field.key_order, field.name))
        if field.node in inputs:
            inputs[field.node]["fields"][field.name] = field.kind
            if field.nullable:
                inputs[field.node]["nullable"].append(field.name)
    for name, members in keys.items():
        target = inputs.get(name, output)
        target["key"] = [field for _, field in sorted(members)]
    return PipelineSpec(name=row.name, inputs=inputs, steps=list(steps.values()), output=output)


def compile_stored(session: Session, row: PipelineVersion, spec: PipelineSpec) -> Compiled:
    registry = None
    if any(rel.units for rel in spec.inputs.values()):
        pin = session.get(PipelineUnits, row.id)
        if pin is None:
            raise ValueError(f"Missing unit registry for {row.identifier}")
        registry = load_units(session, pin.revision)
    return analyze(spec, row.version, registry)


def require_active(session: Session, catalog: str, definition):
    """Recheck after acquiring a shared model lock to serialize against retirement."""
    retired = session.scalar(
        select(PipelineVersion.retired).where(
            PipelineVersion.catalog == catalog, PipelineVersion.name == definition.name, PipelineVersion.version == definition.version
        )
    )
    if retired:
        raise HTTPException(409, "Pipeline is retired")


def with_pipelines(session: Session, inventory):
    view = with_connections(session, inventory)
    view.pipeline_definitions = inventory.pipeline_definitions.copy()
    view.retired = set()
    view.managed = set()
    for row in session.scalars(select(PipelineVersion).where(PipelineVersion.catalog == inventory.name).order_by(PipelineVersion.id)):
        name = row.identifier
        if name in view.pipeline_definitions:
            raise ValueError(f"Conflicting pipeline {name}")
        cache_key = (row.catalog, name, row.compiler, row.fingerprint)
        if row.compiler not in (COMPILER, LEGACY_COMPILER):
            raise ValueError(f"Missing compiler for {name}")
        definition = inventory.managed_cache.get(cache_key)
        if definition is None:
            definition = compile_stored(session, row, read_graph(session, row)).definition
            if row.compiler == LEGACY_COMPILER:
                # Reconstruct the original bytes for immutable bindings, model fingerprints and replay.
                sql = render(definition.query, definition.inputs, LOCAL_SQL, legacy=True)
                definition = definition.model_copy(update={"query": sql, "engines": ["duckdb"]})
            if fingerprint(definition, row.compiler) != row.fingerprint:
                raise ValueError(f"Pipeline fingerprint mismatch for {name}")
            inventory.managed_cache[cache_key] = definition
        view.managed.add(name)
        view.pipeline_definitions[name] = definition
        if row.retired:
            view.retired.add(name)
    return view
