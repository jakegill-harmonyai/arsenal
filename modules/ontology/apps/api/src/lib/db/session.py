'''PostgreSQL connections for the API and worker.'''

import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from fastmcp.dependencies import Depends as Inject
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session


@lru_cache
def get_engine() -> Engine:
    '''Each process shares one PostgreSQL connection pool.'''
    url = make_url(os.environ["DATABASE_URL"])
    if url.get_backend_name() != "postgresql":
        raise ValueError("DATABASE_URL must point to PostgreSQL")
    return create_engine(url.set(drivername="postgresql+psycopg"), pool_pre_ping=True)


def get_session() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session


DbSession = Annotated[Session, Depends(get_session), Inject(contextmanager(get_session))]


def release_db_connection(session: Session) -> None:
    '''Iceberg reads must not hold a PostgreSQL connection.'''
    if session.in_transaction():
        session.commit()
