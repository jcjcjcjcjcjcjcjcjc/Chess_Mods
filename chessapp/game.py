"""Standard chess rules, with the server as the authority."""

from __future__ import annotations

import random
from typing import Protocol

import chess

PROMOTION = {
    "q": chess.QUEEN,
    "r": chess.ROOK,
    "b": chess.BISHOP,
    "n": chess.KNIGHT,
}


class GameError(Exception):
    """A move or game action the server will not apply."""


class Chooser(Protocol):
    def choice(self, options: tuple[str, str]) -> str:
        """Return one of the options."""


def format_move(move: chess.Move) -> str:
    text = f"{chess.square_name(move.from_square)}-{chess.square_name(move.to_square)}"
    if move.promotion:
        text += chess.piece_symbol(move.promotion)
    return text


def describe(over: dict | None) -> str:
    if not over:
        return ""
    winner = (over.get("winner") or "").capitalize()
    reason = over["reason"]
    if reason == "checkmate":
        return f"Checkmate. {winner} wins."
    if reason == "stalemate":
        return "Stalemate."
    if reason == "threefold":
        return "Draw by threefold repetition."
    if reason == "fifty_move":
        return "Draw by the fifty-move rule."
    if reason == "insufficient_material":
        return "Draw by insufficient material."
    if reason == "resign":
        who = (over.get("resigned") or "").capitalize()
        return f"{who} resigns. {winner} wins."
    if reason == "agreement":
        return "Draw by agreement."
    return "Game over."


MODES = ("standard", "double", "fog", "formations", "chest", "puppet", "killstreak")
MODE_LABELS = {
    "standard": "Standard",
    "double": "Double Trouble",
    "fog": "Fog of War",
    "formations": "War of Formations",
    "chest": "War Chest",
    "puppet": "Puppet Master",
    "killstreak": "Killstreak",
}
CHEST_BUDGET = 39
CHEST_CAP = 12
CHEST_COST = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
}
CHEST_ORDER = (chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
CHEST_COST_BY_SYMBOL = {chess.piece_symbol(kind): kind for kind in CHEST_COST}


def kings_only_board() -> chess.Board:
    """One king on e1 and one on e8. War Chest starts from here."""
    board = chess.Board.empty()
    board.set_piece_at(chess.E1, chess.Piece.from_symbol("K"))
    board.set_piece_at(chess.E8, chess.Piece.from_symbol("k"))
    return board


class Game:
    def __init__(
        self,
        board: chess.Board | None = None,
        rng: Chooser | None = None,
        mode: str = "standard",
    ):
        if mode not in MODES:
            raise GameError("Unknown mode.")
        self.rng = rng or random
        self.mode = mode
        self.pending = 0
        self.taken: dict[str, list[str]] = {"white": [], "black": []}
        self.board = board.copy(stack=True) if board is not None else chess.Board()
        if mode == "chest" and board is None:
            self.board = kings_only_board()
        self.log: list[str] = []
        self.white_seat = self.rng.choice(("a", "b"))
        self.draw_offer_seat: str | None = None
        self.over: dict | None = None
        self.streak: int | None = None
        self.setup = mode in ("formations", "chest")
        self.ready = {"a": False, "b": False}
        self.settle()

    def color_of(self, seat: str) -> str:
        return "white" if seat == self.white_seat else "black"

    def seat_for(self, color: str) -> str:
        if color == "white":
            return self.white_seat
        return "b" if self.white_seat == "a" else "a"

    def turn_color(self) -> str:
        return "white" if self.board.turn == chess.WHITE else "black"

    def mover_color(self) -> str:
        """Player whose turn it is. In Puppet Master that stays put for both moves."""
        if self.mode == "puppet" and self.pending:
            return "black" if self.board.turn == chess.WHITE else "white"
        return self.turn_color()

    def seat_to_move(self) -> str:
        return self.seat_for(self.mover_color())

    def other_seat(self, seat: str) -> str:
        return "b" if seat == "a" else "a"

    def in_setup(self) -> bool:
        return self.mode in ("formations", "chest") and self.setup

    def half_squares(self, color: str) -> set[int]:
        ranks = range(0, 4) if color == "white" else range(4, 8)
        return {square for square in chess.SQUARES if chess.square_rank(square) in ranks}

    def move(self, seat: str, src: str, dst: str, promotion: str | None = None) -> None:
        if self.over:
            raise GameError("The game is over.")
        if self.in_setup():
            self._arrange(seat, src, dst)
            return
        if seat != self.seat_to_move():
            raise GameError("It's not your turn.")
        try:
            from_sq = chess.parse_square(src)
            to_sq = chess.parse_square(dst)
        except (ValueError, TypeError):
            raise GameError("Illegal move.") from None

        promo_piece = None
        if promotion:
            if not isinstance(promotion, str):
                raise GameError("Choose a promotion piece.")
            promo_piece = PROMOTION.get(promotion.lower())
            if promo_piece is None:
                raise GameError("Choose queen, rook, bishop, or knight.")

        piece = self.board.piece_at(from_sq)
        if piece and piece.piece_type == chess.PAWN and chess.square_rank(to_sq) in (0, 7):
            if promo_piece is None:
                raise GameError("Choose a promotion piece.")

        move = chess.Move(from_sq, to_sq, promotion=promo_piece)
        if self.mode == "double":
            if self._captures_king(move) and self.board.is_pseudo_legal(move):
                raise GameError("You cannot capture the king.")
            if not self._is_current_legal(move):
                raise GameError("Illegal move.")
        elif self.mode == "puppet":
            legal = self._puppet_second_ok(move) if self.pending else self._puppet_own_ok(move)
            if not legal:
                raise GameError("Illegal move.")
        elif self.mode == "killstreak":
            if self.streak is not None and from_sq != self.streak:
                raise GameError("Only the capturing piece may move again.")
            if move not in self.board.legal_moves:
                raise GameError("Illegal move.")
        elif move not in self.board.legal_moves:
            raise GameError("Illegal move.")

        streak_capture = (
            self.mode == "killstreak" and self.streak is None and self.board.is_capture(move)
        )
        self._remember_capture(move)
        self.draw_offer_seat = None
        self.board.push(move)
        self.log.append(format_move(move))
        if self.mode == "double" and self.pending == 0:
            self.pending = 1
            # The same player moves again. A null move records that extra turn
            # switch on the stack. Flipping board.turn by hand leaves the stack
            # unable to replay, so a later repetition check plays this move
            # back as the opponent and recolors the piece.
            self.board.push(chess.Move.null())
            return
        if self.mode == "puppet" and self.pending == 0:
            self.pending = 1
            return
        if self.mode == "puppet":
            self.pending = 0
            # Hand the next player their own pieces. The null move is on the
            # stack so repetition can replay it. It is not a piece move, so it
            # does not count toward the fifty-move clock.
            self.board.push(chess.Move.null())
            self.board.halfmove_clock -= 1
            self.settle()
            return
        if self.mode == "killstreak":
            continuing = self.streak is not None
            self.streak = None
            if not continuing and streak_capture:
                self._offer_streak(to_sq)
                return
            self.settle()
            return
        self.pending = 0
        self.settle()

    def stop_streak(self, seat: str) -> None:
        """Decline the optional extra move after a capture."""
        if self.over:
            raise GameError("The game is over.")
        if self.streak is None:
            raise GameError("There is no extra move to stop.")
        if seat != self.seat_to_move():
            raise GameError("It's not your turn.")
        self.draw_offer_seat = None
        self._finish_streak()

    def _offer_streak(self, square: int) -> None:
        """Let the piece that just captured move once more, or end the turn."""
        self.board.push(chess.Move.null())
        self._repair_clocks()
        if any(move.from_square == square for move in self.board.legal_moves):
            self.streak = square
            return
        self._finish_streak()

    def _finish_streak(self) -> None:
        self.streak = None
        self.board.push(chess.Move.null())
        self.settle()

    def _repair_clocks(self) -> None:
        """Null moves stay on the stack so repetition replay keeps piece colors.

        python-chess counts those nulls as plies and may rebuild the clocks
        while checking repetition. Restore the clocks a normal game would
        have: nulls are not plies, and a streak is still one turn.
        """
        moves = list(self.board.move_stack)
        if not moves:
            return
        popped: list[chess.Move] = []
        while self.board.move_stack:
            popped.append(self.board.pop())
        half = self.board.halfmove_clock
        full = self.board.fullmove_number
        sim = self.board.copy(stack=False)
        for move in reversed(popped):
            self.board.push(move)
        for index, move in enumerate(moves):
            if not move:
                # A null after another null hands the finished turn over.
                # The null right after a capture only gives that piece its turn back.
                handing_over = (
                    index > 0 and not moves[index - 1] and sim.turn == chess.BLACK
                )
                sim.push(move)
                if handing_over:
                    full += 1
                continue
            mover_black = sim.turn == chess.BLACK
            captured = sim.is_capture(move)
            pawn = sim.piece_type_at(move.from_square) == chess.PAWN
            sim.push(move)
            half = 0 if captured or pawn else half + 1
            continued = (
                captured and index + 1 < len(moves) and not moves[index + 1]
            )
            if mover_black and not continued:
                full += 1
        self.board.halfmove_clock = half
        self.board.fullmove_number = full

    def _arrange(self, seat: str, src: str, dst: str) -> None:
        """Slide one of your pieces anywhere inside your half. Not a chess move."""
        if self.ready.get(seat):
            raise GameError("You are already ready.")
        try:
            from_sq = chess.parse_square(src)
            to_sq = chess.parse_square(dst)
        except (ValueError, TypeError):
            raise GameError("Illegal move.") from None
        if from_sq == to_sq:
            return
        color = self.color_of(seat)
        friendly = chess.WHITE if color == "white" else chess.BLACK
        half = self.half_squares(color)
        piece = self.board.piece_at(from_sq)
        if piece is None or piece.color != friendly:
            raise GameError("You can only move your own pieces.")
        if from_sq not in half or to_sq not in half:
            raise GameError("Stay inside your half.")
        occupant = self.board.piece_at(to_sq)
        if occupant is not None and occupant.color != friendly:
            raise GameError("You can only move your own pieces.")
        if self.mode == "chest":
            if occupant is not None:
                raise GameError("That square is taken.")
            if piece.piece_type == chess.PAWN and chess.square_rank(to_sq) in (0, 7):
                raise GameError("Pawns cannot stand on that rank.")
            self.board.remove_piece_at(from_sq)
            self.board.set_piece_at(to_sq, piece)
            return
        self.board.remove_piece_at(from_sq)
        if occupant is not None:
            self.board.remove_piece_at(to_sq)
        self.board.set_piece_at(to_sq, piece)
        if occupant is not None:
            self.board.set_piece_at(from_sq, occupant)

    def mark_ready(self, seat: str) -> None:
        if self.over:
            raise GameError("The game is over.")
        if not self.in_setup():
            raise GameError("The game has already started.")
        if self.mode == "chest":
            block = self.chest_block(self.color_of(seat))
            if block:
                raise GameError(block)
        self.ready[seat] = True
        if all(self.ready.values()):
            self._start_formations()

    def _start_formations(self) -> None:
        """Reveal both halves and start a normal game with no castling.

        War of Formations and War Chest both finish setup this way.
        """
        placement = self.board.board_fen()
        self.board = chess.Board(f"{placement} w - - 0 1")
        self.setup = False
        self.log = []
        self.pending = 0
        self.draw_offer_seat = None
        self.settle()

    def hidden_fen(self, color: str | None) -> str:
        """Piece placement with every army except `color` removed.

        Spectators pass None and see no pieces. The clocks and castling
        rights are blank so the FEN cannot describe the hidden side.
        """
        board = self.board.copy(stack=False)
        keep = None if color is None else (chess.WHITE if color == "white" else chess.BLACK)
        for square in list(chess.SQUARES):
            piece = board.piece_at(square)
            if piece is not None and piece.color != keep:
                board.remove_piece_at(square)
        board.castling_rights = chess.BB_EMPTY
        board.ep_square = None
        board.turn = chess.WHITE
        board.halfmove_clock = 0
        board.fullmove_number = 1
        return board.fen()

    def arrange_map(self, seat: str) -> dict[str, list[dict]]:
        if not self.in_setup() or self.ready.get(seat):
            return {}
        color = self.color_of(seat)
        friendly = chess.WHITE if color == "white" else chess.BLACK
        half = self.half_squares(color)
        chest = self.mode == "chest"
        found: dict[str, list[dict]] = {}
        for src in half:
            piece = self.board.piece_at(src)
            if piece is None or piece.color != friendly:
                continue
            dests = []
            for dst in half:
                if dst == src:
                    continue
                if chest and self.board.piece_at(dst) is not None:
                    continue
                if chest and piece.piece_type == chess.PAWN and chess.square_rank(dst) in (0, 7):
                    continue
                dests.append(
                    {"to": chess.square_name(dst), "promotion": False, "capture": False}
                )
            if dests:
                found[chess.square_name(src)] = dests
        return found

    def buy(self, seat: str, symbol: str, dst: str) -> None:
        """Place a shop piece on an empty square in your half. It costs points."""
        self._require_chest_shop(seat)
        key = symbol.lower() if isinstance(symbol, str) else ""
        kind = CHEST_COST_BY_SYMBOL.get(key)
        if kind is None:
            raise GameError("Choose a piece from the shop.")
        try:
            to_sq = chess.parse_square(dst)
        except (ValueError, TypeError):
            raise GameError("Illegal move.") from None
        color = self.color_of(seat)
        if to_sq not in self.half_squares(color):
            raise GameError("Stay inside your half.")
        if self.board.piece_at(to_sq) is not None:
            raise GameError("That square is taken.")
        if kind == chess.PAWN and chess.square_rank(to_sq) in (0, 7):
            raise GameError("Pawns cannot stand on that rank.")
        counts = self.chest_counts(color)
        if counts[kind] >= CHEST_CAP:
            raise GameError("You can only have 12 of those.")
        if CHEST_COST[kind] > self.chest_points_left(color):
            raise GameError("Not enough points.")
        friendly = chess.WHITE if color == "white" else chess.BLACK
        self.board.set_piece_at(to_sq, chess.Piece(kind, friendly))

    def sell(self, seat: str, src: str) -> None:
        """Return one of your placed pieces, other than the king, for its points."""
        self._require_chest_shop(seat)
        try:
            from_sq = chess.parse_square(src)
        except (ValueError, TypeError):
            raise GameError("Illegal move.") from None
        color = self.color_of(seat)
        friendly = chess.WHITE if color == "white" else chess.BLACK
        piece = self.board.piece_at(from_sq)
        if piece is None or piece.color != friendly or from_sq not in self.half_squares(color):
            raise GameError("You can only sell your own pieces.")
        if piece.piece_type == chess.KING:
            raise GameError("The king stays.")
        self.board.remove_piece_at(from_sq)

    def _require_chest_shop(self, seat: str) -> None:
        if self.over:
            raise GameError("The game is over.")
        if self.mode != "chest" or not self.in_setup():
            raise GameError("The shop is closed.")
        if seat not in ("a", "b"):
            raise GameError("Spectators can only watch.")
        if self.ready.get(seat):
            raise GameError("You are already ready.")

    def chest_counts(self, color: str) -> dict[int, int]:
        friendly = chess.WHITE if color == "white" else chess.BLACK
        counts = {kind: 0 for kind in (*CHEST_COST, chess.KING)}
        for square in chess.SQUARES:
            piece = self.board.piece_at(square)
            if piece is None or piece.color != friendly:
                continue
            counts[piece.piece_type] = counts.get(piece.piece_type, 0) + 1
        return counts

    def chest_spent(self, color: str) -> int:
        counts = self.chest_counts(color)
        return sum(CHEST_COST[kind] * counts[kind] for kind in CHEST_COST)

    def chest_points_left(self, color: str) -> int:
        return CHEST_BUDGET - self.chest_spent(color)

    def chest_block(self, color: str) -> str | None:
        """Why this army cannot press Ready, or None when it can."""
        friendly = chess.WHITE if color == "white" else chess.BLACK
        half = self.half_squares(color)
        counts = {kind: 0 for kind in (*CHEST_COST, chess.KING)}
        outside = False
        pawn_rank = False
        for square in chess.SQUARES:
            piece = self.board.piece_at(square)
            if piece is None or piece.color != friendly:
                continue
            counts[piece.piece_type] = counts.get(piece.piece_type, 0) + 1
            if square not in half:
                outside = True
            if piece.piece_type == chess.PAWN and chess.square_rank(square) in (0, 7):
                pawn_rank = True
        if counts.get(chess.KING) != 1:
            return "Each army keeps its king."
        if self.chest_spent(color) > CHEST_BUDGET:
            return "That army costs more than 39 points."
        if any(counts[kind] > CHEST_CAP for kind in CHEST_COST):
            return "You can only have 12 of one piece."
        if pawn_rank:
            return "Pawns cannot stand on that rank."
        if outside:
            return "Stay inside your half."
        return None

    def chest_legal(self, color: str) -> bool:
        return self.chest_block(color) is None

    def chest_shop(self, color: str) -> dict:
        """What this player may buy or sell. Squares are the only legal drops."""
        counts = self.chest_counts(color)
        left = self.chest_points_left(color)
        half = self.half_squares(color)
        empty = [square for square in sorted(half) if self.board.piece_at(square) is None]
        stock = []
        for kind in CHEST_ORDER:
            count = counts[kind]
            squares: list[str] = []
            if count < CHEST_CAP and left >= CHEST_COST[kind]:
                for square in empty:
                    if kind == chess.PAWN and chess.square_rank(square) in (0, 7):
                        continue
                    squares.append(chess.square_name(square))
            stock.append(
                {
                    "id": chess.piece_symbol(kind),
                    "cost": CHEST_COST[kind],
                    "count": count,
                    "squares": squares,
                }
            )
        friendly = chess.WHITE if color == "white" else chess.BLACK
        sell = [
            chess.square_name(square)
            for square in sorted(half)
            if (piece := self.board.piece_at(square))
            and piece.color == friendly
            and piece.piece_type != chess.KING
        ]
        return {
            "points": left,
            "budget": CHEST_BUDGET,
            "cap": CHEST_CAP,
            "legal": self.chest_legal(color),
            "stock": stock,
            "sell": sell,
        }

    def captured(self) -> dict[str, list[str]]:
        """Pieces each side has taken this game, in the order they were taken."""
        return {"white": list(self.taken["white"]), "black": list(self.taken["black"])}

    def _remember_capture(self, move: chess.Move) -> None:
        victim = self.board.piece_at(move.to_square)
        if self.board.is_en_passant(move):
            victim = chess.Piece(chess.PAWN, not self.board.turn)
        if victim is None or victim.piece_type == chess.KING:
            return
        side = "white" if self.board.turn == chess.WHITE else "black"
        self.taken[side].append(chess.piece_symbol(victim.piece_type))

    def _captures_king(self, move: chess.Move) -> bool:
        victim = self.board.piece_at(move.to_square)
        return victim is not None and victim.piece_type == chess.KING

    def _safe_second_exists(self, board: chess.Board) -> bool:
        for move in board.legal_moves:
            if self._captures_king_on(board, move):
                continue
            return True
        return False

    def _captures_king_on(self, board: chess.Board, move: chess.Move) -> bool:
        victim = board.piece_at(move.to_square)
        return victim is not None and victim.piece_type == chess.KING

    def _puppet_second_ok(self, move: chess.Move) -> bool:
        """A normal move of an opponent piece. Their king may be left in check."""
        return self.board.is_pseudo_legal(move) and not self._captures_king(move)

    def _puppet_own_ok(self, move: chess.Move) -> bool:
        """A normal move of your own piece that still leaves them a piece to move.

        Pins and check apply here: the move has to leave your own king safe.
        """
        board = self.board
        if not board.is_legal(move) or self._captures_king(move):
            return False
        board.push(move)
        try:
            return any(self._puppet_second_ok(candidate) for candidate in board.generate_pseudo_legal_moves())
        finally:
            board.pop()

    def _is_current_legal(self, move: chess.Move) -> bool:
        board = self.board
        if not board.is_legal(move) or self._captures_king(move):
            return False
        if self.pending:
            return True
        board.push(move)
        board.push(chess.Move.null())
        try:
            return self._safe_second_exists(board)
        finally:
            board.pop()
            board.pop()

    def _has_legal_pair(self) -> bool:
        return any(self._is_current_legal(move) for move in self.board.generate_pseudo_legal_moves())

    def resign(self, seat: str) -> None:
        if self.over:
            raise GameError("The game is over.")
        if self.in_setup():
            raise GameError("Finish arranging first.")
        if seat not in ("a", "b"):
            raise GameError("Spectators can only watch.")
        color = self.color_of(seat)
        winner = "black" if color == "white" else "white"
        self.draw_offer_seat = None
        self.over = {"reason": "resign", "winner": winner, "resigned": color}

    def offer_draw(self, seat: str) -> None:
        if self.over:
            raise GameError("The game is over.")
        if self.in_setup():
            raise GameError("Finish arranging first.")
        if self.streak is not None:
            raise GameError("Finish this turn first.")
        if self.pending:
            raise GameError("Finish your two moves first.")
        if self.draw_offer_seat == seat:
            raise GameError("You already offered a draw.")
        if self.draw_offer_seat:
            raise GameError("Answer the draw offer first.")
        self.draw_offer_seat = seat

    def accept_draw(self, seat: str) -> None:
        if self.over:
            raise GameError("The game is over.")
        if self.streak is not None:
            raise GameError("Finish this turn first.")
        if self.pending:
            raise GameError("Finish your two moves first.")
        if not self.draw_offer_seat or self.draw_offer_seat == seat:
            raise GameError("No draw offer to accept.")
        self.draw_offer_seat = None
        self.over = {"reason": "agreement", "winner": None, "resigned": None}

    def decline_draw(self, seat: str) -> None:
        if self.over:
            raise GameError("The game is over.")
        if self.streak is not None:
            raise GameError("Finish this turn first.")
        if self.pending:
            raise GameError("Finish your two moves first.")
        if not self.draw_offer_seat or self.draw_offer_seat == seat:
            raise GameError("No draw offer to decline.")
        self.draw_offer_seat = None

    def restart(self) -> None:
        mode = self.mode
        self.__init__(rng=self.rng, mode=mode)

    def _settle_double(self) -> None:
        if self.pending:
            return
        board = self.board
        in_check = board.is_check()
        has_pair = self._has_legal_pair()
        if in_check and not has_pair:
            winner = "black" if board.turn == chess.WHITE else "white"
            self.over = {"reason": "checkmate", "winner": winner, "resigned": None}
        elif board.is_insufficient_material():
            self.over = {"reason": "insufficient_material", "winner": None, "resigned": None}
        elif not in_check and not has_pair:
            self.over = {"reason": "stalemate", "winner": None, "resigned": None}
        elif board.is_repetition(3):
            self.over = {"reason": "threefold", "winner": None, "resigned": None}
        elif board.halfmove_clock >= 100 and has_pair:
            self.over = {"reason": "fifty_move", "winner": None, "resigned": None}

    def _settle_puppet(self) -> None:
        if self.pending:
            return
        board = self.board
        has_move = any(
            self._puppet_own_ok(move) for move in board.generate_pseudo_legal_moves()
        )
        in_check = board.is_check()
        if in_check and not has_move:
            winner = "black" if board.turn == chess.WHITE else "white"
            self.over = {"reason": "checkmate", "winner": winner, "resigned": None}
        elif board.is_insufficient_material():
            self.over = {"reason": "insufficient_material", "winner": None, "resigned": None}
        elif not in_check and not has_move:
            self.over = {"reason": "stalemate", "winner": None, "resigned": None}
        elif board.is_repetition(3):
            self.over = {"reason": "threefold", "winner": None, "resigned": None}
        elif board.halfmove_clock >= 100 and has_move:
            self.over = {"reason": "fifty_move", "winner": None, "resigned": None}

    def settle(self) -> None:
        if self.in_setup():
            return
        if self.mode == "double":
            self._settle_double()
            return
        if self.mode == "puppet":
            self._settle_puppet()
            return
        board = self.board
        repeated = False
        if self.mode == "killstreak":
            # Repetition replays the stack and rebuilds clocks from the null
            # bookkeeping moves. Record the result, then put the clocks back.
            repeated = board.is_repetition(3)
            self._repair_clocks()
        if board.is_checkmate():
            winner = "black" if board.turn == chess.WHITE else "white"
            self.over = {"reason": "checkmate", "winner": winner, "resigned": None}
        elif board.is_insufficient_material():
            self.over = {"reason": "insufficient_material", "winner": None, "resigned": None}
        elif board.is_stalemate():
            self.over = {"reason": "stalemate", "winner": None, "resigned": None}
        elif repeated or (self.mode != "killstreak" and board.is_repetition(3)):
            self.over = {"reason": "threefold", "winner": None, "resigned": None}
        elif board.is_fifty_moves():
            self.over = {"reason": "fifty_move", "winner": None, "resigned": None}

    def check_square(self) -> str | None:
        if not self.board.is_check():
            return None
        king = self.board.king(self.board.turn)
        if king is None:
            return None
        return chess.square_name(king)

    def last_move(self) -> dict | None:
        for move in reversed(self.board.move_stack):
            if not move:
                continue
            return {
                "from": chess.square_name(move.from_square),
                "to": chess.square_name(move.to_square),
            }
        return None

    def visible_squares(self, color: str) -> set[int]:
        """Squares this color can see in Fog of War.

        A player sees their own half (the bottom four ranks) and a 3 by 3
        around every friendly piece, including pieces still on that half. A
        piece on the front rank of the half therefore also sees the three
        squares immediately ahead in enemy territory.
        """
        own_ranks = range(0, 4) if color == "white" else range(4, 8)
        friendly = chess.WHITE if color == "white" else chess.BLACK
        visible: set[int] = set()
        for square in chess.SQUARES:
            if chess.square_rank(square) in own_ranks:
                visible.add(square)
            piece = self.board.piece_at(square)
            if piece is None or piece.color != friendly:
                continue
            file = chess.square_file(square)
            rank = chess.square_rank(square)
            for file_delta in (-1, 0, 1):
                for rank_delta in (-1, 0, 1):
                    next_file = file + file_delta
                    next_rank = rank + rank_delta
                    if 0 <= next_file < 8 and 0 <= next_rank < 8:
                        visible.add(chess.square(next_file, next_rank))
        return visible

    def fog_board(self, color: str) -> chess.Board:
        """Real board with every piece this color cannot see removed."""
        visible = self.visible_squares(color)
        board = self.board.copy(stack=False)
        for square in list(chess.SQUARES):
            if board.piece_at(square) is not None and square not in visible:
                board.remove_piece_at(square)
        if board.ep_square is not None and board.ep_square not in visible:
            board.ep_square = None
        return board

    def fog_fen(self, color: str) -> str:
        return self.fog_board(color).fen()

    def fog_legal_map(self, color: str) -> dict[str, list[dict]]:
        """Legal hints from the visible board, so hidden pieces are not revealed."""
        if self.over or self.turn_color() != color:
            return {}
        board = self.fog_board(color)
        return self._destinations(self._visible_moves(board), board)

    def _visible_moves(self, board: chess.Board):
        if board.king(chess.WHITE) is None or board.king(chess.BLACK) is None:
            for move in board.generate_pseudo_legal_moves():
                board.push(move)
                mover = not board.turn
                king = board.king(mover)
                safe = king is not None and not board.is_attacked_by(not mover, king)
                board.pop()
                if safe:
                    yield move
            return
        yield from board.legal_moves

    def _destinations(self, moves, board: chess.Board) -> dict[str, list[dict]]:
        found: dict[str, dict[str, dict]] = {}
        for move in moves:
            src = chess.square_name(move.from_square)
            dst = chess.square_name(move.to_square)
            slot = found.setdefault(src, {})
            current = slot.get(dst)
            if current is None:
                slot[dst] = {
                    "to": dst,
                    "promotion": bool(move.promotion),
                    "capture": board.is_capture(move),
                }
            elif move.promotion:
                current["promotion"] = True
        return {src: list(dests.values()) for src, dests in found.items()}

    def legal_map(self) -> dict[str, list[dict]]:
        if self.over:
            return {}
        if self.mode == "double":
            candidates = (
                move
                for move in self.board.generate_pseudo_legal_moves()
                if self._is_current_legal(move)
            )
        elif self.mode == "killstreak" and self.streak is not None:
            candidates = (
                move for move in self.board.legal_moves if move.from_square == self.streak
            )
        elif self.mode == "puppet":
            if self.pending:
                candidates = (
                    move
                    for move in self.board.generate_pseudo_legal_moves()
                    if self._puppet_second_ok(move)
                )
            else:
                candidates = (
                    move
                    for move in self.board.generate_pseudo_legal_moves()
                    if self._puppet_own_ok(move)
                )
        else:
            candidates = self.board.legal_moves
        return self._destinations(candidates, self.board)
