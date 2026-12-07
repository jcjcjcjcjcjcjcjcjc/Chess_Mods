"""Host entrypoint for the same chess server.

`python server.py` and `python -m chessapp` both run it directly.
A host that imports this file calls `app`, which serves that aiohttp app.
"""

from __future__ import annotations

import asyncio
import contextlib

from aiohttp import ClientSession, ClientTimeout, WSMsgType, web

from chessapp.server import create_app, main

_rooms = create_app()
_lock = asyncio.Lock()
_runner: web.AppRunner | None = None
_session: ClientSession | None = None
_base = ""

_DROP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
}
_WS_DROP = _DROP | {
    "sec-websocket-key",
    "sec-websocket-version",
    "sec-websocket-extensions",
    "sec-websocket-protocol",
}


def _headers(scope: dict, *, websocket: bool) -> dict[str, str]:
    drop = _WS_DROP if websocket else _DROP
    found: dict[str, str] = {}
    for key, value in scope.get("headers", []):
        name = key.decode("latin1")
        if name in drop:
            continue
        found[name] = value.decode("latin1")
    return found


def _url(scope: dict) -> str:
    path = scope.get("path") or "/"
    query = scope.get("query_string", b"")
    url = _base + path
    if query:
        url += "?" + query.decode("latin1")
    return url


async def _ensure() -> None:
    global _runner, _session, _base
    async with _lock:
        if _session is not None:
            return
        runner = web.AppRunner(_rooms)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        _runner = runner
        _base = f"http://127.0.0.1:{site.port}"
        _session = ClientSession(auto_decompress=False, timeout=ClientTimeout(total=None))


async def _shutdown() -> None:
    global _runner, _session
    async with _lock:
        if _session is not None:
            await _session.close()
            _session = None
        if _runner is not None:
            await _runner.cleanup()
            _runner = None


async def _http(scope: dict, receive, send) -> None:
    body = b""
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            return
        if message["type"] != "http.request":
            continue
        body += message.get("body", b"")
        if not message.get("more_body", False):
            break
    assert _session is not None
    async with _session.request(
        scope["method"],
        _url(scope),
        headers=_headers(scope, websocket=False),
        data=body if body else None,
    ) as response:
        headers = [
            [key, value]
            for key, value in response.raw_headers
            if key.decode("latin1") not in _DROP
        ]
        payload = await response.read()
    await send({"type": "http.response.start", "status": response.status, "headers": headers})
    await send({"type": "http.response.body", "body": payload})


async def _websocket(scope: dict, receive, send) -> None:
    incoming = await receive()
    if incoming["type"] != "websocket.connect":
        return
    assert _session is not None
    try:
        ws = await _session.ws_connect(_url(scope), headers=_headers(scope, websocket=True))
    except Exception:
        await send({"type": "websocket.close", "code": 1011})
        return
    await send({"type": "websocket.accept"})

    async def from_client() -> None:
        while True:
            message = await receive()
            if message["type"] == "websocket.disconnect":
                await ws.close()
                return
            if message["type"] != "websocket.receive":
                continue
            if message.get("text") is not None:
                await ws.send_str(message["text"])
            elif message.get("bytes") is not None:
                await ws.send_bytes(message["bytes"])

    async def from_server() -> None:
        async for message in ws:
            if message.type == WSMsgType.TEXT:
                await send({"type": "websocket.send", "text": message.data})
            elif message.type == WSMsgType.BINARY:
                await send({"type": "websocket.send", "bytes": message.data})
            else:
                break
        with contextlib.suppress(Exception):
            await send({"type": "websocket.close", "code": ws.close_code or 1000})

    tasks = {asyncio.create_task(from_client()), asyncio.create_task(from_server())}
    try:
        _done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        for task in pending:
            with contextlib.suppress(asyncio.CancelledError):
                await task
    finally:
        if not ws.closed:
            await ws.close()


async def app(scope: dict, receive, send) -> None:
    kind = scope["type"]
    if kind == "lifespan":
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                try:
                    await _ensure()
                except Exception as exc:
                    await send({"type": "lifespan.startup.failed", "message": str(exc)})
                    return
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                await _shutdown()
                await send({"type": "lifespan.shutdown.complete"})
                return
        return
    await _ensure()
    if kind == "http":
        await _http(scope, receive, send)
    elif kind == "websocket":
        await _websocket(scope, receive, send)


if __name__ == "__main__":
    main()
