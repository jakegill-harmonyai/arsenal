"""Translate between the business model and the existing publication and traversal interfaces."""

import json
from copy import copy
from dataclasses import dataclass
from hashlib import sha256
from typing import TYPE_CHECKING

from ontology.model import PipelineDefinition
from src.schemas.ontology.catalog import LinkBinding, LinkType, ObjectType
from src.schemas.ontology.management import (
    Definition,
    InterfaceDefinition,
    LinkDefinition,
    LinkMapping,
    ObjectDefinition,
    ObjectMapping,
    Property,
    pipeline_of,
)
from src.schemas.ontology.values import FieldRule, ValueType
from src.services.ontology.management.values import check_values

if TYPE_CHECKING:
    from src.lib.installation import Installation


def digest(value: object) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def producers(model: Definition) -> set[str]:
    return {pipeline_of(v) for v in model.object_mappings.values()} | {m.pipeline for m in model.link_mappings.values()}


def fingerprints(installation: "Installation", model: Definition) -> dict[str, str]:
    return {name: digest(installation.pipeline_definitions[name].model_dump(mode="json")) for name in producers(model)}


def _properties(pipeline: PipelineDefinition) -> dict[str, Property]:
    references = {role.field for role in pipeline.relationships.values()}
    return {
        field: Property(type=kind, nullable=field in pipeline.output.nullable)
        for field, kind in pipeline.output.fields.items()
        if field not in references or field in ("ref", "label")
    }


def import_registry(installation: "Installation") -> Definition:
    """Infer the first guarantees from declared object outputs only. Leave datasets unregistered."""
    model = Definition()
    for name, bound in installation.types.items():
        pipeline = installation.pipeline_definitions[bound.pipeline]
        properties = _properties(pipeline)
        interface = InterfaceDefinition(properties=properties, roles={k: v.interface for k, v in pipeline.relationships.items()})
        if model.interfaces.setdefault(pipeline.interface, interface) != interface:
            raise ValueError(f"Ambiguous guarantees for {pipeline.interface}")
        model.objects[name] = ObjectDefinition(implements=pipeline.interface, properties=properties)
        model.object_mappings[name] = bound.pipeline
    for link in installation.links:
        model.links[link.name] = LinkDefinition.model_validate(link.model_dump(include=set(LinkDefinition.model_fields)))
        model.link_mappings[link.name] = LinkMapping.model_validate(link.model_dump(include=set(LinkMapping.model_fields)))
    return Definition.model_validate(model.model_dump())


def _check_model(model: Definition) -> None:
    check_values(model)
    roles = {}
    for name, link in model.links.items():
        if name in model.objects:
            raise ValueError(f"Conflicting link and object name {name}")
        for owner, role, other in ((link.source, link.forward, link.target), (link.target, link.reverse, link.source)):
            if owner not in model.objects:
                raise ValueError(f"{name} has unknown endpoint {owner}")
            if (owner, role) in roles or role in model.objects[owner].properties:
                raise ValueError(f"Duplicate role or property {owner}.{role}")
            roles[owner, role] = other, link
    for name, interface in model.interfaces.items():
        if interface.roles.keys() & interface.properties.keys():
            raise ValueError(f"Conflicting roles and properties on {name}")
        for role, target in interface.roles.items():
            if target not in model.interfaces:
                raise ValueError(f"Missing interface {target} for {name}.{role}")
    for name, obj in model.objects.items():
        for field in (obj.key, obj.title):
            prop = obj.properties.get(field)
            if prop is None or prop.type != "string" or prop.nullable:
                raise ValueError(f"{name}.{field} must be a required string")
        for identifier in obj.interfaces:
            interface = model.interfaces.get(identifier)
            if interface is None:
                raise ValueError(f"{name} implements unknown interface {identifier}")
            for field, required in interface.properties.items():
                actual = obj.properties.get(field)
                if (
                    not actual
                    or required.type != actual.type
                    or (actual.nullable and not required.nullable)
                    or (required.value_type and actual.value_type != required.value_type)
                ):
                    raise ValueError(f"{name}.{field} does not satisfy {identifier}")
            for role, target in interface.roles.items():
                endpoint = roles.get((name, role))
                if endpoint is None or target not in model.objects[endpoint[0]].interfaces:
                    raise ValueError(f"{name}.{role} must target an implementation of {target}")
                link = endpoint[1]
                if link.cardinality != "one_to_one" and (link.cardinality != "many_to_one" or (link.source, link.forward) != (name, role)):
                    raise ValueError(f"{name}.{role} requires a single target")


@dataclass(frozen=True)
class Projection:
    interface: str
    columns: dict[str, str]
    rules: dict[str, FieldRule]


def _projection(name: str, obj: ObjectDefinition, mapping: ObjectMapping, pipeline: PipelineDefinition, types: dict[str, ValueType]) -> Projection:
    fields = mapping.fields
    if not obj.interfaces or obj.key == obj.title:
        raise ValueError(f"{name} requires an interface, a key and a distinct title")
    if fields.keys() != obj.properties.keys():
        raise ValueError(f"{name} mapping differs from properties: {sorted(fields.keys() ^ obj.properties.keys())}")
    if len(set(fields.values())) != len(fields):
        raise ValueError(f"{name} must map distinct columns")
    if pipeline.output.key != [fields[obj.key]]:
        raise ValueError(f"{name}.{obj.key} must map the output key")
    columns, rules = {}, {}
    for field, prop in obj.properties.items():
        col = fields[field]
        if pipeline.output.fields.get(col) != prop.type or (not prop.nullable and col in pipeline.output.nullable):
            raise ValueError(f"{name}.{field} incompatible with {mapping.pipeline}.{col}")
        if field in {"ref", "label"} and field not in {obj.key, obj.title}:
            raise ValueError(f"{name}.{field} conflicts with the object response")
        public = {obj.key: "ref", obj.title: "label"}.get(field, field)
        columns[public] = col
        if prop.value_type:
            value = types[prop.value_type]
            unit = pipeline.output.units.get(col)
            if value.canonical_unit != unit:
                raise ValueError(f"{name}.{field} requires unit {value.canonical_unit or 'none'}, found {unit or 'none'} on {mapping.pipeline}.{col}")
            rules[public] = FieldRule(property=f"{name}.{field}", column=col, value_type=prop.value_type, definition=value)
    return Projection(obj.interfaces[0], columns, rules)


def resolve(installation: "Installation", model: Definition, revision: int) -> "Installation":
    """Compile one immutable revision without changing the shared operator inventory."""
    _check_model(model)
    result = copy(installation)
    result.model_revision = revision
    result.types = {}
    pairs = {}
    explicit_links = []
    result.projections = {}
    result.selected_bindings = {}
    for name, assignment in model.object_mappings.items():
        pipeline_id = pipeline_of(assignment)
        obj = model.objects.get(name)
        pipeline = installation.pipeline_definitions.get(pipeline_id)
        if not isinstance(assignment, str):
            if not obj or not pipeline or pipeline_id in result.selected_bindings or pipeline.interface:
                raise ValueError(f"Incompatible or unavailable output {pipeline_id} for {name}")
            result.projections[name] = _projection(name, obj, assignment, pipeline, model.value_types)
            result.selected_bindings[pipeline_id] = assignment.binding_id
            result.types[name] = ObjectType(pipeline=pipeline_id, interfaces=obj.interfaces)
            continue
        if not obj or not pipeline or not pipeline.interface or pipeline.interface not in obj.interfaces:
            raise ValueError(f"Incompatible object mapping {name} to {pipeline_id}")
        if any(p.value_type for p in obj.properties.values()):
            raise ValueError(f"{name} requires an explicit managed mapping to validate value types")
        actual = {key: (prop.type, prop.nullable) for key, prop in obj.properties.items()}
        expected = {key: (prop.type, prop.nullable) for key, prop in _properties(pipeline).items()}
        if (obj.key, obj.title) != ("ref", "label") or actual != expected:
            raise ValueError(f"{name} properties must match {pipeline_id} with ref and label")
        result.types[name] = ObjectType(pipeline=pipeline_id, interfaces=obj.interfaces)
    for name, mapping in model.link_mappings.items():
        link = model.links.get(name)
        if not link or link.source not in result.types or link.target not in result.types:
            raise ValueError(f"{name} requires a declared link and two mapped objects")
        if mapping.backing == "foreign_key":
            if mapping.binding_id is not None:
                raise ValueError(f"{name} uses the source object's binding")
            source = result.types[link.source]
            if name != f"{link.source}.{link.forward}" or source.pipeline != mapping.pipeline:
                raise ValueError(f"{name} must match its foreign key role and pipeline")
            source.targets[link.forward] = link.target
            source.inverses[link.forward] = link.reverse
            if projection := result.projections.get(link.source):
                output = result.pipeline_definitions[source.pipeline].output
                target = mapping.target_field
                if mapping.source_field != projection.columns["ref"] or output.fields.get(target) != "string" or target in output.nullable:
                    raise ValueError(f"{name} requires a source key and a required string reference")
                if target in projection.columns.values() and target != mapping.source_field:
                    raise ValueError(f"{name} foreign key must be private")
                cardinality = "one_to_one" if target == mapping.source_field else "many_to_one"
                explicit_links.append(
                    LinkType(name=name, **link.model_dump(exclude={"display_name", "cardinality"}), cardinality=cardinality, **mapping.model_dump())
                )
        else:
            if mapping.pipeline in result.selected_bindings:
                raise ValueError(f"{name} needs an available dedicated pair output")
            if mapping.binding_id:
                result.selected_bindings[mapping.pipeline] = mapping.binding_id
            elif mapping.pipeline in result.managed or link.source in result.projections or link.target in result.projections:
                raise ValueError(f"{name} requires a binding_id")
            pairs[name] = LinkBinding(
                **link.model_dump(exclude={"cardinality", "display_name"}), **mapping.model_dump(exclude={"backing", "binding_id"})
            )
    result._refuse_invalid_types()
    result.links = result._resolve_links(pairs) + explicit_links
    for pipeline in result.selected_bindings:
        result.link_endpoints(pipeline)
    for bound in result.links:
        link, mapping = model.links[bound.name], model.link_mappings[bound.name]
        if bound.cardinality != link.cardinality or (mapping.source_field, mapping.target_field) != (bound.source_field, bound.target_field):
            raise ValueError(f"{bound.name} fields or cardinality disagree with {bound.pipeline}")
    return result
