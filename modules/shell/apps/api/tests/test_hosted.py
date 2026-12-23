"""Exercise discovery and proxy behavior against real loopback streams."""

import asyncio
import gzip
import json
import os
import sys
from contextlib import asynccontextmanager

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from yarl import URL

from src.activation import MAX_DOCUMENT, discover
from src.documents import Renderer


@asynccontextmanager
async def serve(workspace):
    env = dict(os.environ, SHELL_ADDR="127.0.0.1:0", SHELL_WORKSPACE=json.dumps(workspace))
    env.pop("SHELL_BASE_WORKSPACE", None)
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "src.main", stdout=asyncio.subprocess.PIPE, env=env
    )
    try:
        async with asyncio.timeout(10):
            while line := await process.stdout.readline():
                entry = json.loads(line)
                if entry["msg"] == "serving shell":
                    break
            else:
                raise RuntimeError("shell startup failed")
        async with aiohttp.ClientSession(
            base_url="http://" + entry["address"],
            auto_decompress=False,
            cookie_jar=aiohttp.DummyCookieJar(),
            timeout=aiohttp.ClientTimeout(total=10),
        ) as client:
            yield client
    finally:
        if process.returncode is None:
            process.terminate()
            await process.wait()


def test_reject_invalid_workspace(pin):
    registered = dict(pin, service="localhost", port=9000)

    async def check():
        renderer = Renderer()
        async with aiohttp.ClientSession() as client:
            for invalid in [
                "null",
                "[]{}",
                " " * MAX_DOCUMENT,
                json.dumps([registered, registered]),
                json.dumps([dict(registered, navigation=[])]),
                json.dumps([dict(registered, service="bad.host")]),
                json.dumps([dict(registered, port=65536)]),
                json.dumps([dict(registered, unknown="extra")]),
            ]:
                with pytest.raises(ValueError):
                    await discover(invalid, renderer, client)
                with pytest.raises(ValueError):
                    await discover("[]", renderer, client, base=invalid)
            managed = json.dumps([registered])
            for other in [dict(registered, basePath="/other"), dict(registered, id="other")]:
                with pytest.raises(ValueError, match="duplicate hosted"):
                    await discover(managed, renderer, client, base=json.dumps([other]))
            with pytest.raises(ValueError, match="oversized"):
                await discover(managed, renderer, client, base=" " * (MAX_DOCUMENT - len(managed)))
        async with serve([]) as host:
            assert (await host.get("/readyz")).status == 204
            assert (await host.get("/")).status == 404

    asyncio.run(check())


def test_documents_and_proxy(pin, release):
    async def check():
        calls = []

        async def endpoint(request):
            calls.append(request.raw_path)
            if request.path == "/releases/report-fork/2.0.0.json":
                return web.json_response(release)
            if request.path == "/assets/entry-12345678.js":
                return web.Response(body=gzip.compress(b"entry"), headers={"Content-Encoding": "gzip"})
            if request.path == "/api/redirect":
                raise web.HTTPFound("/outside")
            if request.path == "/api/check":
                assert request.method == "POST"
                assert "X-Untrusted" not in request.headers
                assert request.headers["X-Forwarded-For"] == "127.0.0.1"
                assert request.headers["X-Forwarded-Host"].startswith("127.0.0.1:")
                assert request.headers["X-Forwarded-Proto"] == "http"
                assert "Cookie" not in request.headers
                assert await request.read() == b"payload"
                return web.Response(status=201, body=b"created", headers=[("Set-Cookie", "a=1"), ("Set-Cookie", "b=2")])
            raise web.HTTPNotFound()

        upstream = web.Application()
        upstream.router.add_route("*", "/{path:.*}", endpoint)
        async with TestServer(upstream) as web_server:
            workspace = [dict(pin, service="localhost", port=web_server.port)]
            async with serve(workspace) as client:
                for path in ["/", "/reports", "/reports/edit/42/tab?key=value"]:
                    response = await client.get(path)
                    assert response.status == 200 and response.headers["X-Shell-Revision"]
                    assert response.headers["Vary"] == "Accept-Encoding"
                    assert response.headers["Cache-Control"] == "private, no-store"
                    body = gzip.decompress(await response.read())
                    assert b"My reports" in body and b"key=value" not in body
                    assert b"localhost" not in body
                head = await client.head("/")
                assert head.headers["Content-Encoding"] == "gzip" and await head.read() == b""
                identity = await client.get("/", headers={"Accept-Encoding": "gzip;q=0"})
                assert (await identity.read()).startswith(b"<!doctype html>")
                assert (await client.put("/reports")).status == 405
                for path in [
                    "/reports/edit//42",
                    "/reports/edit/../a",
                    "/reports/edit/%2f",
                    "/re%70orts",
                    "/shell/host.json",
                    "/products/report-fork/releases/report-fork/2.0.0.json",
                    "/products/other/api/check",
                    "/products/report-fork/api/../releases/foo",
                ]:
                    assert (await client.get(URL(path, encoded=True))).status == 404, path
                assert calls == ["/releases/report-fork/2.0.0.json"]
                product = "/products/report-fork"
                response = await client.get(product + "/assets/entry-12345678.js")
                assert gzip.decompress(await response.read()) == b"entry"
                response = await client.get(product + "/api/redirect", allow_redirects=False)
                assert response.status == 302 and response.headers["Location"] == "/outside"
                for _ in range(2):
                    path = "/api/check?key=a%2Fb&key=c+e"
                    response = await client.post(
                        URL(product + path, encoded=True),
                        data=b"payload",
                        headers={"Connection": "X-Untrusted", "X-Untrusted": "value", "X-Forwarded-For": "untrusted"},
                    )
                    assert calls[-1] == path
                    assert response.status == 201 and await response.read() == b"created"
                    assert response.headers.getall("Set-Cookie") == ["a=1", "b=2"]
                await web_server.close()
                assert (await client.get(product + "/api/check")).status == 502

    asyncio.run(check())


def test_streaming_and_disconnect(pin, release):
    async def check():
        first_upload, first_download, cancelled = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def manifest(request):
            return web.json_response(release)

        async def upload(request):
            assert await request.content.readexactly(3) == b"one"
            first_upload.set()
            return web.Response(text=str(len(await request.content.read())))

        async def stream(request):
            response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await response.prepare(request)
            await response.write(b"first\n")
            await first_download.wait()
            await response.write(b"last\n")
            return response

        async def slow(request):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        async def data():
            yield b"one"
            await first_upload.wait()
            for _ in range(128):
                yield b"x" * 65536

        upstream = web.Application()
        upstream.add_routes(
            [
                web.get("/releases/report-fork/2.0.0.json", manifest),
                web.post("/api/upload", upload),
                web.get("/api/stream", stream),
                web.get("/api/slow", slow),
            ]
        )
        async with (
            TestServer(upstream, handler_cancellation=True) as web_server,
            serve([dict(pin, service="localhost", port=web_server.port)]) as client,
        ):
            api = "/products/report-fork/api/"
            response = await client.post(api + "upload", data=data())
            assert (await response.text()) == str(8 << 20)
            async with client.get(api + "stream") as response:
                assert await response.content.readline() == b"first\n"
                assert (await client.get("/healthz")).status == 204
                first_download.set()
                assert await response.content.readline() == b"last\n"
            with pytest.raises(TimeoutError):
                await client.get(api + "slow", timeout=aiohttp.ClientTimeout(total=0.5))
            await asyncio.wait_for(cancelled.wait(), timeout=3)

    asyncio.run(check())


def test_unusable_manifests_block_activation(pin, release):
    async def check():
        fetched = []

        async def read(request):
            fetched.append(request.path)
            if request.path.endswith("/redirect.json"):
                raise web.HTTPFound("/unexpected")
            if request.path.endswith("/large.json"):
                return web.Response(body=b" " * MAX_DOCUMENT + b"{}")
            if request.path.endswith("/broken.json"):
                return web.Response(body=b"{}{}")
            return web.json_response(release)

        upstream = web.Application()
        upstream.router.add_get("/{path:.*}", read)
        async with TestServer(upstream) as server, aiohttp.ClientSession() as client:
            renderer = Renderer()
            product = dict(pin, service="localhost", port=server.port)
            for version in ["redirect", "large", "broken"]:
                with pytest.raises(ExceptionGroup) as failure:
                    await discover(json.dumps([dict(product, version=version)]), renderer, client)
                assert isinstance(failure.value.exceptions[0], ValueError)
            assert "/unexpected" not in fetched
            for patch in [{"version": "wrong"}, {"navigation": [{"route": "missing", "label": "No route"}]}]:
                with pytest.raises(ValueError):
                    await discover(json.dumps([{**product, **patch}]), renderer, client)

    asyncio.run(check())
