'''Query one immutable Iceberg output. Only validated names and fixed operators enter the query plan.'''

from datetime import datetime
from decimal import Decimal

import duckdb
import pyarrow as pa
from fastapi import HTTPException
from pyiceberg.expressions import (
    AlwaysTrue,
    And,
    BooleanExpression,
    EqualTo,
    GreaterThan,
    GreaterThanOrEqual,
    In,
    LessThan,
    LessThanOrEqual,
    NotEqualTo,
)
from pyiceberg.table import DataScan, Table

from ontology.model import PipelineDefinition, Snapshot
from src.schemas.ontology.publication import ChartQuery, Comparison, PublicationExtract, Selection
from src.schemas.ontology.run import RowsRead
from src.schemas.ontology.values import exact_decimal, parse_scalar

MAX_EXTRACT_BYTES = 32 * 1024 * 1024
COMPARISONS = {"eq": EqualTo, "ne": NotEqualTo, "gt": GreaterThan, "gte": GreaterThanOrEqual, "lt": LessThan, "lte": LessThanOrEqual}


class PublicationReader:
    '''Use the table identity, snapshot and pipeline definition captured for the selected run.'''

    def __init__(self, run_id: int, definition: PipelineDefinition, snapshot: Snapshot, table: Table, columns: dict[str, str] | None = None):
        self.run_id = run_id
        self.definition = definition
        self.snapshot = snapshot
        self.table = table
        self.columns = columns if columns is not None else {name: name for name in definition.output.fields}

    def linked_refs(self, field: str, ref: str, other: str, after: str | None, limit: int) -> list[str]:
        '''Read one side of a validated pair or foreign key. Order before limiting the page.'''
        predicate: BooleanExpression = EqualTo(field, ref)
        if after is not None:
            predicate = And(predicate, GreaterThan(other, after))
        scan = self.table.scan(snapshot_id=self.snapshot.snapshot_id, selected_fields=(other,), row_filter=predicate)
        config = {"threads": 2, "memory_limit": "256MB", "enable_external_access": False}
        with scan.to_arrow_batch_reader() as reader, duckdb.connect(config=config) as db:
            db.register("edges", reader)
            return [row[0] for row in db.execute("SELECT * FROM edges ORDER BY 1 LIMIT ?", [limit]).fetchall()]

    def objects(self, refs: list[str], key: str = "ref") -> list[dict]:
        '''Fetch all targets for this page in one scan and restore reference order.'''
        if not refs:
            return []
        scan = self.table.scan(snapshot_id=self.snapshot.snapshot_id, row_filter=In(key, refs), limit=len(refs))
        rows = {row[key]: row for row in scan.to_arrow().to_pylist()}
        if rows.keys() != set(refs):
            raise HTTPException(409, "A linked object is missing from the current publication")
        return [rows[ref] for ref in refs]

    def query(self, body: ChartQuery) -> RowsRead:
        if body.aggregates:
            rows = self._aggregate(body)
        else:
            fields = body.fields or list(self.columns)
            scan = self._scan(body, fields, body.limit + 1)
            rows = scan.to_arrow().select([self.columns[f] for f in fields]).rename_columns(fields).to_pylist()
        return RowsRead(run_id=self.run_id, rows=rows[: body.limit], truncated=len(rows) > body.limit)

    def extract(self, body: PublicationExtract) -> memoryview:
        '''Finish the bounded IPC stream before sending headers so failures never look like complete results.'''
        fields = body.fields or list(self.columns)
        scan = self._scan(body, fields, body.limit + 1)
        sink = pa.BufferOutputStream()
        count = 0
        with scan.to_arrow_batch_reader() as reader:
            schema = pa.schema([reader.schema.field(self.columns[name]).with_name(name) for name in fields])
            with pa.ipc.new_stream(sink, schema) as writer:
                for batch in reader:
                    count += batch.num_rows
                    if count > body.limit:
                        raise HTTPException(413, "Too many rows for this extract. Narrow the selection.")
                    batch = batch.select([self.columns[f] for f in fields]).rename_columns(fields)
                    if sink.tell() + batch.nbytes > MAX_EXTRACT_BYTES:
                        raise HTTPException(413, "Extract exceeds the byte limit. Narrow the selection.")
                    writer.write_batch(batch)
        if sink.tell() > MAX_EXTRACT_BYTES:
            raise HTTPException(413, "Extract exceeds the byte limit. Narrow the selection.")
        return memoryview(sink.getvalue())

    def _scan(self, body: Selection, fields: list[str], limit: int | None = None) -> DataScan:
        if len(set(fields)) != len(fields) or set(fields) - self.columns.keys():
            raise HTTPException(422, "Select distinct fields from the published output")
        return self.table.scan(snapshot_id=self.snapshot.snapshot_id, selected_fields=tuple(self.columns[f] for f in fields), row_filter=self._to_predicate(body), limit=limit)

    def _aggregate(self, body: ChartQuery) -> list[dict]:
        '''Filter before grouping, then limit result groups. Never aggregate a row preview.'''
        groups = list(body.group_by)
        if len(set(groups)) != len(groups) or any(self.columns.get(g) in self.definition.measures for g in groups):
            raise HTTPException(422, "Group by distinct dimensions")
        fields = list(groups)
        columns = [f'"{self.columns.get(name)}" AS "{name}"' for name in groups]
        for alias, aggregate in body.aggregates.items():
            name = aggregate.field
            if name is None:
                expression = "count(*)"
            else:
                if name not in fields:
                    fields.append(name)
                column = f'"{self.columns.get(name)}"'
                if aggregate.op == "sum":
                    if self.columns.get(name) not in self.definition.measures:
                        raise HTTPException(422, "Only declared integer measures can be summed")
                    expression = f"CASE WHEN count({column}) = count(*) THEN sum({column}) END"
                elif aggregate.op == "count_distinct":
                    expression = f"count(DISTINCT {column})"
                elif aggregate.op == "min":
                    expression = f"min({column})"
                else:
                    expression = f"max({column})"
            columns.append(f'{expression} AS "{alias}"')
        scan = self._scan(body, fields or [next(iter(self.columns))])
        sql = f"SELECT {', '.join(columns)} FROM published"
        if groups:
            positions = ", ".join(str(i + 1) for i in range(len(groups)))
            sql += f" GROUP BY {positions} ORDER BY {positions}"
        config = {"threads": 2, "memory_limit": "256MB", "enable_external_access": False}
        with scan.to_arrow_batch_reader() as reader, duckdb.connect(config=config) as db:
            db.execute("SET TimeZone = 'UTC'")
            db.register("published", reader)
            try:
                result = db.execute(sql + " LIMIT ?", [body.limit + 1])
                names = [column[0] for column in result.description]
                return [dict(zip(names, row, strict=True)) for row in result.fetchall()]
            except duckdb.OutOfMemoryException as error:
                raise HTTPException(413, "Too many groups. Narrow the selection.") from error

    def _to_predicate(self, body: Selection) -> BooleanExpression:
        '''Filters must match declared field types and timestamps need an explicit offset.'''
        predicate = AlwaysTrue()
        comparisons = [Comparison(field=k, op="eq", value=v) for k, v in body.equals.items()]
        for condition in comparisons + body.filters:
            name, value = condition.field, condition.value
            if name not in self.columns:
                raise HTTPException(422, f"Unknown field or incompatible filter for {name}")
            kind = self.definition.output.fields[self.columns[name]]
            if kind == "instant" and isinstance(value, str):
                try:
                    value = datetime.fromisoformat(value)
                    if value.tzinfo is None:
                        raise ValueError("Missing time zone")
                except ValueError as error:
                    raise HTTPException(422, f"Expected ISO timestamp with offset for {name}") from error
            if kind == "decimal":
                try:
                    field = self.table.schema().find_field(self.columns[name]).field_type
                    value = exact_decimal(parse_scalar(kind, value), field.precision, field.scale)
                except ValueError as error:
                    raise HTTPException(422, f"Expected an exact decimal for {name}") from error
            if type(value) is not {"decimal": Decimal, "instant": datetime, "int": int, "string": str, "boolean": bool}.get(kind):
                raise HTTPException(422, f"Unknown field or incompatible filter for {name}")
            if type(value) is int and not -(2**63) <= value < 2**63:
                raise HTTPException(422, f"Integer filter out of range for {name}")
            if condition.op not in {"eq", "ne"} and kind not in {"int", "decimal", "instant"}:
                raise HTTPException(422, "Range filters require a number or instant")
            predicate = And(predicate, COMPARISONS[condition.op](self.columns[name], value))
        return predicate
