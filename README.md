# Chess

A two-player chess game meant to be published as a public web app. Anyone with a room link can join from any network. No accounts.

The first two people in a room play, with colors chosen at random. Everyone after that spectates: they see the board and the move log. Only the two players can move, resign, offer a draw, or restart. A restart stays in the same room, clears the move log, and rolls colors again.

The server enforces standard chess (castling, en passant, promotion, check, and illegal moves) and ends the game on checkmate, stalemate, threefold repetition, the fifty-move rule, or insufficient material.

## Run locally

```bash
pip install -r requirements.txt
python -m chessapp
```

`python server.py` starts the same server. Hosts that look for a Python entrypoint load `server.py`.

Open http://127.0.0.1:8000 and create a room. The room page shows a link such as `http://127.0.0.1:8000/room/k7nq2p` and the short room code. Share that link with the other player.

## Publish

Run the same server on a public host. Set `HOST` and `PORT` when the host assigns them (`HOST=0.0.0.0` listens for connections beyond this machine). Room links use the public address of that host, for example `https://<your host>/room/k7nq2p`.

Rooms live in the server process and reset when it stops.

## Tests

```bash
python -m unittest discover -s tests
```
