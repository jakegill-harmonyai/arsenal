"""Persist immutable selections in dependency order. All writes belong to the caller's transaction."""

from copy import copy
from typing import TYPE_CHECKING

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from src.models.ontology.management import (
    ActiveRevision,
    Endpoint,
    InterfaceProperty,
    InterfaceRole,
    InterfaceRow,
    LinkOutput,
    LinkRow,
    ObjectInterface,
    ObjectOutput,
    ObjectProperty,
    ObjectRow,
    Revision,
)
from src.models.ontology.population import FieldAssignment, OutputBinding
from src.models.ontology.values import InterfaceValueType, ObjectValueType
from src.schemas.ontology.management import Definition, pipeline_of
from src.services.ontology.management.resolve import fingerprints, import_registry, resolve
from src.services.ontology.management.values import read_values, write_values
from src.services.ontology.pipeline.catalog import with_pipelines

if TYPE_CHECKING:
    from src.lib.installation import Installation


def write_revision(session: Session, installation: "Installation", model: Definition, parent: int | None, author: str, summary: str) -> Revision:
    revision = Revision(catalog=installation.name, parent_id=parent, author=author, summary=summary)
    session.add(revision)
    session.flush()
    hashes = fingerprints(installation, model)

    def write(table, rows):
        records = [dict(revision=revision.id, **row) for row in rows]
        if records:
            session.execute(insert(table), records)

    write_values(write, model)
    write(InterfaceRow, ({"name": k} for k in model.interfaces))
    write(InterfaceRole, ({"owner": k, "name": role, "target": v} for k, i in model.interfaces.items() for role, v in i.roles.items()))
    write(
        ObjectRow,
        (
            dict(name=k, implements=next(iter(o.interfaces), None), **o.model_dump(exclude={"properties", "implements"}))
            for k, o in model.objects.items()
        ),
    )
    write(ObjectInterface, ({"owner": k, "name": name} for k, o in model.objects.items() for name in o.interfaces[1:]))
    for table, references, owners in ((InterfaceProperty, InterfaceValueType, model.interfaces), (ObjectProperty, ObjectValueType, model.objects)):
        write(
            table, (dict(owner=k, name=field, **p.model_dump(exclude={"value_type"})) for k, o in owners.items() for field, p in o.properties.items())
        )
        write(
            references,
            ({"owner": k, "name": field, "value_type": p.value_type} for k, o in owners.items() for field, p in o.properties.items() if p.value_type),
        )
    write(LinkRow, ({"name": k, "display_name": v.display_name, "cardinality": v.cardinality} for k, v in model.links.items()))
    write(
        Endpoint,
        (
            {"name": k, "forward": direction, "object_type": endpoint, "role": role}
            for k, link in model.links.items()
            for direction, endpoint, role in [(True, link.source, link.forward), (False, link.target, link.reverse)]
        ),
    )
    write(ObjectOutput, ({"name": k, "pipeline": pipeline_of(v), "fingerprint": hashes[pipeline_of(v)]} for k, v in model.object_mappings.items()))
    write(LinkOutput, (dict(name=k, fingerprint=hashes[v.pipeline], **v.model_dump(exclude={"binding_id"})) for k, v in model.link_mappings.items()))
    explicit = {k: v for k, v in model.object_mappings.items() if not isinstance(v, str)}
    write(FieldAssignment, ({"owner": k, "name": name, "column": col} for k, v in explicit.items() for name, col in v.fields.items()))
    bindings = {v.pipeline: v.binding_id for v in [*explicit.values(), *model.link_mappings.values()] if v.binding_id}
    write(OutputBinding, ({"pipeline": k, "binding_id": v} for k, v in bindings.items()))
    return revision


def load_definition(session: Session, revision: int) -> tuple[Definition, dict[str, str]]:
    """Read each collection once, regardless of the number of types and properties."""

    def rows(table):
        return session.scalars(select(table).where(table.revision == revision).order_by(table.name))

    interfaces = {i.name: {"properties": {}, "roles": {}} for i in rows(InterfaceRow)}
    objects = {
        o.name: {"display_name": o.display_name, "implements": [o.implements] if o.implements else [], "key": o.key, "title": o.title, "properties": {}}
        for o in rows(ObjectRow)
    }
    for extra in rows(ObjectInterface):
        objects[extra.owner]["implements"].append(extra.name)
    for table, references, owners in ((InterfaceProperty, InterfaceValueType, interfaces), (ObjectProperty, ObjectValueType, objects)):
        for p in rows(table):
            owners[p.owner]["properties"][p.name] = {"type": p.type, "nullable": p.nullable, "display_name": p.display_name}
        for ref in rows(references):
            owners[ref.owner]["properties"][ref.name]["value_type"] = ref.value_type
    for r in rows(InterfaceRole):
        interfaces[r.owner]["roles"][r.name] = r.target
    links = {v.name: {"display_name": v.display_name, "cardinality": v.cardinality} for v in rows(LinkRow)}
    for endpoint in rows(Endpoint):
        link = links[endpoint.name]
        link["source" if endpoint.forward else "target"] = endpoint.object_type
        link["forward" if endpoint.forward else "reverse"] = endpoint.role
    hashes, object_mappings, link_mappings = {}, {}, {}
    bindings = {b.pipeline: b.binding_id for b in session.scalars(select(OutputBinding).where(OutputBinding.revision == revision))}
    assignments = {}
    for field in rows(FieldAssignment):
        assignments.setdefault(field.owner, {})[field.name] = field.column
    for mapping in rows(ObjectOutput):
        object_mappings[mapping.name] = (
            {"pipeline": mapping.pipeline, "binding_id": bindings[mapping.pipeline], "fields": assignments[mapping.name]}
            if mapping.name in assignments
            else mapping.pipeline
        )
        hashes[mapping.pipeline] = mapping.fingerprint
    for mapping in rows(LinkOutput):
        link_mappings[mapping.name] = {
            "pipeline": mapping.pipeline,
            "backing": mapping.backing,
            "binding_id": bindings.get(mapping.pipeline) if mapping.backing == "join_table" else None,
            "source_field": mapping.source_field,
            "target_field": mapping.target_field,
        }
        hashes[mapping.pipeline] = mapping.fingerprint
    model = Definition(
        **read_values(session, revision, rows),
        interfaces=interfaces,
        objects=objects,
        links=links,
        object_mappings=object_mappings,
        link_mappings=link_mappings,
    )
    return model, hashes


def bootstrap(session: Session, installation: "Installation") -> None:
    if session.get(ActiveRevision, installation.name) is None:
        installation.load_seed()
        model = import_registry(installation)
        resolve(installation, model, 0)
        revision = write_revision(session, installation, model, None, "system", "Initial ontology")
        session.add(ActiveRevision(catalog=installation.name, revision=revision.id))
        session.flush()


def active_id(session: Session, catalog: str, *, lock: bool = False, shared: bool = False) -> int | None:
    query = select(ActiveRevision.revision).where(ActiveRevision.catalog == catalog)
    # Submissions and completions can overlap each other while excluding model activation.
    return session.scalar(query.with_for_update(read=shared) if lock or shared else query)


def installed(session: Session, inventory: "Installation", revision: int | None = None) -> "Installation":
    """Cache only the last compiled view. Always consult PostgreSQL for the active pointer."""
    if revision is None:
        revision = active_id(session, inventory.name)
    if revision is None:
        view = copy(inventory)
        view.types, view.links, view.model_revision = {}, [], None
        return view
    base = inventory
    inventory = with_pipelines(session, inventory)
    cached = base.compiled
    if cached is not None and cached[:2] == (inventory.name, revision):
        view = copy(inventory)
        view.model_revision, view.types, view.links, view.projections, view.selected_bindings = cached[1:]
        return view
    if session.scalar(select(Revision.catalog).where(Revision.id == revision)) != inventory.name:
        raise ValueError("Unknown ontology revision for this installation")
    model, hashes = load_definition(session, revision)
    view = resolve(inventory, model, revision)
    if hashes != fingerprints(inventory, model):
        raise ValueError("An installed pipeline changed in place. Restore its version before using this ontology.")
    base.compiled = (inventory.name, revision, view.types, view.links, view.projections, view.selected_bindings)
    return view
