'''Validate source records before running the product's aggregation query.'''

from .engines import Engine
from .incremental import PriorResult, recompute
from .model import PythonPlan, QueryPlan, Relation, Run, Source
from .relational import render, render_counts


class Mapping:
    def __init__(self, engine: Engine):
        self.engine = engine
        self.raw: dict[str, str] = {}

    def q(self, name: str) -> str:
        return self.engine.dialect.quote(name)

    def select(self, source: Source) -> str:
        '''Preserve unmatched rows so a missing lookup cannot silently drop a record.'''
        fields = [f"b.{self.q(col)} AS {self.q(key)}" for key, col in source.columns.items()]
        joins = []
        for index, lookup in enumerate(source.lookups):
            alias = f"j{index}"
            cond = [f"b.{self.q(l)} = {alias}.{self.q(r)}" for l, r in lookup.match.items()]
            if interval := lookup.effective:
                at = f"b.{self.q(interval.at)}"
                start = f"{alias}.{self.q(interval.start)}"
                end = f"{alias}.{self.q(interval.end)}"
                cond.extend([f"{at} >= {start}", f"({end} IS NULL OR {at} < {end})"])
            joins.append(f"LEFT JOIN {self.raw[lookup.table]} {alias} ON {' AND '.join(cond)}")
            fields.extend(f"{alias}.{self.q(col)} AS {self.q(key)}" for key, col in lookup.columns.items())
            matched = self.q(next(iter(lookup.match.values())))
            fields.append(f"{alias}.{matched} IS NOT NULL AS _matched{index}")
        return f"SELECT {', '.join(fields)} FROM {self.raw[source.table]} b {' '.join(joins)}"

    def validate(self, name: str, spec: Relation, source: Source | None = None) -> None:
        '''Each source key must yield one complete row with every required lookup.'''
        key = ", ".join(map(self.q, spec.key))
        table = self.q(name)
        if source:
            for i, lookup in enumerate(source.lookups):
                missing = self.engine.first(f"SELECT {key} FROM {table} WHERE NOT _matched{i} LIMIT 1")
                if missing:
                    raise ValueError(f"{name} key {missing}: no match in {lookup.table}")
        required = " OR ".join(f"{self.q(c)} IS NULL" for c in spec.fields if c not in spec.nullable)
        invalid = self.engine.first(f"SELECT {key} FROM {table} WHERE {required} LIMIT 1")
        if invalid:
            raise ValueError(f"{name} key {invalid}: null in required field")
        duplicate = self.engine.first(f"SELECT {key} FROM {table} GROUP BY {key} HAVING count(*) > 1 LIMIT 1")
        if duplicate:
            raise ValueError(f"{name} key {duplicate}: duplicate key or ambiguous lookup")

    def load(self, run: Run, columns: dict[str, list[str]], *, validate: bool = True) -> None:
        '''Create one view per input and distinguish missing optional inputs from empty ones.'''
        for i, (table, names) in enumerate(columns.items()):
            self.raw[table] = f"_raw{i}"
            self.engine.scan(self.raw[table], run.inputs[table], names)

        availability = []
        inputs = run.pipeline.inputs
        for name, spec in inputs.items():
            source = run.binding.sources.get(name)
            availability.append(f"{source is not None} AS {self.q(name)}")
            if source is None:
                types = {
                    "int": "BIGINT",
                    "decimal": "DECIMAL(18,6)",
                    "instant": self.engine.dialect.timestamp,
                    "timestamp": self.engine.dialect.clock,
                    "date": "DATE",
                    "double": "DOUBLE",
                    "boolean": "BOOLEAN",
                    "string": self.engine.dialect.string,
                }
                fields = [f"CAST(NULL AS {types[kind]}) AS {self.q(col)}" for col, kind in spec.fields.items()]
                self.engine.view(name, f"SELECT {', '.join(fields)} WHERE FALSE")
                continue
            mapped = "_mapped_" + name
            self.engine.view(mapped, self.select(source))
            if validate:
                self.validate(mapped, spec, source)
            fields = ", ".join(map(self.q, spec.fields))
            self.engine.view(name, f"SELECT {fields} FROM {mapped}")
        self.engine.view("availability", f"SELECT {', '.join(availability)}")

    def count(self, run: Run) -> dict[str, int]:
        '''Report the size of every mapped input and typed step from one query.'''
        plan = run.pipeline.query if isinstance(run.pipeline.query, QueryPlan) else None
        mapped = [name for name in run.pipeline.inputs if name in run.binding.sources]
        names, query = render_counts(plan, mapped, run.pipeline.inputs, self.engine.dialect)
        return dict(zip(names, self.engine.first(query), strict=True)) | run.rows

    def execute(self, run: Run, columns: dict[str, list[str]], target: str, prior: PriorResult | None = None) -> int | None:
        '''Check parent references before running the query.'''
        self.load(run, columns)
        inputs = run.pipeline.inputs
        for name, spec in inputs.items():
            for parent, foreign in spec.references.items():
                match = " AND ".join(
                    f"c.{self.q(child)} = p.{self.q(pk)}"
                    for child, pk in zip(foreign, inputs[parent].key, strict=True)
                )
                key = ", ".join(f"c.{self.q(k)}" for k in spec.key)
                orphan = self.engine.first(
                    f"SELECT {key} FROM {self.q(name)} c LEFT JOIN {self.q(parent)} p ON {match} "
                    f"WHERE p.{self.q(inputs[parent].key[0])} IS NULL LIMIT 1"
                )
                if orphan:
                    raise ValueError(f"{name} key {orphan}: missing parent in {parent}")

        affected = None
        if prior:
            old = Mapping(self.engine)
            for i, (table, names) in enumerate(columns.items()):
                if prior.inputs[table] == run.inputs[table]:
                    old.raw[table] = self.raw[table]
                else:
                    old.raw[table] = f"_prior_raw{i}"
                    self.engine.scan(old.raw[table], prior.inputs[table], names)
            aliases = {name: name for name in inputs}
            for i, (name, source) in enumerate(run.binding.sources.items()):
                aliases[name] = f"_prior_input{i}"
                fields = ", ".join(map(self.q, inputs[name].fields))
                self.engine.view(aliases[name], f"SELECT {fields} FROM ({old.select(source)}) prior_data")
            affected = recompute(self.engine, run, prior, aliases)
        elif isinstance(run.pipeline.query, PythonPlan):
            self.engine.transform(run, "_result")
        else:
            query = run.pipeline.query
            if isinstance(query, QueryPlan):
                query = render(query, inputs, self.engine.dialect)
            self.engine.view("_result", query)
        self.engine.write("_result", target)
        return affected
