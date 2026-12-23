"""Spoke-local Registrar. Registration works independently of Ontology availability."""

import os
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from src.lib.mcp import mcp
from src.lib.db.session import DbSession
from src.models.application import Base
from src.routes.applications.router import router


@asynccontextmanager
async def lifespan(app: FastAPI):
    url = make_url(os.environ["DATABASE_URL"])
    if url.get_backend_name() != "postgresql":
        raise ValueError("DATABASE_URL must point to PostgreSQL")
    engine = create_engine(url.set(drivername="postgresql+psycopg"), pool_pre_ping=True)
    app.state.engine = engine
    try:
        with engine.begin() as connection:
            # Keep the original lock key when upgrading a retained registration database.
            connection.exec_driver_sql("SELECT pg_advisory_xact_lock(hashtext(current_schema()), hashtext('developer-schema'))")
            Base.metadata.create_all(connection)
        base = os.environ["ONTOLOGY_URL"].rstrip("/") + "/ontology/"
        with httpx.Client(base_url=base, timeout=15, trust_env=False) as client:
            app.state.ontology = client
            async with tools.lifespan(tools):
                yield
    finally:
        engine.dispose()


tools = mcp.http_app(path="/", stateless_http=True, json_response=True)
app = FastAPI(title="Registrar", lifespan=lifespan, generate_unique_id_function=lambda route: route.name)
# Mounted requests use the MCP app. Both transports share this installation and its lifespan.
app.state = tools.state
app.mount("/mcp", tools)
app.include_router(router)


@app.get("/health", include_in_schema=False)
def health(session: DbSession) -> dict[str, str]:
    try:
        session.execute(select(1))
    except SQLAlchemyError as error:
        raise HTTPException(503, "PostgreSQL unavailable") from error
    return {"status": "ok"}
