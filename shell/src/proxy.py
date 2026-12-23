"""Stream product traffic through the origin selected at activation."""

import asyncio
from collections.abc import AsyncIterator

import aiohttp
from starlette.requests import ClientDisconnect, Request
from starlette.responses import PlainTextResponse
from starlette.types import Send
from yarl import URL

HOP = {
    b"connection",
    b"keep-alive",
    b"proxy-authenticate",
    b"proxy-authorization",
    b"proxy-connection",
    b"te",
    b"trailer",
    b"transfer-encoding",
    b"upgrade",
}
FORWARDED = {b"host", b"forwarded", b"x-forwarded-host", b"x-forwarded-for", b"x-forwarded-proto"}


def end_to_end(headers: list[tuple[bytes, bytes]], *, incoming: bool = False) -> list[tuple[bytes, bytes]]:
    # Connection can name additional hop-by-hop fields. Preserve repeated fields such as Set-Cookie.
    excluded = HOP.union(FORWARDED if incoming else ())
    for key, value in headers:
        if key.lower() == b"connection":
            excluded.update(name.strip().lower() for name in value.split(b","))
    return [(key.lower(), value) for key, value in headers if key.lower() not in excluded]


def target(request: Request, origins: dict[str, str]) -> URL | None:
    raw = request.scope.get("raw_path")
    if not raw or not raw.isascii() or not request.scope["query_string"].isascii():
        return None
    parts = raw.split(b"/", 4)
    if len(parts) != 5 or parts[1] != b"products" or parts[3] not in (b"api", b"assets"):
        return None
    origin = origins.get(parts[2].decode("ascii"))
    if not origin:
        return None
    path = b"/" + parts[3] + b"/" + parts[4]
    query = request.scope["query_string"]
    return URL(origin + path.decode("ascii") + ("?" + query.decode("ascii") if query else ""), encoded=True)


async def proxy(request: Request, send: Send, url: URL, client: aiohttp.ClientSession) -> None:
    headers = [(k.decode("ascii"), v.decode("latin-1")) for k, v in end_to_end(request.headers.raw, incoming=True)]
    headers.extend(
        [
            ("X-Forwarded-Host", request.headers.get("host", "")),
            ("X-Forwarded-Proto", request.scope["scheme"]),
        ]
    )
    if request.client:
        headers.append(("X-Forwarded-For", request.client.host))

    # One consumer owns ASGI receive at a time. Once upload is complete, continue listening
    # for disconnects, even while a long-running API is still preparing its first byte.
    consumed = asyncio.Event()

    async def upload() -> AsyncIterator[bytes]:
        async for chunk in request.stream():
            if chunk:
                yield chunk
        consumed.set()

    async def disconnected() -> None:
        await consumed.wait()
        while (await request.receive())["type"] != "http.disconnect":
            pass

    has_body = request.headers.get("content-length", "0") != "0" or "transfer-encoding" in request.headers
    if not has_body:
        consumed.set()

    async def relay() -> None:
        started = False
        try:
            async with client.request(
                request.method,
                url,
                headers=headers,
                data=upload() if has_body else None,
                allow_redirects=False,
                auto_decompress=False,
                skip_auto_headers={"Content-Type", "Accept-Encoding", "User-Agent", "Accept"},
            ) as upstream:
                await send(
                    {
                        "type": "http.response.start",
                        "status": upstream.status,
                        "headers": end_to_end(upstream.raw_headers),
                    }
                )
                started = True
                async for chunk in upstream.content.iter_chunked(65536):
                    await send({"type": "http.response.body", "body": chunk, "more_body": True})
                await send({"type": "http.response.body", "body": b""})
        except (aiohttp.ClientError, TimeoutError) as exc:
            if started:
                raise  # An interrupted stream must never receive a second set of headers.
            code = 504 if isinstance(exc, TimeoutError) else 502
            await PlainTextResponse("Product unavailable", status_code=code)(request.scope, request.receive, send)
        except ClientDisconnect:
            return

    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(relay()), group.create_task(disconnected())]
        _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
