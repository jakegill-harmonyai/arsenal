"""Decorated functions stay callable and carry their own input declarations."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from inspect import Parameter as Argument
from inspect import signature
from types import MappingProxyType
from typing import Any, get_args, get_origin, get_type_hints

import polars as pl
from ontology.model import Name
from pydantic import TypeAdapter

from .inputs import Input, Parameter, PendingColumns, Source, class_name
from .models import Model

_NAME = TypeAdapter(Name)


@dataclass(frozen=True)
class Transform[**P]:
    id: str
    inputs: Mapping[str, Source[object]]
    parents: Mapping[str, Transform[...]]
    function: Callable[P, pl.LazyFrame]
    parameters: Mapping[str, Parameter[Any]] = field(default_factory=dict)
    models: Mapping[str, Model] = field(default_factory=dict)

    def __call__(self, *args: P.args, **kwargs: P.kwargs) -> pl.LazyFrame:
        bound = signature(self.function).bind(*args, **kwargs)
        for name, source in self.inputs.items():
            supplied = bound.arguments[name]
            if not isinstance(supplied, Input) or supplied.source != source:
                raise TypeError(f"{self.id}.{name} requires an input bound to {source.id}")
        for name, parameter in self.parameters.items():
            parameter.check(bound.arguments[name])
        for name, model in self.models.items():
            if bound.arguments[name] != model:
                raise TypeError(f"{self.id}.{name} requires the model {model.id}")
        result = self.function(*args, **kwargs)
        if not isinstance(result, pl.LazyFrame):
            raise TypeError(f"{self.id} must return a Polars LazyFrame")
        return result


def _reads(columns: type, upstream: Transform[...]) -> bool:
    if issubclass(columns, PendingColumns):
        return columns.__name__ == class_name(upstream.id)
    return getattr(columns, "__step_id__", None) == upstream.id


def transform(*, id: str, **inputs: Source[object] | Transform[...] | Parameter[Any] | Model):
    """Bind each named input to a source, an earlier step, a run parameter or a model, without running any of them."""
    _NAME.validate_python(id)
    if all(isinstance(upstream, Parameter | Model) for upstream in inputs.values()):
        raise ValueError("A transform needs at least one named input")

    def decorate[**P](function: Callable[P, pl.LazyFrame]) -> Transform[P]:
        arguments = signature(function).parameters
        if set(arguments) != inputs.keys():
            raise ValueError(f"{id} declares inputs {sorted(inputs)} but accepts {sorted(arguments)}")
        hints = get_type_hints(function)
        sources: dict[str, Source[object]] = {}
        parents: dict[str, Transform[...]] = {}
        parameters: dict[str, Parameter[Any]] = {}
        models: dict[str, Model] = {}
        for name, upstream in inputs.items():
            argument = arguments[name]
            if (
                argument.kind not in (Argument.POSITIONAL_OR_KEYWORD, Argument.KEYWORD_ONLY)
                or argument.default is not Argument.empty
            ):
                raise TypeError(f"{id}.{name} must be a required named parameter")
            hint = hints.get(name)
            if isinstance(upstream, Transform):
                columns = get_args(hint)[0] if get_origin(hint) is Input else None
                if not isinstance(columns, type) or not _reads(columns, upstream):
                    raise TypeError(f"{id}.{name} expects the generated columns for step {upstream.id}")
                parents[name] = upstream
                sources[name] = Source(upstream.id, None, columns())
            elif isinstance(upstream, Source):
                expected = type(upstream.cols)
                if get_origin(hint) is not Input or get_args(hint) != (expected,):
                    raise TypeError(f"{id}.{name} expects Input[{expected.__name__}] for {upstream.id}")
                sources[name] = upstream
            elif isinstance(upstream, Parameter):
                if hint is not upstream.type:
                    raise TypeError(f"{id}.{name} expects {upstream.type.__name__} for parameter {upstream.id}")
                parameters[name] = upstream
            elif isinstance(upstream, Model):
                if hint is not Model:
                    raise TypeError(f"{id}.{name} expects Model for {upstream.id}")
                models[name] = upstream
            else:
                raise TypeError(f"{id}.{name} requires a Source, Transform, Parameter or Model")
        return Transform(
            id,
            MappingProxyType(sources),
            MappingProxyType(parents),
            function,
            MappingProxyType(parameters),
            MappingProxyType(models),
        )

    return decorate
