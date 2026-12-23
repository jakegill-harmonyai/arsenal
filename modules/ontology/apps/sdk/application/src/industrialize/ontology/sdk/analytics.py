"""Expose a bounded publication as a parameterized PostgreSQL relation for an existing SQL compiler."""

from __future__ import annotations

from typing import Any

from pydantic_core import to_json
from sqlalchemy import BigInteger, Boolean, DateTime, Numeric, Select, Text, bindparam, cast, column, func, select
from sqlalchemy.dialects.postgresql import JSONB

from .client import Ontology
from .models import Dataset

_TYPES = {"decimal": Numeric(18, 6), "string": Text(), "int": BigInteger(), "instant": DateTime(timezone=True), "boolean": Boolean()}


class PublicationSource:
    """One run per request. Only execution needs the Arrow payload. Never inline it in SQL."""

    def __init__(self, client: Ontology, dataset: Dataset, *, run_id: int | None = None):
        self.dataset = dataset
        self.run_id = run_id if run_id is not None else dataset.run_id
        self.publication = client.publication(dataset.pipeline, run_id=self.run_id)
        self.parameter = f"publication_{self.run_id}"
        self._records: str | None = None

    def select(self) -> Select[Any]:
        payload = cast(bindparam(self.parameter, type_=Text), JSONB)
        columns = [column(name, _TYPES[kind]) for name, kind in self.dataset.output.fields.items()]
        rows = func.jsonb_to_recordset(payload).table_valued(*columns).render_derived(with_types=True)
        return select(rows)

    def records(self) -> str:
        if self._records is None:
            extract = self.publication.extract()
            if self.run_id == self.dataset.run_id and extract.snapshot_id != self.dataset.snapshot_id:
                raise ValueError("Publication snapshot changed")
            if set(extract.table.column_names) != self.dataset.output.fields.keys():
                raise ValueError("Publication columns changed")
            self._records = to_json(extract.table.to_pylist()).decode()
        return self._records
