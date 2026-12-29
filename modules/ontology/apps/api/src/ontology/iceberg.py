'''Resolve Iceberg snapshots and verify their schemas before mapping.'''

import json
from collections import defaultdict
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import TypeAdapter
from pyiceberg.catalog import Catalog, load_catalog
from pyiceberg.table import Table
from pyiceberg.types import BooleanType, DecimalType, FloatType, IntegerType, LongType, StringType, TimestamptzType

from .model import PUBLISHED, Binding, Name, PipelineDefinition, Relation, Snapshot


def open_catalog(home: Path, name: str) -> Catalog:
    '''Local development keeps catalog metadata and data files under one home.'''
    if name != "local":
        return load_catalog(name)
    path = home.resolve()
    return load_catalog(
        "local", type="sql", uri=f"sqlite:///{path / 'catalog.db'}", warehouse=(path / "warehouse").as_uri()
    )


def land(catalog: Catalog, name: str, path: Path) -> Snapshot:
    '''Return the initial snapshot of a new raw table without replacing an existing dataset.'''
    TypeAdapter(Name).validate_python(name)
    with pq.ParquetFile(path) as parquet:
        reader = pa.RecordBatchReader.from_batches(parquet.schema_arrow, parquet.iter_batches())
        catalog.create_namespace_if_not_exists("raw")
        table = catalog.create_table(f"raw.{name}", schema=reader.schema, properties={"format-version": "2"})
        table.append(reader)
        return pin(catalog, f"raw.{name}")


def pin(catalog: Catalog, name: str) -> Snapshot:
    '''Record both the table identity and its current committed version.'''
    table = catalog.load_table(name)
    current = table.current_snapshot()
    if current is None:
        raise ValueError(f"{name} has no committed snapshot")
    return Snapshot(table=name, uuid=str(table.metadata.table_uuid), snapshot_id=current.snapshot_id)


def propose_input(catalog: Catalog, name: str, path: Path) -> None:
    """Add a raw table to a pipeline project's input file for review. Reviewed inputs never change."""
    inputs = path.read_text().rstrip() if path.exists() else "{}"
    if name in {item["id"] for item in json.loads(inputs).values()}:
        raise ValueError(f"{name} is already in {path.name}")
    table = name.rpartition(".")[2]
    schema = json.loads(catalog.load_table(name).schema().model_dump_json())
    # One line per column keeps the review readable.
    columns = ",\n".join("        " + json.dumps(field) for field in schema.pop("fields"))
    details = "".join(f"      {json.dumps(key)}: {json.dumps(value)},\n" for key, value in schema.items())
    entry = (
        f'  "{table}": {{\n    "id": "{name}",\n    "columns": "{"".join(part.capitalize() for part in table.split("_"))}",\n'
        f'    "aliases": {{}},\n    "iceberg": {{\n{details}      "fields": [\n{columns}\n      ]\n    }}\n  }}'
    )
    before = inputs.removesuffix("}").rstrip()
    path.write_text(before + (",\n" if before != "{" else "\n") + entry + "\n}\n")


def resolve(catalog: Catalog, ref: Snapshot) -> Table:
    '''A replay must fail if the table was replaced or its snapshot expired.'''
    table = catalog.load_table(ref.table)
    if str(table.metadata.table_uuid) != ref.uuid:
        raise ValueError(f"{ref.table} has been replaced")
    if table.snapshot_by_id(ref.snapshot_id) is None:
        raise ValueError(f"{ref.table} snapshot {ref.snapshot_id} is no longer available")
    return table


def fields(table: Table, ref: Snapshot) -> dict[str, str]:
    '''Interpret columns using the schema recorded with the snapshot when available.'''
    snapshot = table.snapshot_by_id(ref.snapshot_id)
    schema = table.schemas()[snapshot.schema_id] if snapshot.schema_id is not None else table.schema()
    types = {
        StringType: "string",
        IntegerType: "int",
        DecimalType: "decimal",
        LongType: "int",
        BooleanType: "boolean",
        TimestamptzType: "instant",
        FloatType: "double",
    }
    return {f.name: types.get(type(f.field_type), str(f.field_type)) for f in schema.fields}


def validate_output(catalog: Catalog, ref: Snapshot, spec: Relation) -> None:
    '''Published columns and types must match the pipeline definition exactly.'''
    actual = fields(resolve(catalog, ref), ref)
    if actual != spec.fields:
        raise ValueError(f"output schema mismatch: expected {spec.fields}, received {actual}")


def projection(
    catalog: Catalog, pipeline: PipelineDefinition, binding: Binding, pins: dict[str, Snapshot]
) -> dict[str, list[str]]:
    '''Validate and select the required columns, including join keys and interval bounds.'''
    schemas = {name: fields(resolve(catalog, ref), ref) for name, ref in pins.items()}
    needed = defaultdict(set)

    def require(table: str, column: str, kind: str | None = None) -> str:
        '''Require a compatible type for each field used in the mapping.'''
        actual = schemas[table].get(column)
        if actual is None:
            raise ValueError(f"missing column {table}.{column}")
        if kind and actual != kind:
            raise ValueError(f"{table}.{column} expected {kind}, got {actual}")
        needed[table].add(column)
        return actual

    for name, src in binding.sources.items():
        expected = pipeline.inputs[name].fields
        for key, column in src.columns.items():
            require(src.table, column, expected[key])
        for lookup in src.lookups:
            for left, right in lookup.match.items():
                kind = require(src.table, left)
                if kind not in {"int", "string"}:
                    raise ValueError(f"{name} lookup keys must be strings or integers")
                require(lookup.table, right, kind)
            if when := lookup.effective:
                require(src.table, when.at, "instant")
                require(lookup.table, when.start, "instant")
                require(lookup.table, when.end, "instant")
            for key, column in lookup.columns.items():
                require(lookup.table, column, expected[key])
    return {name: sorted(columns) for name, columns in needed.items()}


def tables(binding: Binding) -> list[str]:
    '''Lookup tables need the same snapshot guarantees as primary sources.'''
    return sorted({t.table for source in binding.sources.values() for t in [source, *source.lookups]})


def is_publication(name: str) -> bool:
    '''A run also pins results of other pipelines. Only the remaining names are tables that a sync delivers.'''
    return name.startswith((PUBLISHED, "link:"))


def raw_tables(binding: Binding) -> list[str]:
    return [name for name in tables(binding) if not is_publication(name)]
