"""Check the typed graph and infer schema and lineage without selecting a runtime."""

from dataclasses import dataclass

from ontology.model import Conversion, Convert, ConvertUnit, Filter, Group, Join, PipelineDefinition, Project, QueryPlan, Relation
from src.schemas.ontology.pipeline import PipelineSpec
from src.schemas.ontology.values import QuantityKind, Unit

COMPILER = "relational-v1"


@dataclass
class Columns:
    fields: dict[str, str]
    nullable: set[str]
    lineage: dict[str, list[str]]
    units: dict[str, str]


def compile_spec(
    spec: PipelineSpec, version: int, registry: tuple[dict[str, QuantityKind], dict[str, Unit]] | None = None
) -> tuple[PipelineDefinition, dict[str, list[str]]]:
    inputs = {name: rel.model_copy(deep=True) for name, rel in spec.inputs.items()}
    kinds, registered = registry or ({}, {})
    conversions = {}
    for rel in inputs.values():
        if unknown := set(rel.units.values()) - registered.keys():
            raise ValueError(f"Unknown units: {sorted(unknown)}")
        rel.nullable = sorted(set(rel.nullable))
    available = {
        name: Columns(rel.fields, set(rel.nullable), {field: [f"{name}.{field}"] for field in rel.fields}, rel.units) for name, rel in inputs.items()
    }
    dependencies = {}
    for pos, step in enumerate(spec.steps):
        if step.id in available or step.input not in available:
            raise ValueError(f"steps.{pos}: duplicate ID or unknown upstream input")
        parent = available[step.input]
        fields, nullable, lineage = parent.fields.copy(), parent.nullable.copy(), parent.lineage.copy()
        units = parent.units.copy()
        dependencies[step.id] = {step.input}
        if isinstance(step, Project):
            if len(set(step.fields)) != len(step.fields) or set(step.fields) - fields.keys():
                raise ValueError(f"{step.id}.fields: select distinct existing fields")
            fields = {k: fields[k] for k in step.fields}
            lineage = {k: lineage[k] for k in step.fields}
            nullable.intersection_update(step.fields)
            units = {k: units[k] for k in step.fields if k in units}
        elif isinstance(step, ConvertUnit):
            unit = registered.get(units.get(step.field))
            if not unit:
                raise ValueError(f"{step.id}.field: conversion requires a declared source unit")
            target = kinds[unit.quantity_kind].canonical_unit
            if step.target != target:
                raise ValueError(f"{step.id}.target: expected {target}, the canonical unit for {unit.quantity_kind}")
            conversions[step.id] = Conversion(scale=unit.scale, offset=unit.offset)
            units[step.field] = target
            fields[step.field] = "decimal"
        elif isinstance(step, Convert):
            if step.field not in fields or (step.trim and fields[step.field] != "string"):
                raise ValueError(f"{step.id}.field: unknown column or non-string trim")
            if step.field in units and step.target != "decimal" and step.target != fields[step.field]:
                raise ValueError(f"{step.id}.target: lossy cast of a measurement")
            if step.target == "decimal" and fields[step.field] not in ("string", "decimal", "int"):
                raise ValueError(f"{step.id}.field: decimal conversion requires text or a number")
            fields[step.field] = step.target
        elif isinstance(step, Filter):
            if step.field not in fields:
                raise ValueError(f"{step.id}.field: unknown column")
            kind = fields[step.field]
            if type(step.value) is not {"boolean": bool, "int": int, "string": str}.get(kind):
                raise ValueError(f"{step.id}.value: filter expects {kind}")
            if isinstance(step.value, str) and "\x00" in step.value:
                raise ValueError(f"{step.id}.value: invalid string")
        elif isinstance(step, Join):
            right = inputs.get(step.right)
            if not right or right.optional or step.input not in inputs or step.input == step.right:
                raise ValueError(f"{step.id}: join two distinct inputs with a required right side")
            if set(step.match.values()) != set(right.key) or len(step.match) != len(right.key):
                raise ValueError(f"{step.id}.match: cover the complete right key exactly once")
            if any(fields.get(k) != right.fields[v] or units.get(k) != right.units.get(v) for k, v in step.match.items()):
                raise ValueError(f"{step.id}.match: incompatible keys")
            foreign = [next(k for k, v in step.match.items() if v == key) for key in right.key]
            if inputs[step.input].references.setdefault(step.right, foreign) != foreign:
                raise ValueError(f"{step.id}: conflicting parent reference")
            dependencies[step.id].add(step.right)
            for alias, field in sorted(step.columns.items()):
                if alias in fields or field not in right.fields:
                    raise ValueError(f"{step.id}.columns.{alias}: duplicate or missing field")
                fields[alias] = right.fields[field]
                if field in right.units:
                    units[alias] = right.units[field]
                lineage[alias] = [f"{step.right}.{field}"]
                if field in right.nullable:
                    nullable.add(alias)
        elif isinstance(step, Group):
            if step.count in step.by or set(step.by) - fields.keys() or len(set(step.by)) != len(step.by):
                raise ValueError(f"{step.id}.by: invalid grouping or count alias")
            fields = {key: fields[key] for key in step.by} | {step.count: "int"}
            lineage = {key: lineage[key] for key in step.by} | {step.count: sorted({f for group in lineage.values() for f in group})}
            nullable.intersection_update(step.by)
            units = {k: units[k] for k in step.by if k in units}
        else:
            raise TypeError("Unknown operation")
        available[step.id] = Columns(fields, nullable, lineage, units)
    selected = spec.output.step
    used = {selected}
    for name, required in reversed(dependencies.items()):
        if name in used:
            used.update(required)
    if used != available.keys():
        raise ValueError("output.step must consume every input and step")
    result = available[selected]
    relation = Relation(fields=result.fields, units=result.units, key=spec.output.key, nullable=sorted(result.nullable))
    plan = QueryPlan(steps=spec.steps, output=selected, conversions=conversions)
    return PipelineDefinition(name=spec.name, version=version, inputs=inputs, output=relation, query=plan), result.lineage
