"""HTTP and websocket server for a chess game on this computer's Wi-Fi."""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import uuid
from pathlib import Path

from aiohttp import web

from chessapp.game import MODES
from chessapp.rooms import RoomFull, RoomStore

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
_STATIC_URL = re.compile(r'(?P<prefix>(?:href|src)=")/static/(?P<name>[^"?]+)"')
COOKIE = "chess_player"
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8000
CSP = (
    "default-src 'self'; "
    "img-src 'self'; "
    "style-src 'self'; "
    "script-src 'self'; "
    "connect-src 'self'; "
    "base-uri 'none'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


def static_version() -> str:
    """Hash of the files the browser loads. A new hash means a new URL."""
    digest = hashlib.sha256()
    for path in sorted(item for item in STATIC.rglob("*") if item.is_file()):
        digest.update(path.relative_to(STATIC).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


STATIC_VERSION = static_version()


def versioned_html(name: str) -> str:
    """Point this page and its assets at STATIC_VERSION.

    A browser can keep an old copy of http://127.0.0.1:8000 from before
    Cache-Control was sent, and still fetch the current page from the Wi-Fi
    address, which is a different origin. The versioned URL is not that copy.
    """
    text = (STATIC / name).read_text(encoding="utf-8")
    version = STATIC_VERSION
    text = text.replace("<html ", f'<html data-asset-version="{version}" ', 1)
    text = _STATIC_URL.sub(
        lambda match: f'{match.group("prefix")}/static/{match.group("name")}?v={version}"',
        text,
    )
    return text.replace('href="/"', f'href="/?v={version}"')


def html_page(name: str, status: int = 200) -> web.Response:
    return web.Response(
        text=versioned_html(name),
        content_type="text/html",
        charset="utf-8",
        status=status,
    )


def parse_pid(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError, TypeError):
        return None


def request_is_https(request: web.Request) -> bool:
    if request.scheme == "https":
        return True
    forwarded = request.headers.get("X-Forwarded-Proto", "")
    return forwarded.split(",")[0].strip().lower() == "https"


def ensure_player_cookie(request: web.Request, response: web.StreamResponse) -> str:
    pid = parse_pid(request.cookies.get(COOKIE))
    if pid is None:
        pid = str(uuid.uuid4())
        response.set_cookie(
            COOKIE,
            pid,
            max_age=60 * 60 * 24 * 400,
            httponly=True,
            samesite="Lax",
            secure=request_is_https(request),
            path="/",
        )
    return pid


@web.middleware
async def security_headers(request: web.Request, handler):
    response = await handler(request)
    if isinstance(response, web.WebSocketResponse) or getattr(response, "prepared", False):
        return response
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = CSP
    # Last-Modified alone lets a browser cache the page by heuristic.
    # 127.0.0.1 and the Wi-Fi address are different origins, so one can
    # keep an old home page after the files change. Revalidate every time.
    response.headers["Cache-Control"] = "no-cache"
    return response


ROOMS = web.AppKey("rooms", RoomStore)


def create_app(store: RoomStore | None = None) -> web.Application:
    app = web.Application(middlewares=[security_headers])
    app[ROOMS] = store or RoomStore()
    app.router.add_get("/", home)
    app.router.add_post("/api/rooms", create_room)
    app.router.add_get(r"/room/{code:\d{4}}", room_page)
    app.router.add_get(r"/ws/{code:\d{4}}", websocket)
    app.router.add_get("/favicon.ico", favicon)
    app.router.add_static("/static/", STATIC, show_index=False)
    return app


async def favicon(_request: web.Request) -> web.Response:
    return web.Response(status=204)


async def home(request: web.Request) -> web.StreamResponse:
    response = html_page("index.html")
    ensure_player_cookie(request, response)
    return response


async def create_room(request: web.Request) -> web.StreamResponse:
    if request.content_type != "application/json":
        raise web.HTTPUnsupportedMediaType(text="Expected application/json")
    try:
        payload = await request.json()
    except json.JSONDecodeError:
        raise web.HTTPBadRequest(text="Expected JSON") from None
    if not isinstance(payload, dict):
        raise web.HTTPBadRequest(text="Expected JSON")
    mode = payload.get("mode", "standard")
    if mode not in MODES:
        raise web.HTTPBadRequest(text="Unknown mode.")
    try:
        room = request.app[ROOMS].create(mode)
    except RoomFull:
        return web.json_response({"error": "Too many rooms."}, status=503)
    return web.json_response({"code": room.code, "path": f"/room/{room.code}", "mode": room.game.mode})


async def room_page(request: web.Request) -> web.StreamResponse:
    code = request.match_info["code"]
    if request.app[ROOMS].get(code) is None:
        return html_page("missing.html", status=404)
    response = html_page("room.html")
    ensure_player_cookie(request, response)
    return response


async def websocket(request: web.Request) -> web.StreamResponse:
    code = request.match_info["code"]
    room = request.app[ROOMS].get(code)
    if room is None:
        raise web.HTTPNotFound(text="Room not found")
    pid = parse_pid(request.cookies.get(COOKIE))
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=4096)
    await ws.prepare(request)
    if pid is None:
        await ws.send_json({"type": "error", "message": "Refresh the page to join."})
        await ws.close()
        return ws
    attached = await room.attach(pid, ws)
    if not attached:
        return ws
    try:
        async for msg in ws:
            if msg.type != web.WSMsgType.TEXT:
                continue
            if len(msg.data) > 2000:
                await ws.send_json({"type": "error", "message": "Bad message."})
                continue
            try:
                data = json.loads(msg.data)
            except json.JSONDecodeError:
                await ws.send_json({"type": "error", "message": "Bad message."})
                continue
            await room.handle(pid, ws, data)
    finally:
        await room.detach(pid, ws)
    return ws


def lan_address() -> str | None:
    """IPv4 address other devices on this network can open."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
    except OSError:
        return None
    if not ip or ip.startswith("127."):
        return None
    return ip


def startup_lines(port: int, lan: str | None) -> list[str]:
    # Same version on both links. Opening the printed link does not reuse a
    # stale copy of the bare http://127.0.0.1 URL stored by the browser.
    page = f"/?v={STATIC_VERSION}"
    lines = [f"On this computer: http://127.0.0.1:{port}{page}"]
    if lan:
        lines.append(f"Same Wi-Fi: http://{lan}:{port}{page}")
    else:
        lines.append("No LAN address found. Other devices on this Wi-Fi cannot join.")
    return lines


def main() -> None:
    host = os.environ.get("HOST", DEFAULT_HOST)
    port = int(os.environ.get("PORT", str(DEFAULT_PORT)))
    for line in startup_lines(port, lan_address()):
        print(line)
    web.run_app(create_app(), host=host, port=port, print=None)


if __name__ == "__main__":
    main()
