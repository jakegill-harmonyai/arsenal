'''Editors can save partial mappings before all sources and columns are known.'''

from datetime import datetime

from pydantic import Field

from ontology.model import Lookup, Model, Name, TableName


class DraftSource(Model):
    table: TableName | None = None
    columns: dict[Name, Name] = Field(default_factory=dict)
    lookups: list[Lookup] = Field(default_factory=list)


class DraftWrite(Model):
    revision: int = Field(ge=0)
    base_binding_id: int | None = Field(default=None, gt=0)
    sources: dict[Name, DraftSource]


class DraftRead(DraftWrite):
    pipeline: str
    amended_at: datetime
