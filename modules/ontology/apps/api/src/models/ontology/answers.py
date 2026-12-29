"""What a language model answered, kept because asking again can give a different answer."""

from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.lib.db.base import Base


class ModelAnswer(Base):
    """One answer per distinct question. A run that asks it again reads the saved one, so a replay sees the same text."""

    __tablename__ = "ontology_model_answers"
    __table_args__ = (
        CheckConstraint("(answer IS NULL) <> (error IS NULL)", name="answer_or_error"),
        Index("ix_answer_run", "run_id"),
    )

    # A digest of the model asked, prompt, answer schema and input.
    key: Mapped[str] = mapped_column(primary_key=True)
    # The run that asked first, and paid for it.
    run_id: Mapped[int] = mapped_column(ForeignKey("ontology_runs.id"))
    # The model that answered. This is a fallback when the model asked was unavailable.
    model: Mapped[str]
    input: Mapped[str]
    answer: Mapped[str | None]
    error: Mapped[str | None]
    usage: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
