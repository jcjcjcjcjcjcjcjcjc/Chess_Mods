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


MODES = ("standard", "double")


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
        self.log: list[str] = []
        self.white_seat = self.rng.choice(("a", "b"))
        self.draw_offer_seat: str | None = None
        self.over: dict | None = None
        self.settle()

    def color_of(self, seat: str) -> str:
        return "white" if seat == self.white_seat else "black"

    def seat_for(self, color: str) -> str:
        if color == "white":
            return self.white_seat
        return "b" if self.white_seat == "a" else "a"

    def turn_color(self) -> str:
        return "white" if self.board.turn == chess.WHITE else "black"

    def seat_to_move(self) -> str:
        return self.seat_for(self.turn_color())

    def other_seat(self, seat: str) -> str:
        return "b" if seat == "a" else "a"

    def move(self, seat: str, src: str, dst: str, promotion: str | None = None) -> None:
        if self.over:
            raise GameError("The game is over.")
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
        elif move not in self.board.legal_moves:
            raise GameError("Illegal move.")

        self._remember_capture(move)
        self.draw_offer_seat = None
        self.board.push(move)
        self.log.append(format_move(move))
        if self.mode == "double" and self.pending == 0:
            self.pending = 1
            self.board.turn = not self.board.turn
            return
        self.pending = 0
        self.settle()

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

    def _is_current_legal(self, move: chess.Move) -> bool:
        board = self.board
        if not board.is_legal(move) or self._captures_king(move):
            return False
        if self.pending:
            return True
        board.push(move)
        board.turn = not board.turn
        ok = self._safe_second_exists(board)
        board.pop()
        return ok

    def _has_legal_pair(self) -> bool:
        return any(self._is_current_legal(move) for move in self.board.generate_pseudo_legal_moves())

    def resign(self, seat: str) -> None:
        if self.over:
            raise GameError("The game is over.")
        if seat not in ("a", "b"):
            raise GameError("Spectators can only watch.")
        color = self.color_of(seat)
        winner = "black" if color == "white" else "white"
        self.draw_offer_seat = None
        self.over = {"reason": "resign", "winner": winner, "resigned": color}

    def offer_draw(self, seat: str) -> None:
        if self.over:
            raise GameError("The game is over.")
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
        if self.pending:
            raise GameError("Finish your two moves first.")
        if not self.draw_offer_seat or self.draw_offer_seat == seat:
            raise GameError("No draw offer to accept.")
        self.draw_offer_seat = None
        self.over = {"reason": "agreement", "winner": None, "resigned": None}

    def decline_draw(self, seat: str) -> None:
        if self.over:
            raise GameError("The game is over.")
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

    def settle(self) -> None:
        if self.mode == "double":
            self._settle_double()
            return
        board = self.board
        if board.is_checkmate():
            winner = "black" if board.turn == chess.WHITE else "white"
            self.over = {"reason": "checkmate", "winner": winner, "resigned": None}
        elif board.is_insufficient_material():
            self.over = {"reason": "insufficient_material", "winner": None, "resigned": None}
        elif board.is_stalemate():
            self.over = {"reason": "stalemate", "winner": None, "resigned": None}
        elif board.is_repetition(3):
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
        if not self.board.move_stack:
            return None
        move = self.board.move_stack[-1]
        return {
            "from": chess.square_name(move.from_square),
            "to": chess.square_name(move.to_square),
        }

    def legal_map(self) -> dict[str, list[dict]]:
        if self.over:
            return {}
        found: dict[str, dict[str, dict]] = {}
        if self.mode == "double":
            candidates = (
                move
                for move in self.board.generate_pseudo_legal_moves()
                if self._is_current_legal(move)
            )
        else:
            candidates = self.board.legal_moves
        for move in candidates:
            src = chess.square_name(move.from_square)
            dst = chess.square_name(move.to_square)
            slot = found.setdefault(src, {})
            current = slot.get(dst)
            if current is None:
                slot[dst] = {
                    "to": dst,
                    "promotion": bool(move.promotion),
                    "capture": self.board.is_capture(move),
                }
            elif move.promotion:
                current["promotion"] = True
        return {src: list(dests.values()) for src, dests in found.items()}
