"""Carry a pipeline's previous result into its next one."""

from collections.abc import Sequence

import polars as pl


def retain(current: pl.LazyFrame, previous: pl.LazyFrame, *, on: Sequence[str], present: str) -> pl.LazyFrame:
    """Update rows the source still holds and keep the others with their present column set to false.

    An empty read cannot show that every row is gone, so it changes nothing.
    """
    columns = previous.collect_schema().names()
    gone = previous.join(current, on=list(on), how="anti").join(current.select(_read=pl.len() > 0), how="cross")
    return pl.concat(
        [
            current.with_columns(pl.lit(True).alias(present)).select(columns),
            gone.with_columns(pl.col(present) & ~pl.col("_read")).select(columns),
        ]
    )
