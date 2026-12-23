"""Constraint behavior is independent of the installed execution profiles."""

from datetime import datetime
from decimal import Decimal

import pyarrow as pa
import pytest
from pydantic import ValidationError

from src.schemas.ontology.values import FieldRule, ValueType
from src.services.ontology.management.validation import validate_batch


@pytest.mark.parametrize(
    ("base", "constraint"),
    [
        ("string", {"kind": "range", "minimum": 0}),
        ("string", {"kind": "regex", "pattern": "("}),
        ("int", {"kind": "length", "maximum": 5}),
        ("decimal", {"kind": "range", "minimum": "1.01", "maximum": "1.001"}),
        ("decimal", {"kind": "enum", "values": ["0.1", "0.10"]}),
        ("decimal", {"kind": "range", "maximum": 1.2}),
        ("decimal", {"kind": "range", "minimum": "NaN"}),
        ("instant", {"kind": "range", "minimum": "2026-01-01T00:00:00"}),
        ("int", {"kind": "range", "minimum": False}),
        ("boolean", {"kind": "enum", "values": [1]}),
        ("int", {"kind": "range"}),
    ],
)
def test_invalid_constraint(base, constraint):
    with pytest.raises(ValidationError):
        ValueType(description="Test", base_type=base, constraints=[constraint])


@pytest.mark.parametrize(
    ("base", "constraint", "valid", "invalid"),
    [
        ("string", {"kind": "uuid"}, "cb82f151-dd15-4b67-bdbd-d32c51486faf", "extra-cb82f151-dd15-4b67-bdbd-d32c51486faf"),
        ("string", {"kind": "regex", "pattern": "A[0-9]+"}, "A9", "XA9"),
        ("string", {"kind": "length", "minimum": 2, "maximum": 2}, "Å2", "Å"),
        ("int", {"kind": "range", "minimum": 10, "maximum": 30}, 30, 31),
        ("boolean", {"kind": "enum", "values": [False]}, False, True),
        ("decimal", {"kind": "enum", "values": ["1.230", "1.24001"]}, Decimal("1.23"), Decimal("1.24")),
        ("decimal", {"kind": "range", "minimum": "0.00000000000000000000000000000001"}, Decimal("0.01"), Decimal("0.00")),
        (
            "instant",
            {"kind": "range", "minimum": "2026-02-01T01:00:00+01:00"},
            datetime.fromisoformat("2026-02-01T00:00:00Z"),
            datetime.fromisoformat("2026-01-31T23:59:59Z"),
        ),
    ],
)
def test_batch_constraints_ignore_nulls_and_report_violating_key(base, constraint, valid, invalid):
    definition = ValueType(description="Test", base_type=base, constraints=[constraint])
    rule = FieldRule(property="Lot.measurement", value_type="Example@1", column="actual", definition=definition)
    batch = pa.record_batch({"id": ["a", "b", "c"], "actual": [valid, None, invalid]})
    validate_batch(batch.slice(0, 2), [rule], "id")
    with pytest.raises(ValueError, match=r"Lot.measurement violates Example@1 .*id='c'"):
        validate_batch(batch, [rule], "id")
