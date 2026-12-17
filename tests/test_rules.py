"""Rule checks against the server's chess game, backed by python-chess."""

import json
import unittest
from pathlib import Path

import chess

from chessapp.game import Game, GameError, shrink_bounds
from chessapp.rooms import Room


class Scripted:
    def __init__(self, values):
        self.values = list(values)

    def choice(self, options):
        pick = self.values.pop(0)
        if pick not in options:
            raise AssertionError((pick, options))
        return pick


def play(game, moves):
    for src, dst, *rest in moves:
        promotion = rest[0] if rest else None
        game.move(game.seat_to_move(), src, dst, promotion)


class RuleTests(unittest.TestCase):
    def make(self, board=None, picks=("a", "b"), mode="standard"):
        return Game(board=board, rng=Scripted(list(picks)), mode=mode)

    def test_castling_kingside_and_queenside(self):
        game = self.make()
        play(
            game,
            [
                ("e2", "e4"),
                ("e7", "e5"),
                ("g1", "f3"),
                ("b8", "c6"),
                ("f1", "c4"),
                ("g8", "f6"),
                ("e1", "g1"),
            ],
        )
        self.assertEqual(game.log[-1], "e1-g1")
        self.assertEqual(game.board.piece_at(chess.G1).piece_type, chess.KING)
        self.assertEqual(game.board.piece_at(chess.F1).piece_type, chess.ROOK)
        self.assertIsNone(game.over)

        queenside = self.make()
        play(
            queenside,
            [
                ("d2", "d4"),
                ("d7", "d5"),
                ("c1", "f4"),
                ("c8", "f5"),
                ("b1", "c3"),
                ("b8", "c6"),
                ("d1", "d2"),
                ("d8", "d7"),
                ("e1", "c1"),
            ],
        )
        self.assertEqual(queenside.log[-1], "e1-c1")
        self.assertEqual(queenside.board.piece_at(chess.C1).piece_type, chess.KING)
        self.assertEqual(queenside.board.piece_at(chess.D1).piece_type, chess.ROOK)

    def test_castling_through_check_is_rejected(self):
        board = chess.Board("4k3/8/8/8/5r2/8/8/R3K2R w KQ - 0 1")
        game = self.make(board)
        before = game.board.fen()
        with self.assertRaises(GameError):
            game.move(game.seat_to_move(), "e1", "g1")
        self.assertEqual(game.board.fen(), before)
        self.assertEqual(game.log, [])
        game.move(game.seat_to_move(), "e1", "c1")
        self.assertEqual(game.log, ["e1-c1"])

    def test_en_passant(self):
        game = self.make()
        play(
            game,
            [
                ("e2", "e4"),
                ("a7", "a6"),
                ("e4", "e5"),
                ("d7", "d5"),
                ("e5", "d6"),
            ],
        )
        self.assertEqual(game.log[-1], "e5-d6")
        self.assertIsNone(game.board.piece_at(chess.parse_square("d5")))
        pawn = game.board.piece_at(chess.parse_square("d6"))
        self.assertIsNotNone(pawn)
        self.assertEqual(pawn.piece_type, chess.PAWN)
        self.assertEqual(pawn.color, chess.WHITE)

    def test_promotion_suffix_and_rejection(self):
        fen = "8/P7/8/4k3/8/4K3/8/8 w - - 0 1"
        for piece, symbol in (("q", chess.QUEEN), ("r", chess.ROOK), ("b", chess.BISHOP), ("n", chess.KNIGHT)):
            game = self.make(chess.Board(fen))
            with self.assertRaises(GameError) as caught:
                game.move(game.seat_to_move(), "a7", "a8")
            self.assertIn("promotion", str(caught.exception).lower())
            self.assertEqual(game.log, [])
            self.assertEqual(game.board.piece_at(chess.A7).piece_type, chess.PAWN)

            game.move(game.seat_to_move(), "a7", "a8", piece)
            self.assertEqual(game.log, [f"a7-a8{piece}"])
            promoted = game.board.piece_at(chess.A8)
            self.assertEqual(promoted.piece_type, symbol)
            self.assertEqual(promoted.color, chess.WHITE)

    def test_check_and_checkmate(self):
        game = self.make()
        play(game, [("e2", "e4"), ("f7", "f6"), ("d1", "h5")])
        self.assertIsNone(game.over)
        self.assertTrue(game.board.is_check())
        self.assertEqual(game.check_square(), "e8")

        mate = self.make()
        play(mate, [("f2", "f3"), ("e7", "e5"), ("g2", "g4"), ("d8", "h4")])
        self.assertEqual(mate.over["reason"], "checkmate")
        self.assertEqual(mate.over["winner"], "black")
        self.assertEqual(mate.log[-1], "d8-h4")
        self.assertEqual(mate.check_square(), "e1")
        with self.assertRaises(GameError):
            mate.move(mate.seat_to_move(), "e1", "f2")

    def test_stalemate(self):
        loaded = self.make(chess.Board("k7/2Q5/1K6/8/8/8/8/8 b - - 0 1"))
        self.assertEqual(loaded.over["reason"], "stalemate")

        game = self.make(chess.Board("k7/8/1K6/2Q5/8/8/8/8 w - - 0 1"))
        self.assertIsNone(game.over)
        game.move(game.seat_to_move(), "c5", "c7")
        self.assertEqual(game.over["reason"], "stalemate")
        self.assertIsNone(game.over["winner"])

    def test_threefold_repetition(self):
        game = self.make()
        sequence = [
            ("b1", "c3"),
            ("b8", "c6"),
            ("c3", "b1"),
            ("c6", "b8"),
            ("b1", "c3"),
            ("b8", "c6"),
            ("c3", "b1"),
            ("c6", "b8"),
        ]
        for index, move in enumerate(sequence):
            game.move(game.seat_to_move(), *move)
            if index < len(sequence) - 1:
                self.assertIsNone(game.over)
        self.assertEqual(game.over["reason"], "threefold")

    def test_fifty_move_rule(self):
        game = self.make(chess.Board("4k3/8/8/8/3R4/8/8/4K3 w - - 99 60"))
        self.assertIsNone(game.over)
        game.move(game.seat_to_move(), "d4", "d5")
        self.assertEqual(game.log, ["d4-d5"])
        self.assertEqual(game.over["reason"], "fifty_move")
        self.assertTrue(game.board.is_fifty_moves() or game.board.halfmove_clock >= 100)

    def test_insufficient_material(self):
        game = self.make(chess.Board("4k3/8/8/8/8/8/4p3/4K3 w - - 0 1"))
        self.assertIsNone(game.over)
        game.move(game.seat_to_move(), "e1", "e2")
        self.assertEqual(game.board.piece_at(chess.E2).piece_type, chess.KING)
        self.assertEqual(game.over["reason"], "insufficient_material")

        lone = self.make(chess.Board("8/8/8/4k3/8/4K3/8/8 w - - 0 1"))
        self.assertEqual(lone.over["reason"], "insufficient_material")

    def test_pin_and_illegal_move_rejected(self):
        game = self.make(chess.Board("4r3/8/8/8/8/8/4B3/4K3 w - - 0 1"))
        before = game.board.fen()
        with self.assertRaises(GameError):
            game.move(game.seat_to_move(), "e2", "a6")
        self.assertEqual(game.board.fen(), before)

        start = self.make()
        with self.assertRaises(GameError):
            start.move(start.seat_to_move(), "e2", "e5")
        self.assertEqual(start.log, [])
        wrong = start.other_seat(start.seat_to_move())
        with self.assertRaisesRegex(GameError, "turn"):
            start.move(wrong, "e7", "e5")

    def test_draw_resign_and_restart(self):
        game = self.make(picks=("a", "b"))
        self.assertEqual(game.white_seat, "a")
        game.offer_draw("a")
        game.move(game.seat_to_move(), "e2", "e4")
        self.assertIsNone(game.draw_offer_seat)

        game.offer_draw("b")
        game.decline_draw("a")
        self.assertIsNone(game.draw_offer_seat)
        self.assertIsNone(game.over)

        game.offer_draw("a")
        game.accept_draw("b")
        self.assertEqual(game.over["reason"], "agreement")

        game.restart()
        self.assertEqual(game.white_seat, "b")
        self.assertEqual(game.log, [])
        self.assertEqual(game.captured(), {"white": [], "black": []})
        self.assertIsNone(game.over)
        self.assertEqual(game.board.fen(), chess.STARTING_FEN)

        game.resign("b")
        self.assertEqual(game.color_of("b"), "white")
        self.assertEqual(game.over["reason"], "resign")
        self.assertEqual(game.over["winner"], "black")
        self.assertEqual(game.over["resigned"], "white")

    def test_captured_pieces_follow_takes_and_clear_on_restart(self):
        game = self.make()
        self.assertEqual(game.captured(), {"white": [], "black": []})
        play(game, [("e2", "e4"), ("d7", "d5"), ("e4", "d5"), ("d8", "d5")])
        self.assertEqual(game.captured(), {"white": ["p"], "black": ["p"]})

        passant = self.make()
        play(passant, [("e2", "e4"), ("a7", "a6"), ("e4", "e5"), ("d7", "d5"), ("e5", "d6")])
        self.assertEqual(passant.captured(), {"white": ["p"], "black": []})

        fen = "1p6/P7/8/4k3/8/4K3/8/8 w - - 0 1"
        promo = self.make(chess.Board(fen))
        promo.move(promo.seat_to_move(), "a7", "b8", "q")
        self.assertEqual(promo.captured()["white"], ["p"])
        self.assertEqual(promo.board.piece_at(chess.B8).piece_type, chess.QUEEN)

        game.restart()
        self.assertEqual(game.captured(), {"white": [], "black": []})
        self.assertEqual(game.log, [])

    def test_double_trouble_takes_two_moves(self):
        game = self.make(mode="double", picks=("a", "b"))
        seat = game.seat_to_move()
        self.assertEqual(game.turn_color(), "white")
        game.move(seat, "e2", "e4")
        self.assertEqual(game.pending, 1)
        self.assertEqual(game.turn_color(), "white")
        self.assertEqual(game.log, ["e2-e4"])
        with self.assertRaisesRegex(GameError, "turn"):
            game.move(game.other_seat(seat), "e7", "e5")
        game.move(seat, "g1", "f3")
        self.assertEqual(game.pending, 0)
        self.assertEqual(game.turn_color(), "black")
        self.assertEqual(game.log, ["e2-e4", "g1-f3"])

        same = self.make(mode="double", picks=("a",))
        who = same.seat_to_move()
        same.move(who, "e2", "e4")
        same.move(who, "e4", "e5")
        self.assertEqual(same.log, ["e2-e4", "e4-e5"])
        self.assertEqual(same.board.piece_at(chess.E5).piece_type, chess.PAWN)
        self.assertEqual(same.turn_color(), "black")

    def test_double_trouble_return_keeps_color_and_passes_the_turn(self):
        # The rook steps aside and back once that piece placement has
        # already occurred. The return used to be replayed as Black.
        game = self.make(mode="double", picks=("a", "b"))
        white = game.seat_to_move()
        game.move(white, "g1", "h3")
        game.move(white, "h3", "g5")
        black = game.seat_to_move()
        game.move(black, "g8", "h6")
        game.move(black, "h6", "g8")
        self.assertEqual(game.turn_color(), "white")
        white = game.seat_to_move()
        game.move(white, "h1", "g1")
        game.move(white, "g1", "h1")
        self.assertEqual(game.pending, 0)
        self.assertEqual(game.turn_color(), "black")
        rook = game.board.piece_at(chess.H1)
        self.assertEqual(rook.piece_type, chess.ROOK)
        self.assertEqual(rook.color, chess.WHITE)
        self.assertEqual(game.board.piece_at(chess.E1).color, chess.WHITE)
        self.assertEqual(game.board.piece_at(chess.G1), None)
        knight = game.board.piece_at(chess.G8)
        self.assertEqual(knight.piece_type, chess.KNIGHT)
        self.assertEqual(knight.color, chess.BLACK)

    def test_double_trouble_blocks_king_capture_mid_turn(self):
        fen = "k7/8/8/8/2N5/8/P7/7K w - - 0 1"
        game = self.make(chess.Board(fen), mode="double", picks=("a",))
        seat = game.seat_to_move()
        game.move(seat, "c4", "b6")
        self.assertEqual(game.pending, 1)
        with self.assertRaisesRegex(GameError, "king"):
            game.move(seat, "b6", "a8")
        self.assertEqual(game.board.piece_at(chess.A8).piece_type, chess.KING)
        self.assertEqual(game.pending, 1)
        game.move(seat, "a2", "a3")
        self.assertEqual(game.pending, 0)
        self.assertEqual(game.turn_color(), "black")

    def test_double_trouble_mate_needs_two_moves(self):
        fen = "7k/8/8/8/8/8/3n4/K1q5 w - - 0 1"
        board = chess.Board(fen)
        self.assertTrue(board.is_check())
        self.assertFalse(board.is_checkmate())
        self.assertIn(chess.Move.from_uci("a1a2"), board.legal_moves)
        game = self.make(board, mode="double", picks=("a",))
        self.assertEqual(game.over["reason"], "checkmate")
        self.assertEqual(game.over["winner"], "black")

    def fog_room(self, board=None):
        room = Room("4242", "fog")
        room.game = self.make(board, picks=("a",), mode="fog")
        room.seats = {"a": "white", "b": "black"}
        return room

    def test_fog_own_half_hides_the_enemy(self):
        room = self.fog_room()
        white = room.view("white")
        black = room.view("black")
        self.assertEqual(white["modeLabel"], "Fog of War")
        self.assertEqual(black["modeLabel"], "Fog of War")
        for rank in "1234":
            for file in "abcdefgh":
                self.assertIn(file + rank, white["visible"])
        for rank in "5678":
            for file in "abcdefgh":
                self.assertIn(file + rank, black["visible"])
        self.assertNotIn("e7", white["visible"])
        self.assertNotIn("a8", white["visible"])
        self.assertNotIn("e2", black["visible"])
        self.assertNotIn("a1", black["visible"])
        self.assertFalse(any(ch.islower() for ch in white["fen"].split()[0]))
        self.assertFalse(any(ch.isupper() for ch in black["fen"].split()[0]))
        self.assertNotIn("e7", json.dumps(white))
        self.assertNotIn("a8", json.dumps(white))
        self.assertNotIn("e2", json.dumps(black))
        pawn_moves = {item["to"] for item in white["legal"]["e2"]}
        self.assertIn("e4", pawn_moves)

    def test_fog_reveals_a_piece_that_enters_your_half(self):
        room = self.fog_room()
        play(room.game, [("e2", "e3"), ("e7", "e5")])
        hidden = room.view("white")
        self.assertNotIn("e5", hidden["visible"])
        self.assertIsNone(room.game.fog_board("white").piece_at(chess.E5))
        self.assertNotIn("e5", json.dumps(hidden))
        play(room.game, [("d2", "d3"), ("e5", "e4")])
        revealed = room.view("white")
        self.assertIn("e4", revealed["visible"])
        pawn = room.game.fog_board("white").piece_at(chess.E4)
        self.assertIsNotNone(pawn)
        self.assertEqual(pawn.color, chess.BLACK)

    def test_fog_vision_follows_a_piece_and_then_vanishes(self):
        board = chess.Board(None)
        board.set_piece_at(chess.A1, chess.Piece.from_symbol("K"))
        board.set_piece_at(chess.H8, chess.Piece.from_symbol("k"))
        board.set_piece_at(chess.D4, chess.Piece.from_symbol("N"))
        board.set_piece_at(chess.D7, chess.Piece.from_symbol("p"))
        board.set_piece_at(chess.C5, chess.Piece.from_symbol("p"))
        board.set_piece_at(chess.B8, chess.Piece.from_symbol("r"))
        board.turn = chess.WHITE

        room = self.fog_room(board.copy())
        before = room.game.visible_squares("white")
        self.assertNotIn(chess.D7, before)
        self.assertIn(chess.C5, before)
        play(room.game, [("d4", "e6")])
        seen = room.game.visible_squares("white")
        for square in ("d5", "e5", "f5", "d6", "e6", "f6", "d7", "e7", "f7"):
            self.assertIn(chess.parse_square(square), seen)
        self.assertNotIn(chess.C5, seen)
        self.assertNotIn(chess.C7, seen)
        self.assertNotIn(chess.D8, seen)
        self.assertNotIn(chess.B8, seen)
        self.assertEqual(room.game.fog_board("white").piece_at(chess.D7).piece_type, chess.PAWN)
        self.assertIsNone(room.game.fog_board("white").piece_at(chess.B8))
        self.assertNotIn("b8", json.dumps(room.view("white")))

        play(room.game, [("h8", "h7"), ("e6", "d4")])
        left = room.game.visible_squares("white")
        self.assertNotIn(chess.D7, left)
        self.assertNotIn(chess.E6, left)
        self.assertIsNone(room.game.fog_board("white").piece_at(chess.D7))
        self.assertNotIn("d7", json.dumps(room.view("white")))

        captured = self.fog_room(board.copy())
        play(captured.game, [("d4", "e6"), ("d7", "e6")])
        gone = captured.game.visible_squares("white")
        self.assertNotIn(chess.E6, gone)
        self.assertIsNone(captured.game.fog_board("white").piece_at(chess.E6))
        self.assertNotIn("e6", json.dumps(captured.view("white")))
        self.assertEqual(captured.game.board.piece_at(chess.E6).piece_type, chess.PAWN)

    def test_fog_omits_the_move_log_and_keeps_captures(self):
        room = self.fog_room()
        play(room.game, [("e2", "e4"), ("d7", "d5")])
        before = room.view("white")
        self.assertIn("d5", before["visible"])
        self.assertIn("d5", {item["to"] for item in before["legal"].get("e4", [])})
        self.assertNotIn("a8", json.dumps(before))
        self.assertNotIn("e6", before["visible"])
        play(room.game, [("e4", "d5")])
        white = room.view("white")
        black = room.view("black")
        self.assertEqual(white["moves"], [])
        self.assertEqual(black["moves"], [])
        self.assertFalse(white["showMoves"])
        self.assertEqual(white["captured"]["white"], ["p"])
        self.assertEqual(black["captured"]["white"], ["p"])
        self.assertEqual(room.game.log, ["e2-e4", "d7-d5", "e4-d5"])
        self.assertNotIn("a8", json.dumps(white))
        self.assertNotIn("d8", json.dumps(white))

    def test_fog_edge_piece_reveals_three_squares_ahead(self):
        board = chess.Board(None)
        board.set_piece_at(chess.E1, chess.Piece.from_symbol("K"))
        board.set_piece_at(chess.E8, chess.Piece.from_symbol("k"))
        board.set_piece_at(chess.E4, chess.Piece.from_symbol("P"))
        board.set_piece_at(chess.D5, chess.Piece.from_symbol("n"))
        board.set_piece_at(chess.E5, chess.Piece.from_symbol("b"))
        board.set_piece_at(chess.F5, chess.Piece.from_symbol("r"))
        board.set_piece_at(chess.E6, chess.Piece.from_symbol("q"))
        board.turn = chess.WHITE
        room = self.fog_room(board)
        white = room.view("white")
        fog = room.game.fog_board("white")
        for square in ("d5", "e5", "f5"):
            self.assertIn(square, white["visible"])
            self.assertIsNotNone(fog.piece_at(chess.parse_square(square)))
        self.assertNotIn("e6", white["visible"])
        self.assertIsNone(fog.piece_at(chess.E6))
        payload = json.dumps(white)
        self.assertNotIn("e6", payload)
        self.assertNotIn("q", white["fen"].split()[0])

        behind = chess.Board(None)
        behind.set_piece_at(chess.E1, chess.Piece.from_symbol("K"))
        behind.set_piece_at(chess.E8, chess.Piece.from_symbol("k"))
        behind.set_piece_at(chess.E2, chess.Piece.from_symbol("P"))
        behind.set_piece_at(chess.D5, chess.Piece.from_symbol("n"))
        behind.turn = chess.WHITE
        quiet = self.fog_room(behind)
        hidden = quiet.view("white")
        self.assertNotIn("d5", hidden["visible"])
        self.assertIsNone(quiet.game.fog_board("white").piece_at(chess.D5))
        self.assertNotIn("d5", json.dumps(hidden))

    def formations_room(self):
        room = Room("4242", "formations")
        room.game = self.make(picks=("a",), mode="formations")
        room.seats = {"a": "white", "b": "black"}
        return room

    def test_formations_hides_each_setup_until_both_are_ready(self):
        room = self.formations_room()
        game = room.game
        white = game.seat_for("white")
        black = game.seat_for("black")
        game.move(white, "f1", "a3")
        game.move(black, "e7", "d5")
        self.assertEqual(game.board.piece_at(chess.A3).piece_type, chess.BISHOP)
        self.assertEqual(game.board.piece_at(chess.D5).piece_type, chess.PAWN)

        white_view = room.view("white")
        black_view = room.view("black")
        watcher = room.view("watcher")
        seen_by_white = chess.Board(white_view["fen"])
        seen_by_black = chess.Board(black_view["fen"])
        seen_by_watcher = chess.Board(watcher["fen"])
        self.assertEqual(seen_by_white.piece_at(chess.A3).piece_type, chess.BISHOP)
        self.assertIsNone(seen_by_white.piece_at(chess.D5))
        self.assertIsNone(seen_by_white.piece_at(chess.E7))
        self.assertIsNone(seen_by_black.piece_at(chess.A3))
        self.assertIsNone(seen_by_black.piece_at(chess.E2))
        self.assertEqual(seen_by_black.piece_at(chess.D5).piece_type, chess.PAWN)
        self.assertEqual(seen_by_watcher.occupied, 0)
        self.assertEqual(watcher["visible"], [])
        self.assertNotIn("a3", json.dumps(black_view))
        self.assertNotIn("d5", json.dumps(white_view))
        self.assertNotIn("a3", json.dumps(watcher))
        self.assertTrue(white_view["actions"]["ready"])
        self.assertTrue(black_view["actions"]["move"])

        game.mark_ready(white)
        still_hidden = room.view("black")
        self.assertIsNone(chess.Board(still_hidden["fen"]).piece_at(chess.A3))
        self.assertNotIn("a3", json.dumps(still_hidden))
        self.assertFalse(room.view("white")["actions"]["ready"])
        self.assertEqual(room.view("white")["status"], "Waiting for your opponent to be ready.")

    def test_formations_reveals_the_board_when_both_are_ready(self):
        room = self.formations_room()
        game = room.game
        white = game.seat_for("white")
        black = game.seat_for("black")
        game.move(white, "f1", "a3")
        game.move(black, "e7", "d5")
        game.mark_ready(white)
        game.mark_ready(black)
        self.assertFalse(game.setup)
        self.assertEqual(game.turn_color(), "white")
        for pid in ("white", "black", "watcher"):
            view = room.view(pid)
            board = chess.Board(view["fen"])
            self.assertEqual(board.piece_at(chess.A3).piece_type, chess.BISHOP)
            self.assertEqual(board.piece_at(chess.A3).color, chess.WHITE)
            self.assertEqual(board.piece_at(chess.D5).piece_type, chess.PAWN)
            self.assertEqual(board.piece_at(chess.D5).color, chess.BLACK)
            self.assertIsNone(view["visible"])
            self.assertFalse(view["actions"]["ready"])
        self.assertTrue(room.view("white")["yourTurn"])
        self.assertFalse(room.view("black")["yourTurn"])
        self.assertEqual(room.view("white")["status"], "White to move.")
        pawn_moves = {item["to"] for item in room.view("white")["legal"]["e2"]}
        self.assertIn("e4", pawn_moves)

    def test_formations_allows_a_setup_standard_chess_would_forbid(self):
        game = self.make(mode="formations", picks=("a",))
        white = game.seat_for("white")
        self.assertNotIn(chess.Move.from_uci("f1a3"), chess.Board().legal_moves)
        game.move(white, "f1", "a3")
        game.move(white, "e2", "e3")
        game.move(white, "d2", "e4")
        bishops = [
            square
            for square in chess.SQUARES
            if (piece := game.board.piece_at(square))
            and piece.color == chess.WHITE
            and piece.piece_type == chess.BISHOP
        ]
        colors = {(chess.square_file(square) + chess.square_rank(square)) % 2 for square in bishops}
        self.assertEqual(len(bishops), 2)
        self.assertEqual(colors, {0})
        for square in (chess.E3, chess.E4):
            piece = game.board.piece_at(square)
            self.assertEqual(piece.piece_type, chess.PAWN)
            self.assertEqual(piece.color, chess.WHITE)
        with self.assertRaisesRegex(GameError, "half"):
            game.move(white, "e4", "e5")
        with self.assertRaisesRegex(GameError, "own pieces"):
            game.move(white, "d7", "d6")

    def test_formations_starts_without_castling(self):
        game = self.make(mode="formations", picks=("a",))
        white = game.seat_for("white")
        black = game.seat_for("black")
        game.mark_ready(white)
        game.mark_ready(black)
        self.assertEqual(game.board.castling_rights, chess.BB_EMPTY)
        self.assertNotIn(chess.Move.from_uci("e1g1"), game.board.legal_moves)
        self.assertNotIn(chess.Move.from_uci("e1c1"), game.board.legal_moves)
        self.assertIn(chess.Move.from_uci("e2e4"), game.board.legal_moves)
        with self.assertRaisesRegex(GameError, "Illegal"):
            game.move(white, "e1", "g1")
        game.move(white, "e2", "e4")
        self.assertEqual(game.board.piece_at(chess.E4).piece_type, chess.PAWN)
        self.assertNotIn(chess.Move.from_uci("e8g8"), game.board.legal_moves)
        self.assertIn(chess.Move.from_uci("e7e5"), game.board.legal_moves)

    def test_puppet_opening_moves_white_pieces_twice_in_a_row(self):
        game = self.make(mode="puppet", picks=("a",))
        white = game.seat_for("white")
        black = game.seat_for("black")
        game.move(white, "e2", "e4")
        self.assertEqual(game.pending, 1)
        self.assertEqual(game.mover_color(), "white")
        with self.assertRaisesRegex(GameError, "not your turn"):
            game.move(black, "a7", "a6")
        game.move(white, "a7", "a6")
        self.assertEqual(game.pending, 0)
        self.assertEqual(game.mover_color(), "black")
        game.move(black, "a6", "a5")
        game.move(black, "a2", "a3")
        self.assertEqual(game.mover_color(), "white")
        game.move(white, "a3", "a4")
        replay = chess.Board()
        colors = []
        for move in game.board.move_stack:
            if move:
                colors.append("white" if replay.piece_at(move.from_square).color == chess.WHITE else "black")
            replay.push(move)
        self.assertEqual(colors, ["white", "black", "black", "white", "white"])
        self.assertEqual(game.log, ["e2-e4", "a7-a6", "a6-a5", "a2-a3", "a3-a4"])

    def test_puppet_own_move_must_save_your_king_and_theirs_can_wait(self):
        pinned = self.make(chess.Board("4r3/8/8/8/8/8/4B3/4K3 w - - 0 1"), mode="puppet", picks=("a",))
        with self.assertRaisesRegex(GameError, "Illegal"):
            pinned.move(pinned.seat_for("white"), "e2", "d3")

        board = chess.Board("4k3/4b3/8/8/8/8/4K3/4R3 w - - 0 1")
        game = self.make(board, mode="puppet", picks=("a",))
        white = game.seat_for("white")
        black = game.seat_for("black")
        game.move(white, "e2", "d2")
        offered = {item["to"] for item in game.legal_map()["e7"]}
        self.assertIn("d6", offered)
        game.move(white, "e7", "d6")
        self.assertTrue(game.board.is_check())
        self.assertEqual(game.mover_color(), "black")
        self.assertIsNone(game.over)
        with self.assertRaisesRegex(GameError, "Illegal"):
            game.move(black, "d6", "c5")
        game.move(black, "e8", "d8")
        self.assertFalse(game.board.is_check())
        self.assertEqual(game.pending, 1)

    def test_puppet_checkmate_is_no_own_piece_escape(self):
        board = chess.Board("7k/6Q1/6K1/8/8/8/8/8 b - - 0 1")
        game = self.make(board, mode="puppet", picks=("a",))
        self.assertEqual(game.over["reason"], "checkmate")
        self.assertEqual(game.over["winner"], "white")
        self.assertEqual(game.legal_map(), {})

    def test_puppet_stalemate_when_the_side_to_move_has_no_piece_move(self):
        board = chess.Board("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
        game = self.make(board, mode="puppet", picks=("a",))
        self.assertEqual(game.over["reason"], "stalemate")

    def test_puppet_allows_en_passant_and_castling_and_hides_illegal_moves(self):
        ep = self.make(chess.Board("4k3/8/8/8/3p4/8/4P3/4K3 w - - 0 1"), mode="puppet", picks=("a",))
        white = ep.seat_for("white")
        ep.move(white, "e2", "e4")
        ep.move(white, "d4", "e3")
        self.assertIsNone(ep.board.piece_at(chess.E4))
        self.assertEqual(ep.board.piece_at(chess.E3).piece_type, chess.PAWN)
        self.assertEqual(ep.board.piece_at(chess.E3).color, chess.BLACK)
        self.assertEqual(ep.captured()["black"], ["p"])

        castle = self.make(chess.Board("4k3/8/8/8/5r2/8/8/R3K2R w KQ - 0 1"), mode="puppet", picks=("a",))
        white = castle.seat_for("white")
        with self.assertRaisesRegex(GameError, "Illegal"):
            castle.move(white, "e1", "g1")
        castle.move(white, "e1", "c1")
        self.assertEqual(castle.board.piece_at(chess.C1).piece_type, chess.KING)
        self.assertEqual(castle.pending, 1)

        room = Room("4242", "puppet")
        room.game = self.make(picks=("a",), mode="puppet")
        room.seats = {"a": "white", "b": "black"}
        view = room.view("white")
        self.assertEqual(view["modeLabel"], "Puppet Master")
        self.assertIn("e2", view["legal"])
        self.assertNotIn("e7", view["legal"])
        self.assertNotIn("e7", json.dumps(view["legal"]))
        room.game.move(room.game.seat_for("white"), "e2", "e4")
        second = room.view("white")
        self.assertNotIn("e2", second["legal"])
        self.assertIn("e7", second["legal"])
        self.assertIn("e5", {item["to"] for item in second["legal"]["e7"]})
        self.assertFalse(room.view("black")["yourTurn"])
        with self.assertRaisesRegex(GameError, "two moves"):
            room.game.offer_draw(room.game.seat_for("white"))

        promo = self.make(chess.Board("7k/4P3/8/8/8/8/8/4K3 w - - 0 1"), mode="puppet", picks=("a",))
        promo.move(promo.seat_for("white"), "e7", "e8", "q")
        self.assertEqual(promo.board.piece_at(chess.E8).piece_type, chess.QUEEN)
        self.assertEqual(promo.board.piece_at(chess.E8).color, chess.WHITE)
        self.assertEqual(promo.pending, 1)

    def test_puppet_fifty_move_and_repetition_use_the_turn(self):
        long = chess.Board()
        long.halfmove_clock = 100
        game = self.make(long, mode="puppet", picks=("a",))
        self.assertEqual(game.over["reason"], "fifty_move")

        game = self.make(mode="puppet", picks=("a",))
        cycle = [
            ("g1", "f3"),
            ("b8", "c6"),
            ("c6", "b8"),
            ("f3", "g1"),
        ]
        play(game, cycle)
        self.assertIsNone(game.over)
        play(game, cycle)
        self.assertEqual(game.over["reason"], "threefold")

    def chest_room(self):
        room = Room("4242", "chest")
        room.game = self.make(picks=("a",), mode="chest")
        room.seats = {"a": "white", "b": "black"}
        return room

    def test_chest_shop_hides_the_other_army_and_prices_the_pieces(self):
        room = self.chest_room()
        game = room.game
        white = game.seat_for("white")
        black = game.seat_for("black")
        self.assertEqual(game.chest_points_left("white"), 39)
        self.assertEqual(game.board.piece_at(chess.E1).piece_type, chess.KING)
        self.assertIsNone(game.board.piece_at(chess.E2))
        self.assertTrue(game.chest_legal("white"))

        white_view = room.view("white")
        pawn = next(item for item in white_view["chest"]["stock"] if item["id"] == "p")
        self.assertEqual(pawn["cost"], 1)
        self.assertIn("a2", pawn["squares"])
        self.assertNotIn("a1", pawn["squares"])
        self.assertNotIn("e1", pawn["squares"])
        self.assertNotIn("a5", pawn["squares"])
        self.assertEqual(white_view["modeLabel"], "War Chest")
        self.assertTrue(white_view["actions"]["ready"])
        self.assertFalse(white_view["actions"]["showReady"])
        self.assertIn("39 points", white_view["status"])

        game.buy(white, "q", "d4")
        self.assertEqual(game.chest_points_left("white"), 30)
        hidden = room.view("black")
        self.assertIsNone(chess.Board(hidden["fen"]).piece_at(chess.D4))
        self.assertNotIn("d4", json.dumps(hidden))
        self.assertIsNone(chess.Board(room.view("watcher")["fen"]).piece_at(chess.D4))
        self.assertEqual(room.view("white")["chest"]["points"], 30)

        game.sell(white, "d4")
        self.assertEqual(game.chest_points_left("white"), 39)
        self.assertIsNone(game.board.piece_at(chess.D4))
        with self.assertRaisesRegex(GameError, "king stays"):
            game.sell(white, "e1")
        with self.assertRaisesRegex(GameError, "taken"):
            game.buy(white, "n", "e1")
        with self.assertRaisesRegex(GameError, "rank"):
            game.buy(white, "p", "a1")
        with self.assertRaisesRegex(GameError, "rank"):
            game.buy(black, "p", "a8")
        with self.assertRaisesRegex(GameError, "half"):
            game.buy(white, "p", "a5")
        with self.assertRaisesRegex(GameError, "shop"):
            game.buy(white, "k", "d1")
        game.buy(black, "p", "a7")
        game.move(white, "e1", "d1")
        self.assertEqual(game.board.piece_at(chess.D1).piece_type, chess.KING)
        game.buy(white, "p", "a2")
        with self.assertRaisesRegex(GameError, "rank"):
            game.move(white, "a2", "a1")

    def test_chest_caps_a_piece_at_twelve_and_refunds_a_sale(self):
        game = self.make(mode="chest", picks=("a",))
        white = game.seat_for("white")
        squares = []
        for rank in "234":
            for file in "abcdefgh":
                squares.append(file + rank)
        for square in squares[:12]:
            game.buy(white, "p", square)
        self.assertEqual(game.chest_counts("white")[chess.PAWN], 12)
        self.assertEqual(game.chest_points_left("white"), 27)
        shop = game.chest_shop("white")
        pawn = next(item for item in shop["stock"] if item["id"] == "p")
        self.assertEqual(pawn["squares"], [])
        with self.assertRaisesRegex(GameError, "12"):
            game.buy(white, "p", "e4")
        game.sell(white, squares[0])
        self.assertEqual(game.chest_points_left("white"), 28)
        self.assertTrue(game.chest_shop("white")["stock"][0]["squares"])
        queens = ["a1", "b1", "c1", "d1"]
        fresh = self.make(mode="chest", picks=("a",))
        seat = fresh.seat_for("white")
        for square in queens:
            fresh.buy(seat, "q", square)
        self.assertEqual(fresh.chest_points_left("white"), 3)
        with self.assertRaisesRegex(GameError, "points"):
            fresh.buy(seat, "q", "f1")
        fresh.buy(seat, "n", "f1")
        self.assertEqual(fresh.chest_points_left("white"), 0)

    def test_chest_ready_stays_closed_until_the_army_is_legal(self):
        room = self.chest_room()
        game = room.game
        white = game.seat_for("white")
        game.board.set_piece_at(chess.A1, chess.Piece.from_symbol("P"))
        self.assertFalse(game.chest_legal("white"))
        view = room.view("white")
        self.assertFalse(view["actions"]["ready"])
        self.assertTrue(view["actions"]["showReady"])
        with self.assertRaisesRegex(GameError, "rank"):
            game.mark_ready(white)
        game.board.remove_piece_at(chess.A1)
        for square in (chess.A4, chess.B4, chess.C4, chess.D4, chess.F4, chess.G4, chess.H4, chess.A3, chess.B3, chess.C3, chess.D3, chess.E3, chess.F3):
            game.board.set_piece_at(square, chess.Piece.from_symbol("P"))
        self.assertEqual(game.chest_counts("white")[chess.PAWN], 13)
        with self.assertRaisesRegex(GameError, "12"):
            game.mark_ready(white)

    def test_chest_reveals_both_armies_and_plays_without_castling(self):
        game = self.make(mode="chest", picks=("a",))
        white = game.seat_for("white")
        black = game.seat_for("black")
        game.mark_ready(white)
        game.mark_ready(black)
        self.assertEqual(game.over["reason"], "insufficient_material")

        game = self.make(mode="chest", picks=("a",))
        white = game.seat_for("white")
        black = game.seat_for("black")
        game.buy(white, "p", "e2")
        game.buy(white, "r", "h1")
        game.buy(white, "r", "a1")
        game.buy(black, "p", "e7")
        self.assertTrue(game.chest_legal("white"))
        game.mark_ready(white)
        with self.assertRaisesRegex(GameError, "already ready"):
            game.buy(white, "n", "b1")
        hidden = game.hidden_fen("black")
        self.assertIsNone(chess.Board(hidden).piece_at(chess.E2))
        game.mark_ready(black)
        self.assertFalse(game.setup)
        self.assertEqual(game.turn_color(), "white")
        self.assertEqual(game.board.castling_rights, chess.BB_EMPTY)
        self.assertIn(chess.Move.from_uci("e2e4"), game.board.legal_moves)
        self.assertNotIn(chess.Move.from_uci("e1g1"), game.board.legal_moves)
        self.assertNotIn(chess.Move.from_uci("e1c1"), game.board.legal_moves)
        game.move(white, "e2", "e4")
        self.assertEqual(game.board.piece_at(chess.E4).piece_type, chess.PAWN)
        self.assertIn(chess.Move.from_uci("e7e5"), game.board.legal_moves)
        with self.assertRaisesRegex(GameError, "shop is closed"):
            game.buy(black, "n", "b8")

    def test_killstreak_capture_allows_one_more_move_by_that_piece(self):
        game = self.make(mode="killstreak", picks=("a",))
        white = game.seat_for("white")
        black = game.seat_for("black")
        game.move(white, "e2", "e4")
        self.assertIsNone(game.streak)
        self.assertEqual(game.mover_color(), "black")
        game.move(black, "d7", "d5")
        game.move(white, "e4", "d5")
        self.assertEqual(game.streak, chess.D5)
        self.assertEqual(game.mover_color(), "white")
        self.assertEqual(game.board.fullmove_number, 2)
        self.assertEqual(game.board.halfmove_clock, 0)
        with self.assertRaisesRegex(GameError, "capturing piece"):
            game.move(white, "a2", "a3")
        with self.assertRaisesRegex(GameError, "this turn"):
            game.offer_draw(white)
        game.move(white, "d5", "d6")
        self.assertIsNone(game.streak)
        self.assertEqual(game.mover_color(), "black")
        self.assertEqual(game.board.piece_at(chess.D6).piece_type, chess.PAWN)
        self.assertEqual(game.board.fullmove_number, 2)
        with self.assertRaisesRegex(GameError, "not your turn"):
            game.move(white, "d6", "d7")

        room = Room("4242", "killstreak")
        room.game = self.make(picks=("a",), mode="killstreak")
        room.seats = {"a": "white", "b": "black"}
        room.game.move(room.game.seat_for("white"), "e2", "e4")
        room.game.move(room.game.seat_for("black"), "d7", "d5")
        room.game.move(room.game.seat_for("white"), "e4", "d5")
        view = room.view("white")
        self.assertEqual(view["streak"], "d5")
        self.assertEqual(set(view["legal"]), {"d5"})
        self.assertNotIn("e2", json.dumps(view["legal"]))
        self.assertNotIn("stop", view["actions"])
        self.assertFalse(view["actions"]["offerDraw"])
        self.assertIn("must move that piece again", view["status"])
        self.assertFalse(room.view("black")["yourTurn"])

    def test_killstreak_second_capture_does_not_grant_a_third_move(self):
        board = chess.Board("4r2k/8/8/4n3/4R3/8/8/4K3 w - - 0 1")
        game = self.make(board, mode="killstreak", picks=("a",))
        white = game.seat_for("white")
        game.move(white, "e4", "e5")
        self.assertEqual(game.streak, chess.E5)
        with self.assertRaisesRegex(GameError, "Illegal"):
            game.move(white, "e5", "d5")
        game.move(white, "e5", "e8")
        self.assertIsNone(game.streak)
        self.assertEqual(game.mover_color(), "black")
        self.assertEqual(game.board.piece_at(chess.E8).piece_type, chess.ROOK)
        self.assertEqual(game.board.piece_at(chess.E8).color, chess.WHITE)
        self.assertIsNone(game.board.piece_at(chess.E5))
        self.assertEqual(game.captured()["white"], ["n", "r"])
        with self.assertRaisesRegex(GameError, "not your turn"):
            game.move(white, "e8", "e7")

    def test_killstreak_rejects_a_capture_that_cannot_be_followed(self):
        blocked = chess.Board("3RK3/3p4/2P5/8/8/8/8/4k3 w - - 0 1")
        quiet = self.make(blocked, mode="killstreak", picks=("a",))
        before = quiet.board.fen()
        with self.assertRaisesRegex(GameError, "cannot move again"):
            quiet.move(quiet.seat_for("white"), "c6", "d7")
        self.assertEqual(quiet.board.fen(), before)
        self.assertIsNone(quiet.streak)

        mate = self.make(
            chess.Board("2kR4/3pK3/1QP5/8/8/8/8/8 w - - 0 1"),
            mode="killstreak",
            picks=("a",),
        )
        mate.move(mate.seat_for("white"), "c6", "d7")
        self.assertIsNone(mate.streak)
        self.assertEqual(mate.over["reason"], "checkmate")
        self.assertEqual(mate.over["winner"], "white")

        stalemate = self.make(
            chess.Board("k7/P1K5/pQ6/1P6/8/8/8/8 w - - 0 1"),
            mode="killstreak",
            picks=("a",),
        )
        stalemate.move(stalemate.seat_for("white"), "b5", "a6")
        self.assertIsNone(stalemate.streak)
        self.assertEqual(stalemate.over["reason"], "stalemate")

        trapped = self.make(
            chess.Board("4k3/8/8/8/8/2n5/PPB5/rKN5 w - - 0 1"),
            mode="killstreak",
            picks=("a",),
        )
        self.assertEqual(trapped.over["reason"], "checkmate")
        self.assertEqual(trapped.over["winner"], "black")

    def test_killstreak_keeps_castling_en_passant_promotion_and_mate(self):
        castle = self.make(
            chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"),
            mode="killstreak",
            picks=("a",),
        )
        castle.move(castle.seat_for("white"), "e1", "g1")
        self.assertIsNone(castle.streak)
        self.assertEqual(castle.board.piece_at(chess.G1).piece_type, chess.KING)
        self.assertEqual(castle.mover_color(), "black")

        ep = self.make(
            chess.Board("4k3/3p4/8/4P3/8/8/8/4K3 b - - 0 1"),
            mode="killstreak",
            picks=("a",),
        )
        ep.move(ep.seat_for("black"), "d7", "d5")
        ep.move(ep.seat_for("white"), "e5", "d6")
        self.assertEqual(ep.streak, chess.D6)
        self.assertIsNone(ep.board.piece_at(chess.D5))
        ep.move(ep.seat_for("white"), "d6", "d7")
        self.assertEqual(ep.board.piece_at(chess.D7).piece_type, chess.PAWN)
        self.assertEqual(ep.mover_color(), "black")
        self.assertEqual(ep.board.fullmove_number, 2)

        promo = self.make(
            chess.Board("1p2k3/P7/8/8/8/8/8/4K3 w - - 0 1"),
            mode="killstreak",
            picks=("a",),
        )
        promo.move(promo.seat_for("white"), "a7", "b8", "q")
        self.assertEqual(promo.board.piece_at(chess.B8).piece_type, chess.QUEEN)
        self.assertEqual(promo.streak, chess.B8)
        promo.move(promo.seat_for("white"), "b8", "b7")
        self.assertEqual(promo.mover_color(), "black")
        self.assertIsNone(promo.streak)

        mate = self.make(
            chess.Board("7k/6Q1/6K1/8/8/8/8/8 b - - 0 1"),
            mode="killstreak",
            picks=("a",),
        )
        self.assertEqual(mate.over["reason"], "checkmate")

        finishing = self.make(
            chess.Board("7k/6p1/5K2/8/8/6Q1/8/8 w - - 0 1"),
            mode="killstreak",
            picks=("a",),
        )
        finishing.move(finishing.seat_for("white"), "g3", "g7")
        self.assertEqual(finishing.streak, chess.G7)
        self.assertIsNone(finishing.over)
        finishing.move(finishing.seat_for("white"), "g7", "g8")
        self.assertIsNone(finishing.streak)
        self.assertEqual(finishing.mover_color(), "black")

    def test_killstreak_clocks_repetition_and_fifty_move(self):
        board = chess.Board("4k3/8/8/8/3p4/2P5/8/4K3 b - - 0 1")
        game = self.make(board, mode="killstreak", picks=("a",))
        black = game.seat_for("black")
        white = game.seat_for("white")
        game.move(black, "d4", "c3")
        self.assertEqual(game.streak, chess.C3)
        self.assertEqual(game.mover_color(), "black")
        self.assertEqual(game.board.fullmove_number, 1)
        self.assertEqual(game.board.halfmove_clock, 0)
        game.move(black, "c3", "c2")
        self.assertIsNone(game.streak)
        self.assertEqual(game.mover_color(), "white")
        self.assertEqual(game.board.fullmove_number, 2)
        self.assertEqual(game.board.halfmove_clock, 0)

        quiet = self.make(
            chess.Board("4k3/8/8/8/8/8/p7/R3K3 w - - 4 1"),
            mode="killstreak",
            picks=("a",),
        )
        quiet.move(quiet.seat_for("white"), "a1", "a2")
        quiet.move(quiet.seat_for("white"), "a2", "a3")
        self.assertEqual(quiet.board.halfmove_clock, 1)
        self.assertEqual(quiet.board.fullmove_number, 1)
        self.assertEqual(quiet.mover_color(), "black")

        long = chess.Board()
        long.halfmove_clock = 100
        drawn = self.make(long, mode="killstreak", picks=("a",))
        self.assertEqual(drawn.over["reason"], "fifty_move")

        cycle = self.make(mode="killstreak", picks=("a",))
        for _ in range(2):
            cycle.move(cycle.seat_for("white"), "g1", "f3")
            cycle.move(cycle.seat_for("black"), "b8", "c6")
            cycle.move(cycle.seat_for("white"), "f3", "g1")
            cycle.move(cycle.seat_for("black"), "c6", "b8")
        self.assertEqual(cycle.over["reason"], "threefold")

    def test_shrinking_field_drops_edges_on_a_schedule(self):
        self.assertEqual(shrink_bounds(0), (0, 7, 0, 7))
        self.assertEqual(shrink_bounds(9), (0, 7, 0, 7))
        self.assertEqual(shrink_bounds(10), (1, 6, 0, 7))
        self.assertEqual(shrink_bounds(19), (1, 6, 0, 7))
        self.assertEqual(shrink_bounds(20), (1, 6, 1, 6))
        self.assertEqual(shrink_bounds(30), (2, 5, 1, 6))
        self.assertEqual(shrink_bounds(40), (2, 5, 2, 5))
        self.assertEqual(shrink_bounds(80), (2, 5, 2, 5))

        room = Room("4242", "shrink")
        room.game = self.make(picks=("a",), mode="shrink")
        room.seats = {"a": "white", "b": "black"}
        opening = room.view("white")["field"]
        self.assertEqual(opening["left"], "a")
        self.assertEqual(opening["right"], "h")
        self.assertIn("a1", opening["drop"])
        self.assertIn("h8", opening["drop"])
        self.assertNotIn("e4", opening["drop"])

        game = room.game
        white = game.seat_for("white")
        black = game.seat_for("black")
        moves = [
            (white, "e2", "e4"),
            (black, "e7", "e5"),
            (white, "g1", "f3"),
            (black, "b8", "c6"),
            (white, "f1", "c4"),
            (black, "g8", "f6"),
            (white, "d2", "d3"),
            (black, "d7", "d6"),
            (white, "c2", "c3"),
            (black, "b7", "b6"),
        ]
        for seat, src, dst in moves:
            game.move(seat, src, dst)
        self.assertIsNone(game.over)
        self.assertIsNone(game.board.piece_at(chess.A1))
        self.assertIsNone(game.board.piece_at(chess.H8))
        self.assertIsNone(game.board.piece_at(chess.A2))
        self.assertEqual(game.board.piece_at(chess.E1).piece_type, chess.KING)
        self.assertEqual(game.board.piece_at(chess.E8).piece_type, chess.KING)
        self.assertIn("r", game.captured()["white"])
        self.assertIn("r", game.captured()["black"])
        field = room.view("white")["field"]
        self.assertEqual((field["left"], field["right"], field["bottom"], field["top"]), ("b", "g", "1", "8"))
        self.assertIn("b1", field["drop"])
        self.assertIn("g8", field["drop"])
        self.assertNotIn("a1", field["drop"])
        self.assertNotIn("e4", field["drop"])
        with self.assertRaisesRegex(GameError, "Illegal"):
            game.move(white, "f3", "h4")
        self.assertEqual(game.board.piece_at(chess.F3).piece_type, chess.KNIGHT)

    def test_shrinking_field_kings_outside_lose_or_draw(self):
        lost = self.make(
            chess.Board("1n2k3/8/8/8/8/8/K7/1N6 w - - 0 1"),
            mode="shrink",
            picks=("a",),
        )
        sequence = [
            ("white", "b1", "c3"),
            ("black", "b8", "c6"),
            ("white", "c3", "e4"),
            ("black", "c6", "e5"),
            ("white", "e4", "c5"),
            ("black", "e5", "c4"),
            ("white", "c5", "a4"),
            ("black", "c4", "a3"),
            ("white", "a4", "b6"),
            ("black", "a3", "b5"),
        ]
        for color, src, dst in sequence:
            lost.move(lost.seat_for(color), src, dst)
        self.assertEqual(lost.over["reason"], "field")
        self.assertEqual(lost.over["winner"], "black")
        self.assertIsNone(lost.board.king(chess.WHITE))
        self.assertIsNotNone(lost.board.king(chess.BLACK))

        drawn = self.make(
            chess.Board("7k/8/n7/8/8/8/K7/1N6 w - - 0 1"),
            mode="shrink",
            picks=("a",),
        )
        both = [
            ("white", "b1", "c3"),
            ("black", "a6", "c5"),
            ("white", "c3", "e4"),
            ("black", "c5", "e6"),
            ("white", "e4", "c5"),
            ("black", "e6", "g5"),
            ("white", "c5", "e6"),
            ("black", "g5", "e4"),
            ("white", "e6", "c7"),
            ("black", "e4", "c3"),
        ]
        for color, src, dst in both:
            drawn.move(drawn.seat_for(color), src, dst)
        self.assertEqual(drawn.over["reason"], "field")
        self.assertIsNone(drawn.over["winner"])
        self.assertIsNone(drawn.board.king(chess.WHITE))
        self.assertIsNone(drawn.board.king(chess.BLACK))

    def test_shrinking_field_reaches_four_by_four_and_stops(self):
        game = self.make(
            chess.Board("8/8/2pk4/8/8/2PK4/8/8 w - - 0 1"),
            mode="shrink",
            picks=("a",),
        )
        # Kings stay inside c-f and ranks 3-6. The pawns stay, so the game
        # does not end as insufficient material while the field shrinks.
        seq = [
            "d3d4", "d6e6", "d4c5", "e6e5", "c5c4", "e5e4", "c4c5", "e4f5",
            "c5d6", "f5f4", "d6e6", "f4e4", "e6f6", "e4d3", "f6f5", "d3e3",
            "f5e5", "e3d3", "e5f4", "d3c4", "f4f5", "c4d5", "f5f6", "d5e4",
            "f6e6", "e4f3", "e6f6", "f3f4", "f6e6", "f4e4", "e6f6", "e4d3",
            "f6e5", "d3c4", "e5f6", "c4d5", "f6f5", "d5d6", "f5f4", "d6c5",
            "f4e3", "c5c4",
        ]
        expected = {
            10: ("b", "g", "1", "8", 12),
            20: ("b", "g", "2", "7", 12),
            30: ("c", "f", "2", "7", 8),
            40: ("c", "f", "3", "6", 0),
            42: ("c", "f", "3", "6", 0),
        }
        for index, uci in enumerate(seq, start=1):
            game.move(game.seat_for(game.mover_color()), uci[:2], uci[2:])
            if index in expected:
                left, right, bottom, top, drops = expected[index]
                field = game.field_state()
                self.assertIsNone(game.over)
                self.assertEqual(
                    (field["left"], field["right"], field["bottom"], field["top"]),
                    (left, right, bottom, top),
                )
                self.assertEqual(len(field["drop"]), drops)
        self.assertEqual(game.board.piece_at(chess.C3).piece_type, chess.PAWN)
        self.assertEqual(game.board.piece_at(chess.C6).piece_type, chess.PAWN)
        self.assertIsNotNone(game.board.king(chess.WHITE))
        self.assertIsNotNone(game.board.king(chess.BLACK))

    def test_sacrifice_requires_a_capture_when_one_is_legal(self):
        game = self.make(mode="sacrifice", picks=("a",))
        white = game.seat_for("white")
        black = game.seat_for("black")
        game.move(white, "e2", "e4")
        self.assertEqual(game.mover_color(), "black")
        game.move(black, "d7", "d5")
        before = game.board.fen()
        with self.assertRaisesRegex(GameError, "must capture"):
            game.move(white, "g1", "f3")
        self.assertEqual(game.board.fen(), before)
        room = Room("4242", "sacrifice")
        room.game = game
        room.seats = {"a": "white", "b": "black"}
        view = room.view("white")
        self.assertEqual(set(view["legal"]), {"e4"})
        self.assertTrue(all(item["capture"] for item in view["legal"]["e4"]))
        self.assertIn("must capture", view["status"])
        game.move(white, "e4", "d5")
        self.assertEqual(game.board.piece_at(chess.D5).color, chess.WHITE)
        self.assertEqual(game.mover_color(), "black")

        checked = self.make(
            chess.Board("7k/p7/8/8/7b/5N2/8/4K3 w - - 0 1"),
            mode="sacrifice",
            picks=("a",),
        )
        self.assertTrue(checked.board.is_check())
        with self.assertRaisesRegex(GameError, "must capture"):
            checked.move(checked.seat_for("white"), "e1", "d1")
        checked.move(checked.seat_for("white"), "f3", "h4")
        self.assertFalse(checked.board.is_check())
        self.assertIsNone(checked.over)

        quiet = self.make(
            chess.Board("4r2k/8/8/8/8/8/P7/4K3 w - - 0 1"),
            mode="sacrifice",
            picks=("a",),
        )
        self.assertTrue(quiet.board.is_check())
        quiet.move(quiet.seat_for("white"), "e1", "d1")
        self.assertEqual(quiet.board.piece_at(chess.D1).piece_type, chess.KING)

    def test_sacrifice_wins_when_only_the_king_remains(self):
        game = self.make(
            chess.Board("4k3/8/8/8/8/8/4p3/4K2N w - - 0 1"),
            mode="sacrifice",
            picks=("a",),
        )
        game.move(game.seat_for("white"), "e1", "e2")
        self.assertEqual(game.over["reason"], "sacrifice")
        self.assertEqual(game.over["winner"], "black")
        self.assertEqual(game.board.piece_at(chess.E2).piece_type, chess.KING)
        self.assertEqual(chess.popcount(game.board.occupied_co[chess.BLACK]), 1)

        mating = self.make(
            chess.Board("k1Q5/1p6/K7/8/8/8/8/8 w - - 0 1"),
            mode="sacrifice",
            picks=("a",),
        )
        mating.move(mating.seat_for("white"), "c8", "b7")
        self.assertEqual(mating.over["reason"], "sacrifice")
        self.assertEqual(mating.over["winner"], "black")
        self.assertTrue(mating.board.is_check())

    def test_capturing_the_king_does_not_end_as_stalemate(self):
        game = self.make(chess.Board("k7/8/8/8/Q7/8/8/4K3 w - - 0 1"), picks=("a",))
        self.assertIsNone(game.over)
        before = game.board.fen()
        with self.assertRaisesRegex(GameError, "king"):
            game.move(game.seat_for("white"), "a4", "a8")
        self.assertEqual(game.board.fen(), before)
        self.assertEqual(game.board.piece_at(chess.A8).piece_type, chess.KING)
        self.assertIsNone(game.over)

    def test_formations_and_chest_refuse_a_check_on_the_other_king(self):
        game = self.make(mode="formations", picks=("a",))
        white = game.seat_for("white")
        black = game.seat_for("black")
        game.move(black, "e7", "d6")
        game.move(white, "d1", "e4")
        game.mark_ready(white)
        with self.assertRaisesRegex(GameError, "other king"):
            game.mark_ready(black)
        self.assertTrue(game.in_setup())
        self.assertTrue(game.ready[white])
        self.assertFalse(game.ready[black])
        game.move(black, "e8", "d8")
        game.mark_ready(black)
        self.assertFalse(game.in_setup())
        self.assertEqual(game.turn_color(), "white")
        self.assertFalse(game.board.is_check())

        checked = self.make(mode="chest", picks=("a",))
        checked.buy(checked.seat_for("black"), "b", "a5")
        checked.mark_ready(checked.seat_for("white"))
        checked.mark_ready(checked.seat_for("black"))
        self.assertFalse(checked.in_setup())
        self.assertTrue(checked.board.is_check())

        blocked = self.make(mode="chest", picks=("a",))
        blocked.buy(blocked.seat_for("white"), "q", "e4")
        blocked.mark_ready(blocked.seat_for("black"))
        with self.assertRaisesRegex(GameError, "other king"):
            blocked.mark_ready(blocked.seat_for("white"))
        self.assertTrue(blocked.in_setup())
        self.assertFalse(blocked.ready[blocked.seat_for("white")])

    def test_puppet_second_move_cannot_check_your_own_king(self):
        game = self.make(
            chess.Board("4k3/8/8/6b1/8/8/4P3/4K3 b - - 0 1"),
            mode="puppet",
            picks=("a",),
        )
        game.pending = 1
        white = game.seat_for("white")
        with self.assertRaisesRegex(GameError, "Illegal"):
            game.move(white, "g5", "h4")
        self.assertEqual(game.board.piece_at(chess.G5).piece_type, chess.BISHOP)
        self.assertEqual(game.pending, 1)
        self.assertIsNone(game.over)
        game.move(white, "g5", "f6")
        self.assertEqual(game.mover_color(), "black")
        self.assertFalse(game.board.is_check())
        king = game.board.king(chess.WHITE)
        self.assertFalse(game.board.is_attacked_by(chess.BLACK, king))

    def test_double_trouble_clocks_count_real_moves_only(self):
        game = self.make(mode="double", picks=("a",))
        white = game.seat_for("white")
        black = game.seat_for("black")
        game.move(white, "g1", "f3")
        game.move(white, "b1", "c3")
        self.assertEqual(game.board.halfmove_clock, 2)
        self.assertEqual(game.board.fullmove_number, 1)
        self.assertEqual(game.board.piece_at(chess.F3).color, chess.WHITE)
        game.move(black, "g8", "f6")
        game.move(black, "b8", "c6")
        self.assertEqual(game.board.halfmove_clock, 4)
        self.assertEqual(game.board.fullmove_number, 3)
        self.assertEqual(game.board.piece_at(chess.F6).color, chess.BLACK)
        self.assertIsNone(game.over)

        late = chess.Board()
        late.halfmove_clock = 97
        game = self.make(late, mode="double", picks=("a",))
        white = game.seat_for("white")
        black = game.seat_for("black")
        game.move(white, "g1", "f3")
        game.move(white, "b1", "c3")
        self.assertIsNone(game.over)
        self.assertEqual(game.board.halfmove_clock, 99)
        game.move(black, "g8", "f6")
        game.move(black, "b8", "c6")
        self.assertEqual(game.over["reason"], "fifty_move")
        self.assertEqual(game.board.halfmove_clock, 101)

    def test_promotion_lists_only_pieces_that_are_legal(self):
        game = self.make(
            chess.Board("2bk3r/p1p1nP2/nr2p2p/Q5p1/R2P3P/3BP1b1/1p3P2/1NBK4 w - - 10 51"),
            mode="puppet",
            picks=("a",),
        )
        game.pending = 1
        offered = {item["to"]: item for item in game.legal_map()["f7"]}
        self.assertEqual(offered["f8"]["pieces"], ["b", "n"])
        with self.assertRaisesRegex(GameError, "Illegal"):
            game.move(game.seat_to_move(), "f7", "f8", "q")
        self.assertEqual(game.pending, 1)
        game.move(game.seat_to_move(), "f7", "f8", "n")
        self.assertEqual(game.board.piece_at(chess.F8).piece_type, chess.KNIGHT)
        self.assertEqual(game.board.piece_at(chess.F8).color, chess.WHITE)

    def test_board_colors_and_promotion_dialog_stay_put(self):
        source = (Path(__file__).resolve().parents[1] / "static" / "game.js").read_text()
        self.assertIn("const light = (file + rank) % 2 === 0;", source)
        self.assertIn("if (!kept || !kept.promotion) closePromo();", source)


if __name__ == "__main__":
    unittest.main()
