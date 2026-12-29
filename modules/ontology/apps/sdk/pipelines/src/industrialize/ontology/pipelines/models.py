"""Ask a language model from an ordinary transform. The runner holds the key and makes every call."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from types import NoneType, UnionType
from typing import Annotated, Any, Literal, NotRequired, TypedDict, Union, get_args, get_origin

import polars as pl
from pydantic import BaseModel, ValidationError


class Questions(TypedDict):
    """One prompt about many inputs. Equal inputs appear once."""

    model: str
    # The runner tries these in order when the model is unavailable.
    fallback_models: NotRequired[list[str]]
    prompt: str
    # The shape of a written answer, or the options of a choice.
    schema: NotRequired[dict[str, Any]]
    options: NotRequired[dict[str, str]]
    inputs: list[str]


class Reply(TypedDict):
    """The model's JSON text, or why this one input has none. A choice is each option's probability."""

    answer: str | None
    error: str | None


# A runner answers every input in order. It raises when the model cannot be reached, and the run stops.
Ask = Callable[[Questions], list[Reply]]


@dataclass(frozen=True)
class Model:
    """A language model named in reviewed code, so a different model is a reviewed change."""

    id: str
    # Tried in order when the model is unavailable or the account does not allow it. Name other providers.
    fallback_models: Sequence[str] = ()
    runner: Ask | None = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        if isinstance(self.fallback_models, str) or len({self.id, *self.fallback_models}) <= len(self.fallback_models):
            raise ValueError(f"Give {self.id} a list of different fallback models")
        object.__setattr__(self, "fallback_models", tuple(self.fallback_models))

    def bind(self, runner: Ask | None) -> Model:
        return replace(self, runner=runner)

    def ask(self, prompt: str, about: pl.Expr, answer: type[BaseModel]) -> pl.Expr:
        """Ask one question per row and return a struct of answer and error.

        About is the text, or the struct of named fields, that the model reads.
        A null row is not asked. An answer that breaks the answer type is null
        with its error, and never stops the other rows.
        """
        question = self._question(prompt)
        schema = _json_schema(answer)
        dtype = pl.Struct({"answer": _dtype(answer), "error": pl.String()})

        def read(rows: pl.Series) -> pl.Series:
            texts = [None if row is None else _text(row) for row in rows.to_list()]
            inputs = list(dict.fromkeys(text for text in texts if text is not None))
            replies: list[Reply] = []
            if inputs:
                if self.runner is None:
                    raise ValueError(f"No runner answers for {self.id}")
                replies = self.runner({**question, "schema": schema, "inputs": inputs})
            by_text = {text: _check(answer, reply) for text, reply in zip(inputs, replies, strict=True)}
            return pl.Series(rows.name, [None if text is None else by_text[text] for text in texts], dtype)

        return about.map_batches(read, return_dtype=dtype)

    def choose(self, prompt: str, about: object, options: dict[str, str]) -> dict[str, float]:
        """Weigh one thing against named options and return the probability of each.

        This needs a decision model. Call it inside map_batches, where one choice
        can depend on the choices before it. An unusable answer is empty.
        """
        if self.runner is None:
            raise ValueError(f"No runner answers for {self.id}")
        (reply,) = self.runner({**self._question(prompt), "options": options, "inputs": [_text(about)]})
        weighed = json.loads(reply["answer"]) if reply["answer"] else {}
        return {option: float(weighed[option]) for option in options if option in weighed}

    def _question(self, prompt: str) -> Questions:
        question = Questions(model=self.id, prompt=prompt, inputs=[])
        if self.fallback_models:
            question["fallback_models"] = list(self.fallback_models)
        return question


def _check(answer: type[BaseModel], reply: Reply) -> dict[str, Any]:
    if reply["answer"] is None:
        return {"answer": None, "error": reply["error"] or "The model gave no answer"}
    try:
        parsed = answer.model_validate_json(reply["answer"], strict=True)
    except ValidationError as exc:
        reasons = [": ".join([*map(str, error["loc"]), error["msg"]]) for error in exc.errors()]
        return {"answer": None, "error": "; ".join(reasons)}
    return {"answer": parsed.model_dump(mode="json"), "error": None}


def _text(row: object) -> str:
    return row if isinstance(row, str) else json.dumps(_plain(row), ensure_ascii=False, allow_nan=False)


def _plain(value: object) -> object:
    if isinstance(value, dict):
        return {name: _plain(item) for name, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, Decimal):
        # A model reads 12, not 12.000000. Scale carries no meaning in a prompt.
        return int(value) if value == value.to_integral_value() else float(value)
    return value.isoformat() if isinstance(value, date) else value


_SCALARS: dict[type, pl.DataType] = {str: pl.String(), bool: pl.Boolean(), int: pl.Int64(), float: pl.Float64()}


def _dtype(annotation: Any) -> pl.DataType:
    """Resolve an answer type to columns, so planning never needs the model."""
    origin, args = get_origin(annotation), get_args(annotation)
    if origin is Annotated:
        return _dtype(args[0])
    if origin in (Union, UnionType) and len(args) == 2 and NoneType in args:
        return _dtype(next(arg for arg in args if arg is not NoneType))
    if origin is Literal and len(kinds := {type(arg) for arg in args}) == 1:
        return _dtype(kinds.pop())
    if origin is list:
        return pl.List(_dtype(args[0]))
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return pl.Struct({name: _dtype(item.annotation) for name, item in annotation.model_fields.items()})
    if annotation in _SCALARS:
        return _SCALARS[annotation]
    raise TypeError(f"An answer cannot hold {annotation}. Use str, int, float, bool, Literal, list or another model")


def _json_schema(answer: type[BaseModel]) -> dict[str, Any]:
    """Keep the keywords that providers enforce in strict mode. The answer type itself checks the rest."""
    schema = answer.model_json_schema()
    definitions = schema.get("$defs", {})

    def strict(node: dict[str, Any]) -> dict[str, Any]:
        if "$ref" in node:
            return strict(
                definitions[node["$ref"].removeprefix("#/$defs/")] | {k: node[k] for k in node.keys() - {"$ref"}}
            )
        kept = {key: node[key] for key in ("type", "description", "enum", "const") if key in node}
        if "items" in node:
            kept["items"] = strict(node["items"])
        if "anyOf" in node:
            kept["anyOf"] = [strict(option) for option in node["anyOf"]]
        if "properties" in node:
            kept["properties"] = {name: strict(item) for name, item in node["properties"].items()}
            kept["required"] = list(node["properties"])
            kept["additionalProperties"] = False
        return kept

    return strict(schema)
