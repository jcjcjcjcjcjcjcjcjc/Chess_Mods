"""Smoke test: creating a room returns a join path, and seats behave."""

import asyncio
import unittest
import uuid

from aiohttp.test_utils import TestClient, TestServer

from chessapp.server import STATIC_VERSION, create_app, startup_lines


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = TestClient(TestServer(create_app()))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def test_create_room_returns_join_path(self):
        response = await self.client.post(
            "/api/rooms",
            json={},
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(response.status, 200)
        body = await response.json()
        self.assertRegex(body["code"], r"^\d{4}$")
        self.assertEqual(body["path"], f"/room/{body['code']}")
        self.assertTrue(body["path"].startswith("/room/"))

        page = await self.client.get(body["path"])
        self.assertEqual(page.status, 200)
        html = await page.text()
        self.assertIn('id="board"', html)
        self.assertIn("Back to main menu", html)
        self.assertIn('id="leave"', html)
        self.assertIn(body["code"], body["path"])

        missing_code = "0000" if body["code"] != "0000" else "0001"
        missing = await self.client.get(f"/room/{missing_code}")
        self.assertEqual(missing.status, 404)

    async def test_players_spectators_and_a_move(self):
        created = await self.client.post("/api/rooms", json={})
        code = (await created.json())["code"]
        sockets = []

        async def connect():
            pid = str(uuid.uuid4())
            ws = await self.client.ws_connect(
                f"/ws/{code}",
                headers={"Cookie": f"chess_player={pid}"},
            )
            state = await ws.receive_json()
            sockets.append(ws)
            return state

        async def latest(ws, state):
            while True:
                try:
                    message = await asyncio.wait_for(ws.receive_json(), timeout=0.25)
                except TimeoutError:
                    return state
                if message["type"] == "state":
                    state = message

        state_a = await connect()
        state_b = await connect()
        state_c = await connect()
        state_a = await latest(sockets[0], state_a)
        state_b = await latest(sockets[1], state_b)
        state_c = await latest(sockets[2], state_c)
        ws_c = sockets[2]

        self.assertEqual(state_a["type"], "state")
        self.assertEqual(state_a["role"], "player")
        self.assertEqual(state_b["role"], "player")
        self.assertNotEqual(state_a["yourColor"], state_b["yourColor"])
        self.assertEqual(state_c["role"], "spectator")
        self.assertIsNone(state_c["yourColor"])
        self.assertEqual(state_c["orientation"], "white")
        self.assertFalse(state_c["actions"]["move"])
        self.assertFalse(state_c["actions"]["resign"])
        self.assertFalse(state_c["actions"]["offerDraw"])
        self.assertFalse(state_c["actions"]["restart"])

        await ws_c.send_json({"type": "resign"})
        spectator_error = await ws_c.receive_json()
        self.assertEqual(spectator_error["type"], "error")
        self.assertIn("Spectators", spectator_error["message"])

        mover = sockets[0] if state_a["yourTurn"] else sockets[1]
        self.assertTrue(state_a["yourTurn"] or state_b["yourTurn"])
        await mover.send_json({"type": "move", "from": "e2", "to": "e4"})
        moved = await mover.receive_json()
        self.assertEqual(moved["type"], "state")
        self.assertEqual(moved["moves"], ["e2-e4"])
        self.assertEqual(moved["captured"], {"white": [], "black": []})
        self.assertEqual(moved["lastMove"], {"from": "e2", "to": "e4"})

        await mover.send_json({"type": "restart"})
        blocked = await mover.receive_json()
        self.assertEqual(blocked["type"], "error")

        await mover.send_json({"type": "resign"})
        resigned = await mover.receive_json()
        self.assertEqual(resigned["over"]["reason"], "resign")
        self.assertTrue(resigned["actions"]["restart"])
        self.assertFalse(resigned["actions"]["move"])

        await ws_c.send_json({"type": "restart"})
        still_watching = None
        for _ in range(6):
            message = await asyncio.wait_for(ws_c.receive_json(), timeout=2)
            if message["type"] == "error":
                still_watching = message
                break
        self.assertIsNotNone(still_watching)
        self.assertIn("Spectators", still_watching["message"])

        await mover.send_json({"type": "restart"})
        restarted = await mover.receive_json()
        self.assertIsNone(restarted["over"])
        self.assertEqual(restarted["moves"], [])
        self.assertEqual(restarted["captured"], {"white": [], "black": []})
        self.assertIn(restarted["yourColor"], ("white", "black"))

        for ws in sockets:
            await ws.close()

    async def test_leaving_notifies_the_opponent_only(self):
        created = await self.client.post("/api/rooms", json={})
        code = (await created.json())["code"]

        async def connect():
            pid = str(uuid.uuid4())
            ws = await self.client.ws_connect(
                f"/ws/{code}",
                headers={"Cookie": f"chess_player={pid}"},
            )
            state = await ws.receive_json()
            return ws, state

        async def latest(ws, state):
            while True:
                try:
                    message = await asyncio.wait_for(ws.receive_json(), timeout=0.25)
                except TimeoutError:
                    return state
                if message["type"] == "state":
                    state = message

        white, state_white = await connect()
        black, state_black = await connect()
        spectator, state_spectator = await connect()
        state_white = await latest(white, state_white)
        state_black = await latest(black, state_black)
        self.assertEqual(state_white["role"], "player")
        self.assertEqual(state_black["role"], "player")
        self.assertEqual(state_spectator["role"], "spectator")
        self.assertTrue(state_white["bothSeated"])
        self.assertNotIn("left", state_white["status"].lower())

        await spectator.send_json({"type": "leave"})
        await spectator.close()
        state_white = await latest(white, state_white)
        state_black = await latest(black, state_black)
        self.assertNotIn("left", state_white["status"].lower())
        self.assertNotIn("left", state_black["status"].lower())
        self.assertTrue(state_white["bothSeated"])
        self.assertEqual(state_white["spectatorCount"], 0)

        watcher, _state_watcher = await connect()
        await white.send_json({"type": "leave"})
        state_black = await latest(black, state_black)
        state_watcher = await latest(watcher, state_black)
        self.assertEqual(state_black["status"], "Your opponent left the room.")
        self.assertFalse(state_black["bothSeated"])
        self.assertFalse(state_black["actions"]["move"])
        self.assertEqual(state_watcher["status"], "A player left the room.")
        self.assertEqual(state_watcher["role"], "spectator")

        newcomer, state_new = await connect()
        state_black = await latest(black, state_black)
        self.assertEqual(state_new["role"], "player")
        self.assertTrue(state_black["bothSeated"])
        self.assertNotIn("left", state_black["status"].lower())

        for ws in (white, black, watcher, newcomer):
            await ws.close()

    async def test_home_and_assets_must_be_revalidated(self):
        home = await self.client.get("/")
        html = await home.text()
        self.assertEqual(home.status, 200)
        self.assertIn("War of Formations", html)
        self.assertIn("War Chest", html)
        self.assertIn("Puppet Master", html)
        self.assertIn("Killstreak", html)
        self.assertIn("Shrinking Field", html)
        self.assertIn("Sacrifice", html)
        self.assertIn('data-mode="sacrifice"', html)
        self.assertIn("A lone king wins.", html)
        self.assertIn('aria-pressed="true"', html)
        self.assertNotIn("<select", html)
        self.assertIn(f"/static/home.js?v={STATIC_VERSION}", html)
        self.assertIn(f'data-asset-version="{STATIC_VERSION}"', html)
        self.assertEqual(home.headers["Cache-Control"], "no-cache")
        for path in ("/static/home.js", "/static/style.css", "/static/game.js"):
            asset = await self.client.get(f"{path}?v={STATIC_VERSION}")
            self.assertEqual(asset.status, 200)
            self.assertEqual(asset.headers["Cache-Control"], "no-cache")


class StartupTests(unittest.TestCase):
    def test_startup_shows_localhost_and_lan(self):
        lines = startup_lines(8000, "192.168.1.20")
        page = f"/?v={STATIC_VERSION}"
        self.assertEqual(lines[0], f"On this computer: http://127.0.0.1:8000{page}")
        self.assertEqual(lines[1], f"Same Wi-Fi: http://192.168.1.20:8000{page}")

    def test_startup_still_shows_localhost_without_lan(self):
        lines = startup_lines(8000, None)
        self.assertEqual(lines[0], f"On this computer: http://127.0.0.1:8000/?v={STATIC_VERSION}")
        self.assertIn("No LAN address", lines[1])


if __name__ == "__main__":
    unittest.main()
