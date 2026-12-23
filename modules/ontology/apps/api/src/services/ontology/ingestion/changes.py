"""Stage an immutable event journal and a keyed current table under one sync claim."""

import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pyarrow as pa
from pyiceberg.catalog import Catalog
from pyiceberg.exceptions import NoSuchTableError
from pyiceberg.expressions import And, EqualTo, In, Or
from pyiceberg.table import Table, Transaction
from sqlalchemy.orm import Session

from ontology.connectors import SourceError
from src.lib.db.session import get_engine
from src.models.ontology.batches import ChangeBatch
from src.models.ontology.model import OntologySync
from src.models.ontology.sources import SourceVersion
from src.schemas.ontology.batches import BatchWrite

from .batches import checkpoint_batch, journal_name

OWNER = "shipyard.sync-owner"
REQUEST = "shipyard.extraction"
APPLIED = "shipyard.applied-events"
JOURNAL = pa.schema(
    [
        ("batch_id", pa.large_string()),
        ("extraction_id", pa.large_string()),
        ("position", pa.int64()),
        ("key", pa.large_string()),
        ("revision", pa.int64()),
        ("op", pa.large_string()),
        ("row", pa.large_string()),
        ("applied", pa.bool_()),
    ]
)


@dataclass(frozen=True)
class PreparedBatch:
    journal: Transaction | Table
    current: Transaction | Table


def _value(field: pa.Field, value):
    kind = field.type
    if value is None and field.nullable:
        return None
    if pa.types.is_timestamp(kind) and isinstance(value, str):
        stamp = datetime.fromisoformat(value)
        if bool(stamp.tzinfo) == bool(kind.tz):
            return stamp.astimezone(UTC) if stamp.tzinfo else stamp
    if pa.types.is_decimal(kind) and type(value) in (int, str):
        number = Decimal(value)
        if number.is_finite():
            return number
    if pa.types.is_integer(kind) and type(value) is int:
        return value
    if pa.types.is_floating(kind) and type(value) in (int, float) and math.isfinite(value):
        return value
    if pa.types.is_boolean(kind) and type(value) is bool:
        return value
    if (pa.types.is_string(kind) or pa.types.is_large_string(kind)) and isinstance(value, str):
        return value
    raise SourceError(f"Invalid value for column {field.name}")


def _decode(body: BatchWrite, schema: pa.Schema, keys: list[str]):
    records = []
    identities = {}
    for event in body.events:
        expected = set(keys if event.op == "delete" else schema.names)
        if event.row.keys() != expected or any(event.row[name] is None for name in keys):
            raise SourceError("A put needs the complete row. A delete needs exactly the non-null key columns")
        try:
            row = {name: _value(schema.field(name), value) for name, value in event.row.items()}
            row = pa.Table.from_pylist([row], schema=pa.schema([schema.field(name) for name in row])).to_pylist()[0]
        except (ValueError, TypeError, OverflowError, InvalidOperation) as error:
            raise SourceError("Row does not match the raw table types") from error
        key = tuple(row[name] for name in keys)
        if any(type(value) not in (str, int, datetime) for value in key):
            raise SourceError("Change keys must be strings, integers or timestamps")
        token = json.dumps(key, default=str, separators=(",", ":"))
        identities[token] = key
        records.append((event, token, row))
    return identities, records


def _where(keys, identities):
    if len(keys) == 1:
        return In(keys[0], [key[0] for key in identities])
    return Or(*(And(*(EqualTo(name, item) for name, item in zip(keys, key, strict=True))) for key in identities))


def _existing(table: Table, batch: ChangeBatch, keys: list[str], identities) -> set:
    # Establish uniqueness once at handoff. Subsequent writes can only replace known keys.
    if batch.after_position == 0:
        baseline = table.scan(snapshot_id=batch.base_id, selected_fields=tuple(keys)).to_arrow()
        if any(column.null_count for column in baseline.columns) or len(baseline.group_by(keys).aggregate([])) != len(baseline):
            raise SourceError("The baseline requires unique, non-null natural keys")
    selected = table.scan(snapshot_id=batch.base_id, selected_fields=tuple(keys), row_filter=_where(keys, identities.values())).to_arrow()
    return {tuple(record[name] for name in keys) for record in selected.to_pylist()}


def _committed(table: Table | None, request: str) -> bool:
    head = table.current_snapshot() if table else None
    return bool(head and head.summary and head.summary.get(REQUEST) == request)


def prepare_batch(catalog: Catalog, sync: OntologySync, table: Table, run_id: int, path: Path) -> PreparedBatch:
    body = BatchWrite.model_validate_json(path.read_bytes())
    request = str(body.batch_id)
    with Session(get_engine()) as session:
        batch = session.get(ChangeBatch, run_id)
        definition = session.get(SourceVersion, batch.definition_id)
        previous = checkpoint_batch(session, sync)
    if batch.base_id != sync.checkpoint["snapshot_id"] or batch.after_position != (previous.through_position if previous else 0):
        raise SourceError("Committed batch position changed")
    try:
        journal = catalog.load_table(journal_name(sync))
    except NoSuchTableError:
        journal = None
    if journal and journal.properties.get(OWNER) != str(sync.owner):
        raise SourceError("Change journal belongs to another writer")
    if previous and (not journal or str(journal.metadata.table_uuid) != previous.journal_uuid or not journal.snapshot_by_id(previous.journal_id)):
        raise SourceError("Prior journal snapshot is unavailable")
    if _committed(table, request):
        if not _committed(journal, request):
            raise SourceError("Current data cannot be reconciled with its journal")
        return PreparedBatch(journal, table)
    if not table.current_snapshot() or table.current_snapshot().snapshot_id != batch.base_id:
        raise SourceError("Raw head differs from the committed baseline")
    keys = definition.natural_key
    schema = table.schema().as_arrow()
    identities, records = _decode(body, schema, keys)
    existing = _existing(table, batch, keys, identities)
    latest = {}
    if previous:
        history = journal.scan(snapshot_id=previous.journal_id, row_filter=In("key", list(identities)), selected_fields=("key", "revision"))
        for rows in history.to_arrow_batch_reader():
            for item in rows.to_pylist():
                token = item["key"]
                latest[token] = max(item["revision"], latest.get(token, 0))

    changes = {}
    entries = []
    applied = 0
    for event, token, row in records:
        wins = event.revision > latest.get(token, 0)
        if event.revision == latest.get(token):
            raise SourceError("A key revision cannot be reused in another event")
        if wins:
            insert_only = definition.update_mode == "append" or definition.correction_policy == "none"
            if insert_only and (token in latest or identities[token] in existing):
                raise SourceError("Insert-only feed cannot change an existing key")
            latest[token] = event.revision
            changes[token] = None if event.op == "delete" else row
            applied += 1
        entries.append(
            {
                "batch_id": request,
                "extraction_id": str(body.extraction_id),
                "position": event.position,
                "key": token,
                "revision": event.revision,
                "op": event.op,
                "row": json.dumps(event.row, sort_keys=True),
                "applied": wins,
            }
        )

    props = {REQUEST: request, APPLIED: str(applied)}
    if _committed(journal, request):
        staged = journal
    else:
        if previous and journal.current_snapshot().snapshot_id != previous.journal_id:
            raise SourceError("Journal head differs from the registered snapshot")
        if journal:
            if not previous:
                raise SourceError("Unregistered change journal")
            staged = journal.transaction()
        else:
            catalog.create_namespace_if_not_exists("history")
            staged = catalog.create_table_transaction(journal_name(sync), schema=JOURNAL, properties={OWNER: str(sync.owner), "format-version": "2"})
        staged.append(pa.Table.from_pylist(entries, schema=JOURNAL), snapshot_properties=props)
    replacements = pa.Table.from_pylist([row for row in changes.values() if row is not None], schema=schema)
    current = table.transaction()
    replaced = [identities[token] for token in changes if identities[token] in existing]
    if replaced:
        current.overwrite(replacements, overwrite_filter=_where(keys, replaced), snapshot_properties=props)
    else:
        current.append(replacements, snapshot_properties=props)
    return PreparedBatch(staged, current)


def commit_journal(session: Session, run_id: int, staged: PreparedBatch, request: str) -> ChangeBatch:
    journal = staged.journal if isinstance(staged.journal, Table) else staged.journal.commit_transaction()
    if not _committed(journal, request):
        raise SourceError("Journal commit could not be verified")
    batch = session.get(ChangeBatch, run_id)
    batch.journal_uuid = str(journal.metadata.table_uuid)
    batch.journal_id = journal.current_snapshot().snapshot_id
    batch.applied_count = int(journal.current_snapshot().summary[APPLIED])
    return batch
