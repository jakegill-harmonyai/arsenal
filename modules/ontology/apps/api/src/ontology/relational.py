"""Render a validated plan at the execution boundary of a SQL runtime."""

from dataclasses import dataclass

from .model import Convert, ConvertUnit, Filter, Group, Input, Join, Project, QueryPlan

OPERATORS = {"eq": "=", "ne": "<>", "lt": "<", "lte": "<=", "gt": ">", "gte": ">="}


@dataclass(frozen=True)
class SQLDialect:
    delimiter: str
    string: str
    timestamp: str
    match: str = "regexp_full_match"
    fail: str = "error"

    def decimal(self, value: str) -> str:
        # Reject precision loss and overflow even when an engine runs with permissive casts.
        exact = f"{self.match}(CAST({value} AS {self.string}), '^[+-]?0*[0-9]{{1,12}}([.][0-9]{{1,6}}0*)?$')"
        return (
            f"CASE WHEN {value} IS NULL OR {exact} THEN CAST({value} AS DECIMAL(18,6)) "
            f"ELSE {self.fail}('Value cannot be represented exactly as DECIMAL(18,6)') END"
        )

    def quote(self, name: str) -> str:
        return self.delimiter + name.replace(self.delimiter, self.delimiter * 2) + self.delimiter

    def literal(self, value: str | int | bool) -> str:
        if isinstance(value, str):
            return "'" + value.replace("'", "''") + "'"
        return str(value)


class SparkSQL(SQLDialect):
    def literal(self, value: str | int | bool) -> str:
        if isinstance(value, str):
            # Hex encoding avoids dependence on the server's string escape settings.
            return f"decode(unhex('{value.encode().hex()}'), 'UTF-8')"
        return super().literal(value)


LOCAL_SQL = SQLDialect('"', "VARCHAR", "TIMESTAMPTZ")
DISTRIBUTED_SQL = SparkSQL("`", "STRING", "TIMESTAMP", "regexp_like", "raise_error")


def render(plan: QueryPlan, inputs: dict[str, Input], dialect: SQLDialect, *, legacy: bool = False, aliases: dict[str, str] | None = None) -> str:
    """Build named CTEs. Only the legacy catalog reader needs the old REPLACE spelling."""
    types = {"int": "BIGINT", "string": dialect.string, "boolean": "BOOLEAN", "instant": dialect.timestamp}
    quote = dialect.quote
    aliases = aliases or {}
    sources = {name: quote(aliases.get(name, name)) for name in inputs}
    fields = {name: sorted(relation.fields) for name, relation in inputs.items()}
    expressions = []
    for index, step in enumerate(plan.steps):
        source = sources[step.input]
        names = fields[step.input]
        if isinstance(step, Project):
            names = step.fields
            sql = f"SELECT {'DISTINCT ' if step.distinct else ''}{', '.join(map(quote, names))} FROM {source}"
        elif isinstance(step, (Convert, ConvertUnit)):
            col = quote(step.field)
            if isinstance(step, ConvertUnit):
                rule = plan.conversions[step.id]
                scale = f"CAST({dialect.literal(rule.scale)} AS DECIMAL(15,9))"
                offset = f"CAST({dialect.literal(rule.offset)} AS DECIMAL(15,9))"
                expression = f"{dialect.decimal(col)} * {scale} + {offset}"
            else:
                value = f"trim({col})" if step.trim else col
                expression = dialect.decimal(value) if step.target == "decimal" else f"CAST({value} AS {types[step.target]})"
            conversion = f"{expression} AS {col}"
            columns = ", ".join(conversion if name == step.field else quote(name) for name in names)
            if legacy:
                columns = f"* REPLACE ({conversion})"
            sql = f"SELECT {columns} FROM {source}"
        elif isinstance(step, Filter):
            value = dialect.literal(step.value)
            sql = f"SELECT * FROM {source} WHERE {quote(step.field)} {OPERATORS[step.comparison]} {value}"
        elif isinstance(step, Join):
            names = [*names, *sorted(step.columns)]
            selected = ["l.*", *(f"r.{quote(field)} AS {quote(alias)}" for alias, field in sorted(step.columns.items()))]
            on = " AND ".join(f"l.{quote(k)} = r.{quote(v)}" for k, v in sorted(step.match.items()))
            sql = f"SELECT {', '.join(selected)} FROM {source} l JOIN {sources[step.right]} r ON {on}"
        elif isinstance(step, Group):
            names = [*step.by, step.count]
            columns = ", ".join(map(quote, step.by))
            sql = f"SELECT {columns}, count(*) AS {quote(step.count)} FROM {source} GROUP BY {columns}"
        else:
            raise TypeError("Unsupported operation")
        fields[step.id] = names
        sources[step.id] = quote(f"_op_{index}")
        expressions.append(f"{sources[step.id]} AS ({sql})")
    return f"WITH {', '.join(expressions)} SELECT * FROM {sources[plan.output]}"
