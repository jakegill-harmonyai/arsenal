"""PostgreSQL sessions for local registration records."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import Depends, Request
from fastmcp.dependencies import Depends as Inject
from fastmcp.server.dependencies import get_http_request
from sqlalchemy.orm import Session


def get_session(request: Annotated[Request, Inject(get_http_request)]) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        yield session


DbSession = Annotated[Session, Depends(get_session), Inject(contextmanager(get_session))]
