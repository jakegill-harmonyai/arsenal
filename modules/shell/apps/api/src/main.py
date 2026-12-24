"""One Uvicorn worker serves an immutable workspace snapshot and the product proxy."""

import asyncio
import os
import re
import signal
import socket
import threading
from contextlib import asynccontextmanager
from pathlib import Path

import aiohttp
import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.routing import Route
from starlette.types import Receive, Scope, Send
from yarl import URL

from .activation import Local, discover, log
from .documents import IMMUTABLE, Renderer, headers, product_file
from .proxy import proxy, target

LOCAL_ASSET = re.compile(r"/products/[a-z][a-z0-9-]*/assets/[a-zA-Z0-9_][a-zA-Z0-9_.-]*")


async def watch(app: Starlette, config: Local, changed: asyncio.Event) -> None:
    while True:
        await changed.wait()
        changed.clear()
        try:
            revision = await asyncio.to_thread(config.load, app.state.renderer)
        except (OSError, ValueError) as exc:
            log("workspace unchanged", error=str(exc))
        else:
            app.state.active = revision
            log("activated workspace", revision=revision.id)


@asynccontextmanager
async def lifespan(app: Starlette):
    state = app.state
    state.renderer = Renderer()
    state.products = None
    state.mcp = URL(os.environ["SHELL_MCP_URL"]) if os.getenv("SHELL_MCP_URL") else None
    state.origins = {}
    managed = os.environ.get("SHELL_WORKSPACE")
    timeout = aiohttp.ClientTimeout(total=None, connect=10, sock_read=3600)
    async with (
        aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar(), timeout=timeout) as client,
        asyncio.TaskGroup() as group,
    ):
        state.client = client
        watcher = None
        base = os.environ.get("SHELL_BASE_WORKSPACE")
        if managed is not None or base is not None:
            state.active, state.origins = await discover(
                "[]" if managed is None else managed, state.renderer, client, base=base
            )
        else:
            products = os.environ.get("SHELL_PRODUCTS")
            state.products = Path(products).resolve(strict=True) if products else None
            saved = os.environ.get("SHELL_STATE")
            config = Local(Path(os.environ["SHELL_CONFIG"]), Path(saved) if saved else None, state.products)
            state.active = config.load(state.renderer, recover=True)
            if threading.current_thread() is threading.main_thread():
                changed = asyncio.Event()
                loop = asyncio.get_running_loop()
                loop.add_signal_handler(signal.SIGHUP, changed.set)
                watcher = group.create_task(watch(app, config, changed))
        try:
            log("activated workspace", revision=state.active.id)
            if hasattr(state, "address"):
                log("serving shell", address=state.address, pid=os.getpid())
            yield
        finally:
            if watcher:
                loop.remove_signal_handler(signal.SIGHUP)
                watcher.cancel()


async def document(request: Request) -> Response:
    path = request.scope["path"]
    state = request.app.state
    if request.method not in ("GET", "HEAD"):
        return Response(status_code=405, headers={**headers(), "Allow": "GET, HEAD"})
    if b"%" in request.scope.get("raw_path", b""):
        return Response(status_code=404, headers=headers())
    if path in {"/healthz", "/readyz"}:
        return Response(status_code=204, headers=headers())
    if asset := state.renderer.assets.get(path):
        return asset.response(request)
    if state.products and LOCAL_ASSET.fullmatch(path):
        try:
            file = await run_in_threadpool(product_file, state.products, path)
        except (OSError, ValueError):
            return Response(status_code=404, headers=headers())
        return FileResponse(file, headers=headers(IMMUTABLE))
    # AUTH Filter the workspace for the authenticated session before serving personalized HTML.
    active = state.active
    if page := active.document(path):
        return page.response(request, active.id)
    return Response(status_code=404, headers=headers())


class Gateway:
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope, receive)
        path = scope["path"]
        if "//" in path or "\\" in path or {".", ".."}.intersection(path.split("/")):
            response = Response(status_code=404, headers=headers())
        elif request.scope.get("raw_path") == b"/mcp" and request.app.state.mcp:
            await proxy(request, send, request.app.state.mcp, request.app.state.client)
            return
        elif path.startswith("/products/") and (url := target(request, request.app.state.origins)):
            await proxy(request, send, url, request.app.state.client)
            return
        else:
            response = await document(request)
        await response(scope, receive, send)


app = Starlette(routes=[Route("/{path:path}", Gateway())], lifespan=lifespan)


def main() -> None:
    host, port = (os.getenv("SHELL_ADDR") or "127.0.0.1:5390").rsplit(":", 1)
    host = host.strip("[]") or "0.0.0.0"
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    config = uvicorn.Config(
        app, workers=1, access_log=False, proxy_headers=False, timeout_keep_alive=60, timeout_graceful_shutdown=10
    )
    with socket.create_server((host, int(port)), family=family) as listener:
        address, bound = listener.getsockname()[:2]
        app.state.address = f"[{address}]:{bound}" if family == socket.AF_INET6 else f"{address}:{bound}"
        server = uvicorn.Server(config)
        server.run(sockets=[listener])
        if not server.started:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
