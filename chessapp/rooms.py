"""In-memory rooms. The first two people play; everyone else watches."""

from __future__ import annotations

import asyncio
import secrets
from typing import Any

import chess
from aiohttp import web

from chessapp.game import MODE_LABELS, Game, GameError, describe

CODE_LENGTH = 4
MAX_ROOMS = 400
MAX_CONNECTIONS = 40


class RoomFull(Exception):
    pass


class RoomStore:
    def __init__(self) -> None:
        self.rooms: dict[str, Room] = {}
        self.order: list[str] = []

    def create(self, mode: str = "standard") -> Room:
        self._evict()
        if len(self.rooms) >= MAX_ROOMS:
            raise RoomFull()
        for _ in range(32):
            code = f"{secrets.randbelow(10**CODE_LENGTH):0{CODE_LENGTH}d}"
            if code not in self.rooms:
                room = Room(code, mode)
                self.rooms[code] = room
                self.order.append(code)
                return room
        raise RoomFull()

    def get(self, code: str) -> Room | None:
        return self.rooms.get(code)

    def _evict(self) -> None:
        if len(self.rooms) < MAX_ROOMS:
            return
        for code in list(self.order):
            room = self.rooms.get(code)
            if room and room.connection_count() == 0:
                self.rooms.pop(code, None)
                self.order.remove(code)
                if len(self.rooms) < MAX_ROOMS:
                    return


class Room:
    def __init__(self, code: str, mode: str = "standard"):
        self.code = code
        self.game = Game(mode=mode)
        self.seats: dict[str, str | None] = {"a": None, "b": None}
        self.connections: dict[str, set[web.WebSocketResponse]] = {}
        self.opponent_left = False
        self.lock = asyncio.Lock()

    def connection_count(self) -> int:
        return sum(len(socks) for socks in self.connections.values())

    def seat_of(self, pid: str) -> str | None:
        for seat, holder in self.seats.items():
            if holder == pid:
                return seat
        return None

    def claim(self, pid: str) -> str | None:
        existing = self.seat_of(pid)
        if existing:
            return existing
        for seat in ("a", "b"):
            if self.seats[seat] is None:
                self.seats[seat] = pid
                if self.both_seated():
                    self.opponent_left = False
                return seat
        return None

    def both_seated(self) -> bool:
        return self.seats["a"] is not None and self.seats["b"] is not None

    def spectator_count(self) -> int:
        return sum(
            1
            for pid, socks in self.connections.items()
            if socks and self.seat_of(pid) is None
        )

    async def attach(self, pid: str, ws: web.WebSocketResponse) -> bool:
        async with self.lock:
            if self.connection_count() >= MAX_CONNECTIONS:
                await ws.send_json({"type": "error", "message": "This room is full."})
                await ws.close()
                return False
            self.claim(pid)
            self.connections.setdefault(pid, set()).add(ws)
            await self._broadcast_locked()
            return True

    async def detach(self, pid: str, ws: web.WebSocketResponse) -> None:
        async with self.lock:
            socks = self.connections.get(pid)
            if not socks or ws not in socks:
                return
            socks.discard(ws)
            if not socks:
                self.connections.pop(pid, None)
            await self._broadcast_locked()

    async def handle(self, pid: str, ws: web.WebSocketResponse, data: Any) -> None:
        async with self.lock:
            if not isinstance(data, dict):
                await ws.send_json({"type": "error", "message": "Bad message."})
                return
            try:
                self.apply(pid, data)
            except GameError as err:
                await ws.send_json({"type": "error", "message": str(err)})
                return
            await self._broadcast_locked()

    def apply(self, pid: str, data: dict) -> None:
        kind = data.get("type")
        seat = self.seat_of(pid)
        if kind == "move":
            self._require_player(seat)
            promotion = data.get("promotion")
            self.game.move(seat, str(data.get("from", "")), str(data.get("to", "")), promotion)
            return
        if kind == "buy":
            self._require_player(seat)
            self.game.buy(seat, data.get("piece"), str(data.get("to", "")))  # type: ignore[arg-type]
            return
        if kind == "sell":
            self._require_player(seat)
            self.game.sell(seat, str(data.get("from", "")))  # type: ignore[arg-type]
            return
        if kind == "ready":
            self._require_player(seat)
            self.game.mark_ready(seat)  # type: ignore[arg-type]
            return
        if kind == "resign":
            self._require_player(seat)
            self.game.resign(seat)  # type: ignore[arg-type]
            return
        if kind == "offer_draw":
            self._require_player(seat)
            self.game.offer_draw(seat)  # type: ignore[arg-type]
            return
        if kind == "accept_draw":
            self._require_player(seat)
            self.game.accept_draw(seat)  # type: ignore[arg-type]
            return
        if kind == "decline_draw":
            self._require_player(seat)
            self.game.decline_draw(seat)  # type: ignore[arg-type]
            return
        if kind == "restart":
            if seat is None:
                raise GameError("Spectators can only watch.")
            if not self.game.over:
                raise GameError("Restart is available when the game is over.")
            self.game.restart()
            return
        if kind == "leave":
            self.leave(pid)
            return
        raise GameError("Unknown action.")

    def leave(self, pid: str) -> None:
        seat = self.seat_of(pid)
        if seat is None:
            return
        other = "b" if seat == "a" else "a"
        self.seats[seat] = None
        self.opponent_left = self.seats[other] is not None
        if self.game.draw_offer_seat == seat:
            self.game.draw_offer_seat = None
        if self.game.in_setup():
            self.game.ready[seat] = False

    def _require_player(self, seat: str | None) -> None:
        if seat is None:
            raise GameError("Spectators can only watch.")
        if not self.both_seated():
            raise GameError("Waiting for an opponent.")
        if self.game.over:
            raise GameError("The game is over.")

    def status_text(self, pid: str) -> str:
        game = self.game
        if self.opponent_left and not self.both_seated():
            if self.seat_of(pid):
                notice = "Your opponent left the room."
            else:
                notice = "A player left the room."
            if game.over:
                return f"{notice} {describe(game.over)}"
            return notice
        if game.over:
            return describe(game.over)
        if not self.both_seated():
            return "Waiting for an opponent. Tell them this code."
        if game.in_setup():
            seat = self.seat_of(pid)
            if game.mode == "chest":
                if seat is None:
                    return "Players are building their armies."
                if game.ready.get(seat):
                    return "Waiting for your opponent to be ready."
                color = game.color_of(seat)
                points = game.chest_points_left(color)
                block = game.chest_block(color)
                if block:
                    return f"{block} {points} points left."
                return f"Buy pieces in your half, then press Ready. {points} points left."
            if seat is None:
                return "Players are arranging their pieces."
            if game.ready.get(seat):
                return "Waiting for your opponent to be ready."
            return "Arrange your pieces in your half, then press Ready."
        if game.mode == "sacrifice":
            turn = game.turn_color().capitalize()
            must_capture = any(game.board.is_capture(move) for move in game.board.legal_moves)
            if game.board.is_check() and must_capture:
                return f"{turn} is in check and must capture."
            if game.board.is_check():
                return f"{turn} is in check."
            if must_capture:
                return f"{turn} must capture."
        if game.mode == "killstreak" and game.streak is not None:
            name = game.turn_color().capitalize()
            return f"{name} must move that piece again."
        if game.mode == "puppet":
            actor = game.mover_color()
            other = "black" if actor == "white" else "white"
            name = actor.capitalize()
            if game.pending:
                return f"{name} moves a {other} piece."
            if game.board.is_check():
                return f"{name} is in check."
            return f"{name} moves a {actor} piece, then a {other} piece."
        turn = game.turn_color().capitalize()
        if game.mode == "double":
            left = 1 if game.pending else 2
            noun = "move" if left == 1 else "moves"
            if game.check_square():
                return f"{turn} is in check. {left} {noun} this turn."
            return f"{turn} to move. {left} {noun} this turn."
        if game.check_square():
            return f"{turn} is in check."
        return f"{turn} to move."

    def view(self, pid: str) -> dict:
        seat = self.seat_of(pid)
        game = self.game
        your_color = game.color_of(seat) if seat else None
        both = self.both_seated()
        over = game.over
        arranging = bool(game.in_setup() and seat and both and not game.ready.get(seat))
        ready_ok = arranging and (game.mode != "chest" or game.chest_legal(game.color_of(seat)))
        your_turn = arranging or bool(seat and both and not over and not game.in_setup() and game.seat_to_move() == seat)
        if not game.draw_offer_seat or over:
            draw: str | None = None
        elif seat is None:
            draw = game.color_of(game.draw_offer_seat)
        elif game.draw_offer_seat == seat:
            draw = "you"
        else:
            draw = "opponent"
        check_sq = game.check_square()
        in_check = check_sq is not None and not (game.mode == "puppet" and game.pending)
        fen = game.board.fen()
        visible = None
        last = game.last_move()
        chest = None
        if game.in_setup():
            check_sq = None
            in_check = False
            last = None
            if your_color:
                half = game.half_squares(your_color)
                visible = [chess.square_name(square) for square in sorted(half)]
                fen = game.hidden_fen(your_color)
                legal = game.arrange_map(seat) if arranging else {}
                if game.mode == "chest" and arranging:
                    chest = game.chest_shop(your_color)
            else:
                visible = []
                fen = game.hidden_fen(None)
                legal = {}
        elif game.mode == "fog" and your_color:
            seen = game.visible_squares(your_color)
            visible = [chess.square_name(square) for square in sorted(seen)]
            fen = game.fog_fen(your_color)
            if last and (last["from"] not in visible or last["to"] not in visible):
                last = None
            if check_sq not in visible:
                check_sq = None
            legal = game.fog_legal_map(your_color) if your_turn else {}
        else:
            legal = game.legal_map() if your_turn else {}
        return {
            "type": "state",
            "code": self.code,
            "role": "player" if seat else "spectator",
            "yourColor": your_color,
            "orientation": your_color or "white",
            "yourTurn": your_turn,
            "bothSeated": both,
            "spectatorCount": self.spectator_count(),
            "fen": fen,
            "visible": visible,
            "turn": game.mover_color(),
            "mode": game.mode,
            "modeLabel": MODE_LABELS.get(game.mode, "Standard"),
            "streak": None if game.streak is None else chess.square_name(game.streak),
            "field": game.field_state(),
            "movesLeft": (1 if game.pending else 2) if game.mode in ("double", "puppet") else 1,
            "showMoves": game.mode != "fog",
            "moves": [] if game.mode == "fog" else list(game.log),
            "captured": game.captured(),
            "lastMove": last,
            "inCheck": in_check,
            "checkSquare": check_sq,
            "over": None
            if not over
            else {
                "reason": over["reason"],
                "winner": over["winner"],
                "text": describe(over),
            },
            "drawOffer": draw,
            "legal": legal,
            "chest": chest,
            "status": self.status_text(pid),
            "actions": {
                "move": your_turn,
                "ready": ready_ok,
                "showReady": arranging and not ready_ok,
                "resign": bool(seat and both and not over and not game.in_setup()),
                "offerDraw": bool(
                    seat
                    and both
                    and not over
                    and not game.in_setup()
                    and game.pending == 0
                    and game.streak is None
                    and game.draw_offer_seat is None
                ),
                "answerDraw": bool(
                    seat
                    and both
                    and not over
                    and not game.in_setup()
                    and game.pending == 0
                    and game.streak is None
                    and game.draw_offer_seat not in (None, seat)
                ),
                "restart": bool(seat and over),
            },
        }

    async def _broadcast_locked(self) -> None:
        stale: list[tuple[str, web.WebSocketResponse]] = []
        for pid, socks in list(self.connections.items()):
            payload = self.view(pid)
            for ws in list(socks):
                try:
                    await ws.send_json(payload)
                except (ConnectionResetError, RuntimeError):
                    stale.append((pid, ws))
        for pid, ws in stale:
            socks = self.connections.get(pid)
            if socks is not None:
                socks.discard(ws)
                if not socks:
                    self.connections.pop(pid, None)
