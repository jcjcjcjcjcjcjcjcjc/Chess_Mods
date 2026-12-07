"""The host entrypoint serves the same chess app."""

import asyncio
import json
import unittest
import uuid

import server


def _scope(kind, path, headers):
    return {
        "type": kind,
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 9),
        "server": ("127.0.0.1", 80),
        "subprotocols": [],
    }


class EntrypointTests(unittest.IsolatedAsyncioTestCase):
    async def test_http_room_and_websocket_use_the_same_server(self):
        sent = []

        async def receive_create():
            return {
                "type": "http.request",
                "body": b"{}",
                "more_body": False,
            }

        async def send_create(message):
            sent.append(message)

        scope = _scope(
            "http",
            "/api/rooms",
            [(b"content-type", b"application/json"), (b"host", b"127.0.0.1")],
        )
        scope["method"] = "POST"
        await server.app(scope, receive_create, send_create)
        self.assertEqual(sent[0]["status"], 200)
        body = json.loads(sent[1]["body"])
        self.assertTrue(body["path"].startswith("/room/"))

        code = body["code"]
        player = str(uuid.uuid4())
        ws_sent = []
        incoming = [{"type": "websocket.connect"}]

        async def receive_ws():
            if incoming:
                return incoming.pop(0)
            await ws_done.wait()
            return {"type": "websocket.disconnect"}

        ws_done = asyncio.Event()

        async def send_ws(message):
            ws_sent.append(message)
            if message["type"] == "websocket.send":
                ws_done.set()

        await server.app(
            _scope(
                "websocket",
                f"/ws/{code}",
                [(b"host", b"127.0.0.1"), (b"cookie", f"chess_player={player}".encode())],
            ),
            receive_ws,
            send_ws,
        )
        self.assertEqual(ws_sent[0]["type"], "websocket.accept")
        state = json.loads(ws_sent[1]["text"])
        self.assertEqual(state["type"], "state")
        self.assertEqual(state["code"], code)
        self.assertEqual(state["role"], "player")

    async def asyncTearDown(self):
        async def receive():
            return {"type": "lifespan.shutdown"}

        async def send(_message):
            return None

        await server.app({"type": "lifespan"}, receive, send)


if __name__ == "__main__":
    unittest.main()
