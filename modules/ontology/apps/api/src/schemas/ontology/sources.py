"""A producer's record and clock conventions, separate from connector execution settings."""

from datetime import datetime
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from ontology.model import Model

Column = Annotated[str, Field(min_length=1, max_length=256, pattern=r"\S")]
Seconds = Annotated[int, Field(gt=0, le=2147483647)]


class SourceDefinition(Model):
    owner: str = Field(min_length=1, max_length=256, pattern=r"\S")
    natural_key: list[Column] = Field(min_length=1, max_length=64)
    update_mode: Literal["snapshot", "append", "changes"]
    correction_policy: Literal["replace", "supersede", "none"]
    timezone: str = Field(default="UTC", max_length=128)
    event_time: Column | None = None
    modified_at: Column | None = None
    valid_from: Column | None = None
    valid_to: Column | None = None
    max_delivery_age_seconds: Seconds | None = None
    max_coverage_age_seconds: Seconds | None = None

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Expected an IANA time zone") from None
        return value

    @model_validator(mode="after")
    def check_roles(self) -> Self:
        if len(set(self.natural_key)) != len(self.natural_key):
            raise ValueError("Natural key fields must be distinct")
        if (self.valid_from is None) != (self.valid_to is None) or self.valid_from and self.valid_from == self.valid_to:
            raise ValueError("Effective intervals require distinct valid_from and valid_to columns")
        if self.update_mode == "append" and self.correction_policy == "replace":
            raise ValueError("An append-only producer cannot replace earlier rows")
        return self

    def check_fields(self, fields: dict[str, str]) -> None:
        for name in self.natural_key:
            if name not in fields:
                raise ValueError(f"Unknown natural key column {name}")
        for name in (self.event_time, self.modified_at, self.valid_from, self.valid_to):
            if name is not None and fields.get(name) != "instant":
                raise ValueError(f"{name} must be an existing timestamp with time zone")


class SourceWrite(SourceDefinition):
    expected_version: int = Field(ge=0, lt=2147483647)
    table_uuid: str = Field(min_length=1, max_length=64)


class SourceVersionRead(SourceDefinition):
    table: str
    table_uuid: str
    version: int
    created_at: datetime


class CoverageWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(gt=0, le=2147483647, strict=True)
    table_uuid: str = Field(min_length=1, max_length=64)
    snapshot_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    complete_through: AwareDatetime


class CoverageRead(CoverageWrite):
    table: str
    recorded_at: datetime


class PinnedSource(BaseModel):
    definition: SourceVersionRead
    complete_through: datetime | None
