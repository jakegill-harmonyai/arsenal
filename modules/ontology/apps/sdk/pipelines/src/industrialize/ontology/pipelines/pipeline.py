"""Local planning and validation. No publication or writes."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from inspect import getdoc
from typing import Any, Self

import polars as pl
from ontology.model import Name, PipelineDefinition, PythonPlan, PythonStep
from pydantic import TypeAdapter

from .contracts import Contract
from .inputs import _PLANNING, Dataset, Parameter, PendingColumns, Previous, Source
from .models import Ask
from .transform import Transform


@dataclass(frozen=True, kw_only=True)
class Output:
    id: str
    source: Transform[...]
    key: tuple[str, ...]
    contract: Contract | None = None

    def __post_init__(self) -> None:
        TypeAdapter(Name).validate_python(self.id)
        TypeAdapter(tuple[Name, ...]).validate_python(self.key)
        if not self.key or len(set(self.key)) != len(self.key):
            raise ValueError(f"{self.id} needs distinct key columns")
        if self.contract and (self.contract.id != self.id or tuple(self.contract.relation.key) != self.key):
            raise ValueError(f"{self.id} disagrees with its pinned contract")

    @classmethod
    def pinned(cls, *, source: Transform[...], contract: Contract) -> Self:
        return cls(id=contract.id, source=source, key=tuple(contract.relation.key), contract=contract)


@dataclass(frozen=True)
class OutputStep:
    step: str
    key: tuple[str, ...]


@dataclass(frozen=True)
class Plan:
    id: str
    steps: dict[str, pl.Schema]
    dependencies: dict[str, dict[str, str]]
    outputs: dict[str, OutputStep]
    sources: dict[str, Source[object]]
    parameters: dict[str, Parameter[Any]]
    models: tuple[str, ...]

    @property
    def datasets(self) -> dict[str, Contract]:
        """The upstream pins, by logical input ID."""
        return {name: source.contract for name, source in self.sources.items() if isinstance(source, Dataset)}

    @property
    def previous(self) -> dict[str, Contract]:
        """The pipeline's own earlier outputs, by logical input ID."""
        return {name: source.contract for name, source in self.sources.items() if isinstance(source, Previous)}

    def propose(
        self, output: str, *, version: int, nullable: tuple[str, ...], units: dict[str, str] | None = None
    ) -> Contract:
        """Build a proposal for review. Never update an accepted pin."""
        target = self.outputs[output]
        return Contract.propose(
            id=output,
            version=version,
            schema=self.steps[target.step],
            key=target.key,
            nullable=nullable,
            units=units,
        )


@dataclass(frozen=True)
class Sample:
    rows: pl.DataFrame
    total: int


@dataclass(frozen=True)
class Candidate:
    plan: Plan
    samples: dict[str, Sample]
    outputs: dict[str, pl.DataFrame]


def _limit(limit: int) -> None:
    if not 1 <= limit <= 25:
        raise ValueError("Preview limit must be between 1 and 25")


def _ordered(roots: Sequence[Transform[...]]) -> list[Transform[...]]:
    """Collect only reachable steps. Match Platform Core's refresh planner ordering."""
    pending = list(roots)
    steps: dict[str, Transform[...]] = {}
    while pending:
        step = pending.pop()
        if step.id in steps:
            if steps[step.id] is not step:
                raise ValueError(f"Duplicate transform ID {step.id}")
            continue
        steps[step.id] = step
        pending.extend(step.parents.values())

    graph = {name: sorted({p.id for p in steps[name].parents.values()}) for name in sorted(steps)}
    try:
        return [steps[name] for name in TopologicalSorter(graph).static_order()]
    except CycleError as exc:
        raise ValueError(f"Pipeline dependency cycle: {' -> '.join(exc.args[1])}") from exc


@dataclass(frozen=True)
class _Evaluation:
    frames: dict[str, pl.LazyFrame]
    schemas: dict[str, pl.Schema]
    dependencies: dict[str, dict[str, str]]
    sources: dict[str, Source[object]]
    parameters: dict[str, Parameter[Any]]
    models: tuple[str, ...]


def _evaluate(
    roots: Sequence[Transform[...]],
    fixtures: Mapping[str, pl.DataFrame] | None = None,
    values: Mapping[str, object] | None = None,
    ask: Ask | None = None,
    *,
    samples: dict[str, Sample] | None = None,
    limit: int = 25,
) -> _Evaluation:
    steps = _ordered(roots)
    sources: dict[str, Source[object]] = {}
    parameters: dict[str, Parameter[Any]] = {}
    models: set[str] = set()
    for step in steps:
        for parameter in step.parameters.values():
            if parameters.setdefault(parameter.id, parameter) != parameter:
                raise ValueError(f"Conflicting declarations for parameter {parameter.id}")
        models |= {name for model in step.models.values() for name in (model.id, *model.fallback_models)}
        for argument, source in step.inputs.items():
            if argument not in step.parents and sources.setdefault(source.id, source) != source:
                raise ValueError(f"Conflicting declarations for {source.id}")
    if overlap := sources.keys() & {s.id for s in steps}:
        raise ValueError(f"Source and step IDs overlap: {sorted(overlap)}")
    required = {name for name, source in sources.items() if not isinstance(source, Previous)}
    if fixtures is not None and not required <= fixtures.keys() <= sources.keys():
        raise ValueError(f"Expected fixtures for {sorted(sources)}, received {sorted(fixtures)}")
    if fixtures is None:
        values = {name: _PLANNING[parameter.type] for name, parameter in parameters.items()}
    elif (values := values or {}).keys() != parameters.keys():
        raise ValueError(f"Expected parameters {sorted(parameters)}, received {sorted(values)}")

    raw = {
        # A first run has no previous result.
        name: source.bind(fixtures[name] if fixtures and name in fixtures else pl.LazyFrame(schema=source.schema))
        for name, source in sources.items()
    }
    if samples is not None and fixtures is not None:
        for name, frame in fixtures.items():
            samples[name] = Sample(raw[name].frame.head(limit).collect(), frame.height)
    frames: dict[str, pl.LazyFrame] = {}
    schemas: dict[str, pl.Schema] = {}
    dependencies: dict[str, dict[str, str]] = {}
    for step in steps:
        inputs: dict[str, object] = {name: values[parameter.id] for name, parameter in step.parameters.items()}
        inputs |= {name: model.bind(ask) for name, model in step.models.items()}
        dependencies[step.id] = {name: source.id for name, source in step.inputs.items()}
        for name, source in step.inputs.items():
            if name in step.parents:
                if isinstance(source.cols, PendingColumns):
                    source.cols.resolve(schemas[source.id])
                if schemas[source.id] != source.schema:
                    raise ValueError(f"{step.id}.{name} has stale columns for {source.id}. Regenerate step types.")
                inputs[name] = source.bind(frames[source.id])
            else:
                inputs[name] = raw[source.id]
        try:
            frames[step.id] = step(**inputs)
            schemas[step.id] = frames[step.id].collect_schema()
            if samples is not None:
                # A preview and its downstream consumers must see exactly the same rows.
                data = frames[step.id].collect()
                samples[step.id] = Sample(data.head(limit), data.height)
                frames[step.id] = data.lazy()
        except pl.exceptions.PolarsError as exc:
            raise ValueError(f"Cannot resolve {step.id}: {exc}") from exc
    return _Evaluation(frames, schemas, dependencies, sources, parameters, tuple(sorted(models)))


def preview(
    step: Transform[...],
    fixtures: Mapping[str, pl.DataFrame],
    *,
    parameters: Mapping[str, object] | None = None,
    ask: Ask | None = None,
    limit: int = 25,
) -> pl.DataFrame:
    """Run only this step and its ancestors. Never truncate inputs before joins or aggregation."""
    _limit(limit)
    return _evaluate([step], fixtures, parameters, ask).frames[step.id].head(limit).collect()


def infer_steps(*steps: Transform[...]) -> dict[str, pl.Schema]:
    """Infer columns before a downstream function or a public contract exists."""
    return _evaluate(steps).schemas


@dataclass(frozen=True, kw_only=True)
class Pipeline:
    id: str
    outputs: Sequence[Output]

    def __post_init__(self) -> None:
        TypeAdapter(Name).validate_python(self.id)
        object.__setattr__(self, "outputs", tuple(self.outputs))
        if not self.outputs or len({output.id for output in self.outputs}) != len(self.outputs):
            raise ValueError("A pipeline needs distinct named outputs")

    def _build(
        self,
        fixtures: Mapping[str, pl.DataFrame] | None,
        parameters: Mapping[str, object] | None = None,
        ask: Ask | None = None,
        *,
        samples: dict[str, Sample] | None = None,
        limit: int = 25,
    ) -> tuple[Plan, dict[str, pl.LazyFrame]]:
        roots = [out.source for out in self.outputs]
        run = _evaluate(roots, fixtures, parameters, ask, samples=samples, limit=limit)
        for output in self.outputs:
            schema = run.schemas[output.source.id]
            if output.contract:
                output.contract.check_schema(schema)
            elif missing := set(output.key) - schema.keys():
                raise ValueError(f"{output.id} is missing key columns {sorted(missing)}")
        for source in run.sources.values():
            if isinstance(source, Previous) and source.contract.id not in {out.id for out in self.outputs}:
                raise ValueError(f"{self.id} reads the previous {source.contract.id}, which another pipeline produces")
        selected = {out.id: OutputStep(out.source.id, out.key) for out in self.outputs}
        plan = Plan(self.id, run.schemas, run.dependencies, selected, run.sources, run.parameters, run.models)
        return plan, run.frames

    def plan(self) -> Plan:
        """Resolve every step against empty typed frames and check pinned schemas."""
        return self._build(None)[0]

    def definition(self, image: str, project: str, version: int = 1) -> PipelineDefinition:
        """Describe this pipeline to Ontology: what it reads, its steps and the result it promises."""
        if len(self.outputs) != 1 or not (output := self.outputs[0]).contract:
            raise ValueError(f"{self.id} needs exactly one output, with a pinned contract")
        if output.id != self.id:
            raise ValueError(f"{self.id} publishes {output.id}. Readers find a result by its pipeline, so use one name")
        plan = self.plan()
        steps = _ordered([output.source])
        names = {source.id: source.name for source in plan.sources.values()}
        return PipelineDefinition(
            name=self.id,
            version=version,
            inputs={source.name: source.relation for _, source in sorted(plan.sources.items())},
            query=PythonPlan(
                image=image,
                project=project,
                steps=[
                    PythonStep(
                        operation="python",
                        id=step.id,
                        inputs=list(dict.fromkeys(names.get(source.id, source.id) for source in step.inputs.values())),
                        description=doc.splitlines()[0] if (doc := getdoc(step.function)) else None,
                        fields={name: str(dtype) for name, dtype in plan.steps[step.id].items()},
                    )
                    for step in steps
                ],
                output=output.source.id,
                parameters={name: parameter.kind for name, parameter in plan.parameters.items()},
                defaults={name: item.default for name, item in plan.parameters.items() if item.default},
                models=list(plan.models),
            ),
            output=output.contract.relation,
        )

    def validate(
        self,
        fixtures: Mapping[str, pl.DataFrame],
        *,
        parameters: Mapping[str, object] | None = None,
        ask: Ask | None = None,
    ) -> dict[str, pl.DataFrame]:
        """Collect local fixtures and enforce every accepted output before returning results."""
        return self._run(fixtures, parameters, ask, capture=False).outputs

    def candidate(
        self,
        fixtures: Mapping[str, pl.DataFrame],
        *,
        parameters: Mapping[str, object] | None = None,
        ask: Ask | None = None,
        limit: int = 25,
    ) -> Candidate:
        """Validate a full local run, retaining a bounded sample at every step."""
        _limit(limit)
        return self._run(fixtures, parameters, ask, capture=True, limit=limit)

    def _run(
        self,
        fixtures: Mapping[str, pl.DataFrame],
        parameters: Mapping[str, object] | None,
        ask: Ask | None,
        *,
        capture: bool,
        limit: int = 25,
    ) -> Candidate:
        if any(out.contract is None for out in self.outputs):
            raise ValueError("Pin the reviewed output contracts before validating rows")
        samples: dict[str, Sample] = {}
        if capture:
            self.plan()
        plan, frames = self._build(fixtures, parameters, ask, samples=samples if capture else None, limit=limit)
        results = pl.collect_all([frames[out.source.id] for out in self.outputs])
        validated = {}
        for output, rows in zip(self.outputs, results, strict=True):
            assert output.contract is not None
            output.contract.validate_rows(rows)
            validated[output.id] = rows
        return Candidate(plan, samples, validated)


@dataclass(frozen=True, kw_only=True)
class Project:
    """Every pipeline of one deployment. Each dataset has one producer, and its readers follow from the code."""

    pipelines: Sequence[Pipeline]

    def __post_init__(self) -> None:
        object.__setattr__(self, "pipelines", tuple(self.pipelines))
        if not self.pipelines or len({pipeline.id for pipeline in self.pipelines}) != len(self.pipelines):
            raise ValueError("A project needs distinct named pipelines")
        producers: set[str] = set()
        for pipeline in self.pipelines:
            for output in pipeline.outputs:
                if output.id in producers:
                    raise ValueError(f"Dataset {output.id} has more than one producer")
                producers.add(output.id)

    def __getitem__(self, pipeline: str) -> Pipeline:
        for item in self.pipelines:
            if item.id == pipeline:
                return item
        raise ValueError(f"Unknown pipeline {pipeline}. Expected one of {sorted(p.id for p in self.pipelines)}")

    def upstream(self) -> dict[str, dict[str, str]]:
        """Producing pipeline of each dataset input, with pipelines in the order they must run."""
        produced = {out.id: (pipeline.id, out) for pipeline in self.pipelines for out in pipeline.outputs}
        parents: dict[str, dict[str, str]] = {}
        for pipeline in self.pipelines:
            parents[pipeline.id] = {}
            for name, contract in pipeline.plan().datasets.items():
                if contract.id not in produced:
                    raise ValueError(f"{pipeline.id} reads {contract.id}, which no pipeline produces")
                producer, output = produced[contract.id]
                if output.contract is None:
                    raise ValueError(f"Pin {contract.id} before {pipeline.id} reads it")
                contract.check_producer(output.contract)
                parents[pipeline.id][name] = producer
        graph = {name: sorted(set(parents[name].values())) for name in sorted(parents)}
        try:
            return {name: parents[name] for name in TopologicalSorter(graph).static_order()}
        except CycleError as exc:
            raise ValueError(f"Project dependency cycle: {' -> '.join(exc.args[1])}") from exc
