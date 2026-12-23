"""Store and validate the semantic vocabulary of one immutable ontology revision."""

from decimal import Decimal

from sqlalchemy import select

from src.models.ontology.values import ConstraintRow, EnumMember, QuantityKindRow, UnitRow, ValueTypeRow
from src.schemas.ontology.management import Definition
from src.schemas.ontology.values import Enumeration, Length, Pattern, QuantityKind, Range, Unit


def check_values(model: Definition):
    for name, quantity in model.quantity_kinds.items():
        unit = model.units.get(quantity.canonical_unit)
        if not unit or unit.quantity_kind != name or Decimal(unit.scale) != 1 or Decimal(unit.offset) != 0:
            raise ValueError(f"{name}: register {quantity.canonical_unit} with scale 1 and offset 0 as its canonical unit")
    for code, unit in model.units.items():
        if unit.quantity_kind not in model.quantity_kinds:
            raise ValueError(f"{code}: unknown quantity kind {unit.quantity_kind}")
    for name, value in model.value_types.items():
        if value.quantity_kind:
            kind = model.quantity_kinds.get(value.quantity_kind)
            if not kind or value.canonical_unit != kind.canonical_unit:
                raise ValueError(f"{name}: incompatible quantity kind or canonical unit")
    for members in (model.objects, model.interfaces):
        for owner, member in members.items():
            for field, prop in member.properties.items():
                if prop.value_type:
                    target = model.value_types.get(prop.value_type)
                    if not target or prop.type != target.base_type:
                        raise ValueError(f"{owner}.{field}: unknown or incompatible value type {prop.value_type}")


def write_values(write, model: Definition):
    write(QuantityKindRow, (dict(name=k, **q.model_dump()) for k, q in model.quantity_kinds.items()))
    write(
        UnitRow,
        ({"name": k, "quantity_kind": u.quantity_kind, "scale": Decimal(u.scale), "offset": Decimal(u.offset)} for k, u in model.units.items()),
    )
    write(ValueTypeRow, (dict(name=k, **t.model_dump(exclude={"constraints"})) for k, t in model.value_types.items()))
    constraints, members = [], []
    for name, value in model.value_types.items():
        for position, rule in enumerate(value.constraints):
            fields = {"name": name, "position": position, "kind": rule.kind}
            if isinstance(rule, (Range, Length)):
                for key in ("minimum", "maximum"):
                    if (limit := getattr(rule, key)) is not None:
                        fields[key] = str(limit)
            elif isinstance(rule, Pattern):
                fields["pattern"] = rule.pattern
            elif isinstance(rule, Enumeration):
                members.extend({"name": name, "position": position, "ordinal": i, "value": str(v)} for i, v in enumerate(rule.values))
            constraints.append(fields)
    write(ConstraintRow, constraints)
    write(EnumMember, members)


def load_units(session, revision):
    def rows(table):
        return session.scalars(select(table).where(table.revision == revision).order_by(table.name))

    kinds = {r.name: QuantityKind(canonical_unit=r.canonical_unit, description=r.description) for r in rows(QuantityKindRow)}
    units = {r.name: Unit(quantity_kind=r.quantity_kind, scale=format(r.scale, "f"), offset=format(r.offset, "f")) for r in rows(UnitRow)}
    return kinds, units


def _scalar(kind, value):
    if kind == "int":
        return int(value)
    if kind == "boolean":
        return value == "True"
    return value


def read_values(session, revision, rows):
    kinds, units = load_units(session, revision)
    types = {
        r.name: {
            "base_type": r.base_type,
            "description": r.description,
            "quantity_kind": r.quantity_kind,
            "canonical_unit": r.canonical_unit,
            "constraints": [],
        }
        for r in rows(ValueTypeRow)
    }
    if types:
        for rule in session.scalars(select(ConstraintRow).where(ConstraintRow.revision == revision).order_by(ConstraintRow.position)):
            item = types[rule.name]
            body = {"kind": rule.kind}
            if rule.kind == "enum":
                body["values"] = []
            elif rule.kind == "regex":
                body["pattern"] = rule.pattern
            elif rule.kind in ("range", "length"):
                for key in ("minimum", "maximum"):
                    if (value := getattr(rule, key)) is not None:
                        body[key] = _scalar("int" if rule.kind == "length" else item["base_type"], value)
            item["constraints"].append(body)
        for member in session.scalars(select(EnumMember).where(EnumMember.revision == revision).order_by(EnumMember.ordinal)):
            item = types[member.name]
            item["constraints"][member.position]["values"].append(_scalar(item["base_type"], member.value))
    return {"quantity_kinds": kinds, "units": units, "value_types": types}
