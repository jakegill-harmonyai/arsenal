"""Check the constrained columns of an immutable output before it can be published."""

import pyarrow as pa
import pyarrow.compute as pc

from ontology.iceberg import resolve
from src.schemas.ontology.values import Enumeration, FieldRule, Length, Pattern, Range, UUIDConstraint, exact_decimal, parse_scalar

UUID_PATTERN = r"\A[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\z"


def projection_rules(view, pipeline: str) -> dict[str, FieldRule]:
    for name, projection in view.projections.items():
        if view.types[name].pipeline == pipeline:
            return projection.rules
    return {}


def _invalid(values, kind, constraint):
    if isinstance(constraint, (Range, Length)):
        if isinstance(constraint, Length):
            kind = "int"
            values = pc.utf8_length(values)
        outside = pa.scalar(False)
        for bound, compare in ((constraint.minimum, pc.less), (constraint.maximum, pc.greater)):
            if bound is not None:
                limit = parse_scalar(kind, bound)
                if kind == "decimal":
                    # The column and bound can use different scales and need up to 76 digits together.
                    limit = pa.scalar(limit, type=pa.decimal256(38, -limit.as_tuple().exponent))
                outside = pc.or_(outside, compare(values, limit))
        return outside
    if isinstance(constraint, Enumeration):
        allowed = [parse_scalar(kind, value) for value in constraint.values]
        if kind == "decimal":
            # An enum value may have finer precision than the column. Never round it to a match.
            members = []
            for value in allowed:
                try:
                    members.append(exact_decimal(value, values.type.precision, values.type.scale))
                except ValueError:
                    continue
            return pc.invert(pc.is_in(values, value_set=pa.array(members, type=values.type)))
        return pc.invert(pc.is_in(values, value_set=pa.array(allowed)))
    if isinstance(constraint, (Pattern, UUIDConstraint)):
        pattern = constraint.full_match if isinstance(constraint, Pattern) else UUID_PATTERN
        return pc.invert(pc.match_substring_regex(values, pattern))
    raise ValueError("Unknown value type constraint")


def validate_batch(batch: pa.RecordBatch, rules: list[FieldRule], key: str):
    for field in rules:
        values = batch.column(field.column)
        for constraint in field.definition.constraints:
            invalid = _invalid(values, field.definition.base_type, constraint)
            # Requiredness is checked against the output schema before this pass.
            index = pc.index(pc.and_(pc.is_valid(values), invalid), True).as_py()
            if index >= 0:
                ref = str(batch.column(key)[index].as_py())[:96]
                raise ValueError(f"{field.property} violates {field.value_type} {constraint.kind} constraint at {key}={ref!r}")


def validate_output_values(catalog, run, rules: dict[str, FieldRule]):
    constrained = [r for r in rules.values() if r.definition.constraints]
    if not constrained:
        return
    (key,) = run.pipeline.output.key
    fields = tuple(sorted({key, *(rule.column for rule in constrained)}))
    scan = resolve(catalog, run.output).scan(snapshot_id=run.output.snapshot_id, selected_fields=fields)
    with scan.to_arrow_batch_reader() as batches:
        for batch in batches:
            validate_batch(batch, constrained, key)
