"""Answer what a transform asks a language model. Each distinct question reaches the provider once."""

import hashlib
import json
import logging
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.lib.db.session import get_engine
from src.models.ontology.answers import ModelAnswer

logger = logging.getLogger(__name__)

CONCURRENT = 8


@dataclass(frozen=True)
class Answer:
    """The model's text, or why it refused this one input."""

    text: str | None
    error: str | None = None
    usage: dict = field(default_factory=dict)


# Ask one question about one text. It raises when the model cannot be reached, and nothing is saved for that text.
# A question names its model and prompt, and either the schema of a written answer or the options of a choice.
Provider = Callable[[dict, str], Answer]


def _key(question: dict, text: str) -> str:
    """Cover everything the model reads. Any change to it is a new question."""
    return hashlib.sha256(json.dumps([question, text], sort_keys=True).encode()).hexdigest()


class Answers:
    """One run's questions. A saved answer needs no provider, so a replay works without a key."""

    def __init__(self, run_id: int, models: list[str], provider: Provider | None):
        self.run_id = run_id
        self.models = models
        self.provider = provider
        # A model that failed is not tried again in this run, so its retries slow one question and not every question.
        self.failed: dict[str, Exception] = {}

    def __call__(self, questions: dict) -> list[dict]:
        # The key leaves the fallbacks out, so changing them never asks an answered question again.
        question = {name: value for name, value in questions.items() if name not in ("inputs", "fallback_models")}
        models = [question["model"], *questions.get("fallback_models", [])]
        for model in models:
            if model not in self.models:
                raise ValueError(f"The pipeline definition does not name the model {model}")
        keys = {text: _key(question, text) for text in questions["inputs"]}
        with Session(get_engine()) as session:
            saved = self._saved(session, keys)
            if missing := [text for text in keys if text not in saved]:
                if self.provider is None:
                    raise ValueError(f"{len(missing)} questions for {models[0]} have no saved answer, and this installation has no model provider")
                for text, (model, answer) in self._ask(question, models, missing):
                    self._save(session, keys[text], model, text, answer)
                saved = self._saved(session, keys)
        return [saved[text] for text in keys]

    @staticmethod
    def _saved(session: Session, keys: dict[str, str]) -> dict[str, dict]:
        rows = {
            row.key: {"answer": row.answer, "error": row.error}
            for row in session.scalars(select(ModelAnswer).where(ModelAnswer.key.in_(keys.values())))
        }
        # No connection stays in a transaction while a model works.
        session.commit()
        return {text: rows[key] for text, key in keys.items() if key in rows}

    def _first(self, question: dict, models: list[str], text: str) -> tuple[str, Answer]:
        """Answer with the first model that is available, and say which one it was."""
        for model in models:
            if model in self.failed:
                continue
            try:
                return model, self.provider(question | {"model": model}, text)
            except (TimeoutError, ValueError) as error:
                logger.warning("%s is unavailable. %s", model, error)
                self.failed[model] = error
        errors = [self.failed[model] for model in models]
        # Waiting can help only a model that timed out, and the worker tries that run again.
        raise next((error for error in errors if isinstance(error, TimeoutError)), None) or ValueError(" ".join(dict.fromkeys(map(str, errors))))

    def _ask(self, question: dict, models: list[str], texts: list[str]) -> Iterator[tuple[str, tuple[str, Answer]]]:
        """Yield every answer that arrives, then raise the first failure. No new question starts after one."""
        # The first question alone fills the provider's prompt cache. The rest then read it.
        yield texts[0], self._first(question, models, texts[0])
        failures = []

        def ask(text: str) -> tuple[str, Answer] | None:
            if failures:
                return None
            try:
                return self._first(question, models, text)
            except Exception as error:  # noqa: BLE001 - raised below, once the calls already under way are saved
                failures.append(error)
                return None

        with ThreadPoolExecutor(CONCURRENT) as pool:
            calls = {pool.submit(ask, text): text for text in texts[1:]}
            for call in as_completed(calls):
                if answer := call.result():
                    yield calls[call], answer
        if failures:
            raise failures[0]

    def _save(self, session: Session, key: str, model: str, text: str, answer: Answer) -> None:
        """Two runs may ask the same question at once. Both use whichever answer was saved first."""
        row = {"key": key, "run_id": self.run_id, "model": model, "input": text, "answer": answer.text, "error": answer.error, "usage": answer.usage}
        session.execute(insert(ModelAnswer).values(row).on_conflict_do_nothing())
        session.commit()
