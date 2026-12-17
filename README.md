# Chess

A two-player chess game on one computer. The other player joins over the same Wi-Fi. No accounts.

The first two people in a room play, with colors chosen at random. Everyone after that spectates: they see the board and the move log. Only the two players can move, resign, offer a draw, or restart. A restart stays in the same room, clears the move log, and rolls colors again.

The server enforces standard chess (castling, en passant, promotion, check, and illegal moves) and ends the game on checkmate, stalemate, threefold repetition, the fifty-move rule, or insufficient material.

## Run

```bash
pip install -r requirements.txt
python -m chessapp
```

`python server.py` starts the same server. It listens on every network interface (`0.0.0.0`) at port 8000.

Startup prints two addresses:

```text
On this computer: http://127.0.0.1:8000/?v=0123456789ab
Same Wi-Fi: http://192.168.1.20:8000/?v=0123456789ab
```

Both links use the same version, taken from the files the server is serving. Open those printed links. A browser that saved an older copy of `http://127.0.0.1:8000` will not reuse it for the versioned link, so this computer and the Wi-Fi address show the same app.

Open the first address on this computer and create a room. The buttons above Create a room choose Standard, Double Trouble, Fog of War, War of Formations, War Chest, Puppet Master, Killstreak, Shrinking Field, or Sacrifice. Double Trouble gives each turn two moves. Fog of War hides the opponent's half, except the 3 by 3 around each of your pieces, and hides the move log. War of Formations lets each player rearrange their own pieces inside their half; the other formation stays hidden until both press Ready. Ready is refused if Black's king would already be in check. The game is then standard chess without castling. War Chest starts each side with a king and 39 points to spend in that same half (pawn 1, knight 3, bishop 3, rook 5, queen 9, at most 12 of one piece); the other army stays hidden until both press Ready. Ready is refused if Black's king would already be in check. The game is then standard chess without castling. Puppet Master gives each turn one move of your own piece, then one move of an opponent piece. That second move may leave their king in check, but not yours. Killstreak follows standard chess, and a piece that captures must immediately move once more. If that piece has no second move, the capture is rejected unless it is already checkmate or stalemate. Shrinking Field starts as standard chess. Every 10 half-moves the board drops a file pair, then a rank pair, alternating until a 4 by 4 board remains. Pieces outside the new field are removed. A king caught outside loses, and both kings outside is a draw. Squares that disappear next are marked in red. Sacrifice uses the normal board, and a capture is required whenever one is legal, including a capture that escapes check. The first player left with only a king wins, even when the opponent takes the last piece. The room keeps the mode it was created with. The room page shows a 4-digit code, from 0000 to 9999. The other player, on the same Wi-Fi, opens the second address and enters that code. Set `PORT` if 8000 is already in use.

Rooms live in the server process and reset when it stops.

## Tests

```bash
python -m unittest discover -s tests
```
