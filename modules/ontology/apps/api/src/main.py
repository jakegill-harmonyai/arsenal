'''HTTP entry point for the spoke's ontology service.'''

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from src.lib.db.installation import prepare_ledger
from src.lib.mcp import mcp
from src.lib.db.session import DbSession, get_engine
from src.lib.installation import Installation
from src.routes.ontology import applications, router


@asynccontextmanager
async def lifespan(app: FastAPI):
    '''Prepare the database and installed pipeline definitions before accepting requests.'''
    engine = get_engine()
    try:
        app.state.installation = Installation(seed=False)
        prepare_ledger(engine, app.state.installation)
        async with tools.lifespan(tools):
            yield
    finally:
        engine.dispose()


tools = mcp.http_app(path="/", stateless_http=True, json_response=True)
app = FastAPI(title="Ontology", lifespan=lifespan, generate_unique_id_function=lambda route: route.name)
# Mounted requests use the MCP app. Both transports share this installation and its lifespan.
app.state = tools.state
app.mount("/mcp", tools)
app.include_router(router.router)
app.include_router(applications.router)


@app.get("/health", include_in_schema=False)
def health(session: DbSession) -> dict[str, str]:
    '''The API reports unavailable when PostgreSQL cannot answer a query.'''
    try:
        session.execute(select(1))
    except SQLAlchemyError as error:
        raise HTTPException(status_code=503, detail="PostgreSQL unavailable") from error
    return {"status": "ok"}
