"""Registration inputs keep fork provenance separate from a mutable installation reference."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

Product = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]*$", max_length=120)]
Version = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._+-]*$", max_length=128)]
Label = Annotated[str, Field(min_length=1, max_length=150)]


class ApplicationFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: Label
    owner: Label
    purpose: str = Field(min_length=1, max_length=2000)
    product: Product | None = None
    version: Version | None = None

    @model_validator(mode="after")
    def paired_installation(self) -> Self:
        if (self.product is None) != (self.version is None):
            raise ValueError("Supply both the installation name and version or leave both empty")
        return self


class ApplicationCreate(ApplicationFields):
    origin: Literal["installed", "fork", "custom"]
    parent_product: Product | None = None
    parent_version: Version | None = None

    @model_validator(mode="after")
    def check_origin(self) -> Self:
        if self.origin == "installed" and not self.product:
            raise ValueError("An installed application requires the local installation name and version")
        if self.origin == "fork":
            if not self.parent_product or not self.parent_version:
                raise ValueError("A fork requires its parent product and exact release")
            if self.product == self.parent_product:
                raise ValueError("A fork must use its own installation")
        elif self.parent_product or self.parent_version:
            raise ValueError("Only forks have a parent release")
        return self


class ApplicationUpdate(ApplicationFields):
    revision: int = Field(ge=1)


class ApplicationRead(ApplicationFields):
    id: UUID
    origin: Literal["installed", "fork", "custom"]
    parent_product: str | None
    parent_version: str | None
    revision: int
    created_at: datetime
    updated_at: datetime
