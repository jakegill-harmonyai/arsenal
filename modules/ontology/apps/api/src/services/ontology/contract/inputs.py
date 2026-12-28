"""Resolve named inputs against the same published definitions used for discovery."""

from dataclasses import dataclass

from fastapi import HTTPException

from src.schemas.ontology.contract import ContractWrite, PublishedResource
from src.schemas.ontology.inputs import ApplicationInput, CapabilityStatus, InputBinding, InputEvaluation, InputStatus


@dataclass(frozen=True)
class ResolvedInput:
    alias: str
    binding: InputBinding
    resource: PublishedResource
    specification: ApplicationInput

    def sibling(self, name: str) -> str:
        return f"{self.binding.capability}.{name}@{self.binding.version}"


def _fields(item: ApplicationInput, binding: InputBinding, resource: PublishedResource) -> list[str]:
    issues = []
    fields = binding.fields
    if item.interface and item.interface not in resource.interfaces:
        issues.append(f"Expected {item.interface}, found {', '.join(resource.interfaces) or 'no interface'}.")
    if item.kind == "object" and fields.get("ref") != "ref":
        issues.append("Map ref to the stable object reference.")
    if fields.keys() - item.fields.keys() or len(set(fields.values())) != len(fields):
        issues.append("Choose a distinct column for each declared field.")
    for name, expected in item.fields.items():
        column = resource.columns.get(fields.get(name, ""))
        if not column:
            issues.append(f"Choose a published field for {name}.")
            continue
        if column.type != expected.type:
            issues.append(f"{name} needs {expected.type}, found {column.type}.")
        if not expected.nullable and column.nullable:
            issues.append(f"{name} cannot accept nulls.")
        if item.kind == "object":
            if expected.value_type and expected.value_type != column.value_type:
                issues.append(f"{name} needs {expected.value_type}, found {column.value_type or 'no value type'}.")
            if expected.unit and expected.unit != column.unit:
                issues.append(f"{name} needs unit {expected.unit}, found {column.unit or 'none'}.")
            continue
        if (expected.grain, expected.unit) != (column.grain, column.unit):
            meaning = f"unit {expected.unit}" if expected.unit else "a dimension"
            if expected.grain:
                meaning = f"grain {expected.grain} and {meaning}"
            issues.append(f"{name} requires {meaning}.")
    if item.key and {fields.get(k) for k in item.key} != set(resource.key):
        issues.append(f"Map the dataset key to {', '.join(resource.key)}.")
    return issues


def _link(item: ApplicationInput, resolved: ResolvedInput, objects: dict[str, ResolvedInput]) -> list[str]:
    resource = resolved.resource
    issues = []
    if resolved.binding.fields:
        issues.append("Links use their bound endpoint inputs without field assignments.")
    if item.cardinality != resource.cardinality:
        issues.append(f"Expected {item.cardinality}, found {resource.cardinality}.")
    for name, target in [(item.source, resource.source), (item.target, resource.target)]:
        obj = objects.get(name)
        if not obj or obj.resource.name != target:
            issues.append(f"This link requires {name} bound to {target}.")
    return issues


def resolve(body: ContractWrite, resources: list[PublishedResource]) -> tuple[InputEvaluation, dict[str, ResolvedInput]]:
    """Validate drafts and resolve only complete capabilities for product reads."""
    selected = {(r.kind, r.name): r.definition for r in body.resources if r.provided}
    inventory = {(r.kind, r.name): r for r in resources}
    bindings = {(b.capability, b.version, b.input): b for b in body.bindings}
    if len(bindings) != len(body.bindings):
        raise HTTPException(422, "Bind each input only once")
    evaluation = InputEvaluation(requirements=body.requirements, capabilities=[])
    available = {}
    for capability in body.requirements.capabilities if body.requirements else []:
        status = CapabilityStatus(capability=capability.name, version=capability.version, ready=True, inputs=[])
        resolved = {}
        states = {}
        for item in sorted(capability.inputs, key=lambda i: i.kind == "link"):
            alias = f"{capability.name}.{item.name}@{capability.version}"
            binding = bindings.pop((capability.name, capability.version, item.name), None)
            state = InputStatus(input=item.name, alias=alias, status="missing" if item.required else "optional", issues=[])
            states[item.name] = state
            if binding:
                key = (item.kind, binding.resource)
                resource = inventory.get(key)
                if key not in selected:
                    state.issues.append(f"Provide {binding.resource} in Resources or remove the binding.")
                elif not resource or selected[key] and selected[key] != resource.definition:
                    state.issues.append(f"Review the current definition of {binding.resource} in Resources.")
                else:
                    candidate = ResolvedInput(alias, binding, resource, item)
                    state.issues = _link(item, candidate, resolved) if item.kind == "link" else _fields(item, binding, resource)
                    if not state.issues:
                        resolved[item.name] = candidate
                state.status = "incompatible" if state.issues else "bound"
            if item.required and state.status != "bound":
                status.ready = False
        status.inputs = [states[i.name] for i in capability.inputs]
        evaluation.capabilities.append(status)
        if status.ready:
            available.update((i.alias, i) for i in resolved.values())
    if bindings:
        raise HTTPException(422, "Binding does not match a declared capability, version and input")
    return evaluation, available
