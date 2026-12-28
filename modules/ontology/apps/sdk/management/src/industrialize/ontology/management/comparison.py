"""Compare the model shapes used by a managed plan across independent spokes."""

from .ontology import Definition, PipelineSpec


def required_shapes(
    model: Definition, pipeline: str, spec: PipelineSpec
) -> set[tuple[str, str]]:
    """Follow named dependencies, never instance-specific mappings or binding IDs."""
    pending = [
        ("units", unit)
        for relation in spec.inputs.values()
        for unit in (relation.units or {}).values()
    ]
    pending.extend(
        ("units", step.target)
        for step in spec.steps
        if step.operation == "convert_unit"
    )
    for kind, mappings in (
        ("objects", model.object_mappings),
        ("links", model.link_mappings),
    ):
        for name, mapping in (mappings or {}).items():
            if (mapping if isinstance(mapping, str) else mapping.pipeline) == pipeline:
                pending.append((kind, name))

    required = set()
    while pending:
        section, name = pending.pop()
        if not name or (section, name) in required:
            continue
        required.add((section, name))
        shape = (getattr(model, section) or {}).get(name)
        if shape is None:
            continue
        if section == "links":
            pending.extend([("objects", shape.source), ("objects", shape.target)])
        elif section in ("objects", "interfaces"):
            pending.extend(
                ("value_types", p.value_type)
                for p in shape.properties.values()
                if p.value_type
            )
            if section == "objects":
                names = shape.implements or []
                pending.extend(
                    ("interfaces", i)
                    for i in ([names] if isinstance(names, str) else names)
                )
            if section == "interfaces":
                pending.extend(
                    ("interfaces", role) for role in (shape.roles or {}).values()
                )
        elif section in ("units", "value_types") and shape.quantity_kind:
            pending.append(("quantity_kinds", shape.quantity_kind))
        elif section == "quantity_kinds":
            pending.append(("units", shape.canonical_unit))
    return required


def shapes(model: Definition, required: set[tuple[str, str]]) -> dict:
    found = {}
    for section, name in sorted(required):
        item = (getattr(model, section) or {}).get(name)
        if item is not None:
            found[f"{section}.{name}"] = item.model_dump(mode="json", exclude_none=True)
    return found
