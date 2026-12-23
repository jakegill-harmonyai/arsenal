"""The installation reference can change while identity and origin remain stable."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    revision: Mapped[int] = mapped_column(default=1)
    name: Mapped[str]
    purpose: Mapped[str]
    owner: Mapped[str]
    origin: Mapped[str]
    parent_product: Mapped[str | None]
    parent_version: Mapped[str | None]
    product: Mapped[str | None] = mapped_column(unique=True)
    version: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
