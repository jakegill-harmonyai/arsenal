"""Check the typed graph and infer schema and lineage without selecting a runtime."""

from dataclasses import dataclass, field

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
    # None when a conversion can merge keys, so another step cannot join to these rows.
    key: list[str] | None
    # Optional inputs that can remove rows, and those that can empty each column.
    rows: set[str] = field(default_factory=set)
    needs: dict[str, set[str]] = field(default_factory=dict)
    # A left join adds these columns without affecting the number of rows.
    attached: set[str] = field(default_factory=set)


@dataclass
class Compiled:
    definition: PipelineDefinition
    lineage: dict[str, list[str]]
    steps: dict[str, Columns]


def _project(step: Project, parent: Columns) -> Columns:
    origin = {name: step.source.get(name, name) for name in step.fields}
    if step.source.keys() - origin.keys() or len(origin) != len(step.fields) or set(origin.values()) - parent.fields.keys():
        raise ValueError(f"{step.id}.fields: select distinct existing fields")
    names = {source: name for name, source in reversed(origin.items())}
    key = [names[k] for k in parent.key] if parent.key and set(parent.key) <= names.keys() else None
    needs = {name: parent.needs.get(source, set()) for name, source in origin.items()}
    return Columns(
        fields={name: parent.fields[source] for name, source in origin.items()},
        nullable={name for name, source in origin.items() if source in parent.nullable},
        lineage={name: parent.lineage[source] for name, source in origin.items()},
        units={name: parent.units[source] for name, source in origin.items() if source in parent.units},
        key=key or (list(step.fields) if step.distinct else None),
        rows=parent.rows.union(*needs.values()) if step.distinct else parent.rows,
        needs=needs,
        attached=set() if step.distinct else {name for name, source in origin.items() if source in parent.attached},
    )


def _group(step: Group, parent: Columns) -> Columns:
    outputs = [*step.by, *([step.count] if step.count else []), *sorted(step.aggregates)]
    if set(step.by) - parent.fields.keys() or len(set(outputs)) != len(outputs):
        raise ValueError(f"{step.id}.by: invalid grouping or count alias")
    rows = parent.rows.union(*(parent.needs.get(name, set()) for name in step.by))
    result = Columns(
        fields={name: parent.fields[name] for name in step.by},
        nullable=parent.nullable & set(step.by),
        lineage={name: parent.lineage[name] for name in step.by},
        units={name: parent.units[name] for name in step.by if name in parent.units},
        key=list(step.by),
        rows=rows,
        needs={name: parent.needs.get(name, set()) for name in step.by},
    )
    if step.count:
        result.fields[step.count] = "int"
        counted = parent.fields.keys() - (parent.attached - set(step.by))
        result.lineage[step.count] = sorted({source for name in counted for source in parent.lineage[name]})
        result.needs[step.count] = parent.rows
    for name, rule in sorted(step.aggregates.items()):
        path = f"{step.id}.aggregates.{name}"
        if rule.field not in parent.fields:
            raise ValueError(f"{path}.field: unknown column")
        if rule.op == "sum" and parent.fields[rule.field] != "int":
            raise ValueError(f"{path}.field: sum requires an integer column")
        needs = parent.rows | parent.needs.get(rule.field, set())
        if set(rule.requires) != needs or len(set(rule.requires)) != len(rule.requires):
            raise ValueError(f"{path}.requires: expected {sorted(needs)}, the optional inputs behind this value")
        result.fields[name] = "int"
        result.lineage[name] = parent.lineage[rule.field]
        result.needs[name] = needs
        if needs:
            result.nullable.add(name)
        if rule.op == "sum" and rule.field in parent.units:
            result.units[name] = parent.units[rule.field]
    return result


def _left_join(step: Join, parent: Columns, right: Columns) -> Columns:
    """Unmatched rows stay. A unique right key guarantees that no row is repeated."""
    if step.right == step.input:
        raise ValueError(f"{step.id}: join two distinct inputs")
    if right.key is None:
        raise ValueError(f"{step.id}.right: {step.right} has no unique key. Group it or select distinct rows first.")
    if set(step.match.values()) != set(right.key) or len(step.match) != len(right.key):
        raise ValueError(f"{step.id}.match: cover the complete right key {right.key} exactly once")
    if any(parent.fields.get(k) != right.fields[v] or parent.units.get(k) != right.units.get(v) for k, v in step.match.items()):
        raise ValueError(f"{step.id}.match: incompatible keys")
    result = Columns(
        parent.fields.copy(),
        parent.nullable.copy(),
        parent.lineage.copy(),
        parent.units.copy(),
        parent.key,
        parent.rows,
        parent.needs.copy(),
        parent.attached | step.columns.keys(),
    )
    shared = right.rows.union(*(parent.needs.get(k, set()) for k in step.match))
    for alias, source in sorted(step.columns.items()):
        if alias in result.fields or source not in right.fields:
            raise ValueError(f"{step.id}.columns.{alias}: duplicate or missing field")
        result.fields[alias] = right.fields[source]
        result.lineage[alias] = right.lineage[source]
        result.needs[alias] = shared | right.needs.get(source, set())
        result.nullable.add(alias)
        if source in right.units:
            result.units[alias] = right.units[source]
    return result


def compile_spec(
    spec: PipelineSpec, version: int, registry: tuple[dict[str, QuantityKind], dict[str, Unit]] | None = None
) -> tuple[PipelineDefinition, dict[str, list[str]]]:
    result = analyze(spec, version, registry)
    return result.definition, result.lineage


def installed_spec(definition: PipelineDefinition) -> PipelineSpec | None:
    """Describe a trusted plan the same way as one authored over HTTP. Installed SQL has no typed steps."""
    if not isinstance(definition.query, QueryPlan):
        return None
    output = {"step": definition.query.output, "key": definition.output.key}
    return PipelineSpec(name=definition.name, inputs=definition.inputs, steps=definition.query.steps, output=output)


def refuse_invalid_plan(definition: PipelineDefinition) -> None:
    """A trusted plan must compile to the relation it declares before any run depends on it."""
    spec = installed_spec(definition)
    if spec is None:
        return
    try:
        compiled = analyze(spec, definition.version).definition
    except ValueError as error:
        raise ValueError(f"{definition.identifier}: {error}") from error
    if compiled.inputs != definition.inputs:
        raise ValueError(f"{definition.identifier}: declare the references its joins depend on")
    declared, actual = definition.output, compiled.output
    if (declared.fields, declared.units, set(declared.nullable)) != (actual.fields, actual.units, set(actual.nullable)):
        raise ValueError(f"{definition.identifier}: steps produce {actual.fields} with nullable {actual.nullable}, not the declared output")


def analyze(spec: PipelineSpec, version: int, registry: tuple[dict[str, QuantityKind], dict[str, Unit]] | None = None) -> Compiled:
    inputs = {name: rel.model_copy(deep=True) for name, rel in spec.inputs.items()}
    kinds, registered = registry or ({}, {})
    conversions = {}
    for rel in inputs.values():
        if unknown := set(rel.units.values()) - registered.keys():
            raise ValueError(f"Unknown units: {sorted(unknown)}")
        rel.nullable = sorted(set(rel.nullable))
    available = {}
    for name, rel in inputs.items():
        absent = {name} if rel.optional else set()
        lineage = {column: [f"{name}.{column}"] for column in rel.fields}
        available[name] = Columns(rel.fields, set(rel.nullable), lineage, rel.units, rel.key, absent, dict.fromkeys(rel.fields, absent))
    dependencies = {}
    for pos, step in enumerate(spec.steps):
        if step.id in available or step.input not in available:
            raise ValueError(f"steps.{pos}: duplicate ID or unknown upstream input")
        parent = available[step.input]
        dependencies[step.id] = {step.input}
        if isinstance(step, Project):
            available[step.id] = _project(step, parent)
            continue
        if isinstance(step, Group):
            available[step.id] = _group(step, parent)
            continue
        if isinstance(step, Join) and step.kind == "left":
            if step.right not in available:
                raise ValueError(f"steps.{pos}: unknown right input")
            dependencies[step.id].add(step.right)
            available[step.id] = _left_join(step, parent, available[step.right])
            continue
        fields, nullable, lineage = parent.fields.copy(), parent.nullable.copy(), parent.lineage.copy()
        units, needs = parent.units.copy(), parent.needs.copy()
        key, rows, attached = parent.key, parent.rows, parent.attached
        if isinstance(step, (Convert, ConvertUnit)) and key and step.field in key:
            key = None
        if isinstance(step, ConvertUnit):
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
            rows = rows | needs.get(step.field, set())
            attached = attached - {step.field}
        elif isinstance(step, Join):
            right = inputs.get(step.right)
            if not right or right.optional or step.input not in inputs or step.input == step.right:
                raise ValueError(f"{step.id}: join two distinct inputs with a required right side, or use a left join")
            if set(step.match.values()) != set(right.key) or len(step.match) != len(right.key):
                raise ValueError(f"{step.id}.match: cover the complete right key exactly once")
            if any(fields.get(k) != right.fields[v] or units.get(k) != right.units.get(v) for k, v in step.match.items()):
                raise ValueError(f"{step.id}.match: incompatible keys")
            foreign = [next(k for k, v in step.match.items() if v == key) for key in right.key]
            if inputs[step.input].references.setdefault(step.right, foreign) != foreign:
                raise ValueError(f"{step.id}: conflicting parent reference")
            dependencies[step.id].add(step.right)
            for alias, column in sorted(step.columns.items()):
                if alias in fields or column not in right.fields:
                    raise ValueError(f"{step.id}.columns.{alias}: duplicate or missing field")
                fields[alias] = right.fields[column]
                if column in right.units:
                    units[alias] = right.units[column]
                lineage[alias] = [f"{step.right}.{column}"]
                if column in right.nullable:
                    nullable.add(alias)
        else:
            raise TypeError("Unknown operation")
        available[step.id] = Columns(fields, nullable, lineage, units, key, rows, needs, attached)
    selected = spec.output.step
    used = {selected}
    for name, required in reversed(dependencies.items()):
        if name in used:
            used.update(required)
    # A run checks references even when no step reads the parent.
    pending = [name for name in used if name in inputs]
    while pending:
        parents = inputs[pending.pop()].references.keys() - used
        used |= parents
        pending.extend(parents)
    if used != available.keys():
        raise ValueError("output.step must consume every input and step")
    result = available[selected]
    relation = Relation(fields=result.fields, units=result.units, key=spec.output.key, nullable=sorted(result.nullable))
    plan = QueryPlan(steps=spec.steps, output=selected, conversions=conversions)
    definition = PipelineDefinition(name=spec.name, version=version, inputs=inputs, output=relation, query=plan)
    return Compiled(definition, result.lineage, {step.id: available[step.id] for step in spec.steps})
