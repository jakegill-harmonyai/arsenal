"""The generator consumes a local Iceberg schema with stable field IDs."""

import json
from pathlib import Path

import polars as pl
import pytest

from industrialize.ontology.pipelines.codegen import generate, generate_types, main


def contract(dtype: str = "decimal(13, 4)", alias: str = "reading") -> bytes:
    return json.dumps(
        {
            "measurements": {
                "id": "raw.measurements",
                "columns": "Measurements",
                "aliases": {"raw value": alias},
                "iceberg": {
                    "type": "struct",
                    "schema-id": 7,
                    "identifier-field-ids": [2],
                    "fields": [
                        {"id": 9, "name": "raw value", "type": dtype, "required": False},
                        {"id": 2, "name": "logged_at", "type": "timestamptz", "required": True},
                    ],
                },
            },
        }
    ).encode()


def test_pinned_field_metadata_and_types() -> None:
    code = generate(contract())
    assert code == generate(contract())
    compile(code, "measurements.py", "exec")
    assert "reading: Column[Decimal | None]" in code
    assert "'raw value', 9, pl.Decimal(13, 4), False" in code
    assert "logged_at: Column[datetime]" in code
    assert 'pl.Datetime("us", "UTC")' in code
    assert "Source('raw.measurements', 7, Measurements(), key=('logged_at',))" in code


@pytest.mark.parametrize("alias", ["class", "a; b", "_private", "logged_at"])
def test_rejects_invalid_or_colliding_aliases(alias: str) -> None:
    with pytest.raises(ValueError):
        generate(contract(alias=alias))


def test_unknown_types_are_never_widened_to_strings() -> None:
    with pytest.raises(ValueError, match="Unsupported Iceberg type"):
        generate(contract("uuid"))


def test_a_step_can_hold_the_lists_a_model_returns() -> None:
    parts = pl.List(pl.Struct({"name": pl.String(), "quantity": pl.Decimal(12, 4)}))
    code = generate_types({"read_parts": pl.Schema({"parts": parts, "weights": pl.List(pl.Decimal(9, 2))})})
    compile(code, "steps.py", "exec")
    assert "parts: Column[list[dict[str, object]] | None]" in code
    assert "pl.List(pl.Struct({'name': pl.String(), 'quantity': pl.Decimal(12, 4)}))" in code
    assert "from decimal import Decimal" in code


def test_stale_check_never_rewrites_the_generated_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pin = tmp_path / "raw.json"
    module = pin.with_suffix(".py")
    pin.write_bytes(contract())
    monkeypatch.setattr("sys.argv", ["ontology-inputs", str(pin)])
    main()
    original = module.read_bytes()
    monkeypatch.setattr("sys.argv", ["ontology-inputs", str(pin), "--check"])
    main()
    pin.write_bytes(contract("decimal(15, 4)"))
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code != 0
    assert module.read_bytes() == original


def test_never_overwrite_user_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pin = tmp_path / "orders.json"
    pin.write_bytes(contract())
    target = pin.with_suffix(".py")
    target.write_text("def orders(): ...")
    monkeypatch.setattr("sys.argv", ["ontology-inputs", str(pin)])
    with pytest.raises(SystemExit):
        main()
    assert target.read_text() == "def orders(): ..."
