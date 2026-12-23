'''Sample records explain how a proposed binding resolves each field.'''

from typing import Any

from pyiceberg.catalog import Catalog
from pyiceberg.expressions import AlwaysFalse, AlwaysTrue, BooleanExpression, EqualTo

from ontology.iceberg import resolve
from ontology.model import Lookup, Snapshot, Source
from src.schemas.ontology.binding import LookupRead, PreviewRowRead

MAX_LOOKUP_ROWS = 2000
MAX_EXAMPLES = 5


class BindingPreview:
    '''A bounded sample of one input. Lookups use the same snapshots and half-open intervals as a full run.'''

    def __init__(self, catalog: Catalog, inputs: dict[str, Snapshot], columns: dict[str, list[str]]) -> None:
        self.catalog = catalog
        self.inputs = inputs
        self.columns = columns

    def query_rows(self, name: str, source: Source, limit: int) -> tuple[list[PreviewRowRead], bool]:
        '''Show source values alongside the fields each rule produced.'''
        records = self._query_records(source.table, AlwaysTrue(), limit + 1)
        rows = [
            PreviewRowRead(source=record, mapped={key: record[col] for key, col in source.columns.items()}, lookups=[]) for record in records[:limit]
        ]
        if rows:
            for index, lookup in enumerate(source.lookups):
                self._query_lookup(rows, lookup, ["sources", name, "lookups", index])
        return rows, len(records) > limit

    # region Helper - Queries

    def _query_records(self, table: str, predicate: BooleanExpression, limit: int) -> list[dict[str, Any]]:
        '''Preview only the columns selected for this snapshot.'''
        ref = self.inputs[table]
        source = resolve(self.catalog, ref)
        return (
            source.scan(snapshot_id=ref.snapshot_id, selected_fields=tuple(self.columns[table]), row_filter=predicate, limit=limit)
            .to_arrow()
            .to_pylist()
        )

    def _query_lookup(self, rows: list[PreviewRowRead], lookup: Lookup, path: list[str | int]) -> None:
        '''A partial candidate set cannot establish a unique match.'''
        predicate = AlwaysFalse()
        keys = {tuple(row.source[key] for key in lookup.match) for row in rows}
        for key in keys:
            if None in key:
                continue
            match = AlwaysTrue()
            for column, value in zip(lookup.match.values(), key, strict=True):
                match = match & EqualTo(column, value)
            predicate = predicate | match

        candidates = self._query_records(lookup.table, predicate, MAX_LOOKUP_ROWS + 1)
        incomplete = len(candidates) > MAX_LOOKUP_ROWS
        for row in rows:
            related = [
                record
                for record in candidates[:MAX_LOOKUP_ROWS]
                if all(row.source[left] is not None and row.source[left] == record[right] for left, right in lookup.match.items())
            ]
            matches = [record for record in related if self._is_effective(row.source, record, lookup)]
            count = None if incomplete else len(matches)
            if count == 1:
                row.mapped.update({key: matches[0][column] for key, column in lookup.columns.items()})
            examples = matches or related
            row.lookups.append(
                LookupRead(path=path, match_count=count, candidates=examples[:MAX_EXAMPLES], truncated=incomplete or len(examples) > MAX_EXAMPLES)
            )

    # endregion

    # region Helper - Reads

    @staticmethod
    def _is_effective(source: dict[str, Any], record: dict[str, Any], lookup: Lookup) -> bool:
        '''At a handoff instant the new assignment applies.'''
        if not lookup.effective:
            return True
        when = lookup.effective
        at, start, end = source[when.at], record[when.start], record[when.end]
        return at is not None and start is not None and start <= at and (end is None or at < end)

    # endregion
