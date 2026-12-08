const code = window.location.pathname.split("/").filter(Boolean).pop() || "";
const codeEl = document.getElementById("code");
const roleEl = document.getElementById("role");
const variantEl = document.getElementById("variant");
const statusEl = document.getElementById("status");
const boardEl = document.getElementById("board");
const actionsEl = document.getElementById("actions");
const drawNoteEl = document.getElementById("draw-note");
const movesTitleEl = document.getElementById("moves-title");
const logEl = document.getElementById("log");
const capturedEl = document.getElementById("captured");
const emptyLogEl = document.getElementById("empty-log");
const promoEl = document.getElementById("promo");
const promoPiecesEl = document.getElementById("promo-pieces");
const promoCancel = document.getElementById("promo-cancel");
const toastEl = document.getElementById("toast");
const leaveEl = document.getElementById("leave");
const brandEl = document.getElementById("brand");

let state = null;
let pieces = {};
let selected = null;
let drag = null;
let socket = null;
let retryMs = 400;
let toastTimer = 0;
let resignArmed = false;
let pendingPromo = null;
let leaving = false;
let sawYourTurn = false;

codeEl.textContent = code;
document.title = `Chess · ${code}`;

statusEl.addEventListener("animationend", () => {
  statusEl.classList.remove("turn-blink");
});

leaveEl.addEventListener("click", leaveRoom);
brandEl.addEventListener("click", leaveRoom);

promoCancel.addEventListener("click", closePromo);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closePromo();
});

boardEl.addEventListener("pointerdown", onPointerDown);
boardEl.addEventListener("pointermove", onPointerMove);
boardEl.addEventListener("pointerup", onPointerUp);
boardEl.addEventListener("pointercancel", onPointerUp);
boardEl.addEventListener("contextmenu", (event) => event.preventDefault());

function piecesFromFen(fen) {
  const map = {};
  const rows = fen.split(" ")[0].split("/");
  rows.forEach((row, rankIndex) => {
    let file = 0;
    for (const ch of row) {
      if (ch >= "1" && ch <= "8") {
        file += Number(ch);
      } else {
        map["abcdefgh"[file] + (8 - rankIndex)] = ch;
        file += 1;
      }
    }
  });
  return map;
}

function squareOrder(orientation) {
  const files = orientation === "black" ? "hgfedcba" : "abcdefgh";
  const ranks = orientation === "black" ? "12345678" : "87654321";
  const squares = [];
  for (const rank of ranks) {
    for (const file of files) squares.push(file + rank);
  }
  return squares;
}

function isOwn(piece, color) {
  if (!piece || !color) return false;
  const white = piece === piece.toUpperCase();
  return color === "white" ? white : !white;
}

function makePiece(ch) {
  const el = document.createElement("span");
  el.className = `piece ${ch === ch.toUpperCase() ? "piece-w" : "piece-b"}`;
  el.textContent = GLYPH[ch] || "";
  return el;
}

function render() {
  cancelDrag();
  closePromo();
  selected = null;
  if (!state) return;
  pieces = piecesFromFen(state.fen);
  renderChrome();
  renderBoard();
  renderActions();
  renderLog();
  renderCaptured();
}

function renderChrome() {
  const watching = state.spectatorCount
    ? ` · ${state.spectatorCount} watching`
    : "";
  if (state.role === "spectator") {
    roleEl.textContent = `Spectating${watching}`;
  } else if (state.yourColor === "black") {
    roleEl.textContent = `You play black${watching}`;
  } else {
    roleEl.textContent = `You play white${watching}`;
  }
  variantEl.textContent = state.modeLabel || "";
  statusEl.textContent = state.status || "";
  statusEl.classList.toggle("fog", state.mode === "fog");
  statusEl.classList.toggle("check", Boolean(state.inCheck) && !state.over);
  statusEl.classList.toggle("over", Boolean(state.over));
  noteTurnBlink();
  boardEl.classList.toggle("live", Boolean(state.actions && state.actions.move));
  if (!state.drawOffer) {
    drawNoteEl.textContent = "";
  } else if (state.drawOffer === "you") {
    drawNoteEl.textContent = "Draw offered. A move declines it.";
  } else if (state.drawOffer === "opponent") {
    drawNoteEl.textContent = "Your opponent offers a draw.";
  } else {
    const who = state.drawOffer.charAt(0).toUpperCase() + state.drawOffer.slice(1);
    drawNoteEl.textContent = `${who} offers a draw.`;
  }
}

function noteTurnBlink() {
  const yours = state.mode === "fog" && state.role === "player" && Boolean(state.yourTurn);
  if (yours && !sawYourTurn) {
    statusEl.classList.remove("turn-blink");
    void statusEl.offsetWidth;
    statusEl.classList.add("turn-blink");
  }
  sawYourTurn = yours;
}

function renderBoard() {
  const orientation = state.orientation === "black" ? "black" : "white";
  const squares = squareOrder(orientation);
  boardEl.replaceChildren();
  squares.forEach((square) => {
    const el = document.createElement("div");
    const file = square.charCodeAt(0) - 97;
    const rank = Number(square[1]);
    const light = (file + rank) % 2 === 1;
    el.className = `sq ${light ? "light" : "dark"}`;
    el.dataset.square = square;
    const fogged = Array.isArray(state.visible) && !state.visible.includes(square);
    if (fogged) el.classList.add("fog");
    if (!fogged && state.lastMove && (state.lastMove.from === square || state.lastMove.to === square)) {
      el.classList.add("last");
    }
    if (state.checkSquare === square) el.classList.add("check");
    const piece = fogged ? null : pieces[square];
    if (piece) el.append(makePiece(piece));
    const leftFile = orientation === "black" ? "h" : "a";
    const bottomRank = orientation === "black" ? "8" : "1";
    if (square[0] === leftFile) {
      const rankLabel = document.createElement("span");
      rankLabel.className = "coord rank";
      rankLabel.textContent = square[1];
      el.append(rankLabel);
    }
    if (square[1] === bottomRank) {
      const fileLabel = document.createElement("span");
      fileLabel.className = "coord file";
      fileLabel.textContent = square[0];
      el.append(fileLabel);
    }
    el.setAttribute("aria-label", fogged ? "hidden" : squareLabel(square, piece));
    boardEl.append(el);
  });
  renderFog();
}

function renderFog() {
  if (!Array.isArray(state.visible)) return;
  document.getElementById("fog-mask-root")?.remove();
  const orientation = state.orientation === "black" ? "black" : "white";
  const files = orientation === "black" ? "hgfedcba" : "abcdefgh";
  const ranks = orientation === "black" ? "12345678" : "87654321";
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.id = "fog-mask-root";
  svg.setAttribute("width", "0");
  svg.setAttribute("height", "0");
  svg.setAttribute("aria-hidden", "true");
  const defs = document.createElementNS(ns, "defs");
  const filter = document.createElementNS(ns, "filter");
  filter.id = "fog-blur";
  filter.setAttribute("x", "-20%");
  filter.setAttribute("y", "-20%");
  filter.setAttribute("width", "140%");
  filter.setAttribute("height", "140%");
  const blur = document.createElementNS(ns, "feGaussianBlur");
  blur.setAttribute("stdDeviation", "0.042");
  filter.append(blur);
  const mask = document.createElementNS(ns, "mask");
  mask.id = "fog-mask";
  mask.setAttribute("maskUnits", "objectBoundingBox");
  mask.setAttribute("maskContentUnits", "objectBoundingBox");
  const group = document.createElementNS(ns, "g");
  group.setAttribute("filter", "url(#fog-blur)");
  for (let row = 0; row < 8; row += 1) {
    for (let col = 0; col < 8; col += 1) {
      const square = files[col] + ranks[row];
      if (state.visible.includes(square)) continue;
      const rect = document.createElementNS(ns, "rect");
      let x = col / 8;
      let y = row / 8;
      let w = 1 / 8;
      let h = 1 / 8;
      const pad = 0.1;
      if (col === 0) { x -= pad; w += pad; }
      if (col === 7) w += pad;
      if (row === 0) { y -= pad; h += pad; }
      if (row === 7) h += pad;
      rect.setAttribute("x", x);
      rect.setAttribute("y", y);
      rect.setAttribute("width", w);
      rect.setAttribute("height", h);
      rect.setAttribute("fill", "white");
      group.append(rect);
    }
  }
  mask.append(group);
  defs.append(filter);
  svg.append(defs, mask);
  document.body.append(svg);
  const sheet = document.createElement("div");
  sheet.className = "fog-sheet";
  sheet.setAttribute("aria-hidden", "true");
  sheet.style.mask = "url(#fog-mask)";
  sheet.style.webkitMask = "url(#fog-mask)";
  boardEl.append(sheet);
}

function squareLabel(square, piece) {
  if (!piece) return square;
  const names = { p: "pawn", n: "knight", b: "bishop", r: "rook", q: "queen", k: "king" };
  const color = piece === piece.toUpperCase() ? "white" : "black";
  return `${square}, ${color} ${names[piece.toLowerCase()] || "piece"}`;
}

function renderActions() {
  actionsEl.replaceChildren();
  resignArmed = false;
  const actions = state.actions || {};
  if (actions.offerDraw) addAction("Offer draw", () => send({ type: "offer_draw" }));
  if (actions.answerDraw) {
    addAction("Accept draw", () => send({ type: "accept_draw" }), "primary");
    addAction("Decline", () => send({ type: "decline_draw" }));
  }
  if (actions.resign) {
    const button = addAction("Resign", () => {
      if (!resignArmed) {
        resignArmed = true;
        button.textContent = "Confirm resign";
        window.setTimeout(() => {
          if (resignArmed && button.isConnected) {
            resignArmed = false;
            button.textContent = "Resign";
          }
        }, 3500);
        return;
      }
      send({ type: "resign" });
    }, "danger");
  }
  if (actions.restart) addAction("Restart", () => send({ type: "restart" }), "primary");
}

function addAction(label, onClick, kind) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  if (kind) button.className = kind;
  button.addEventListener("click", onClick);
  actionsEl.append(button);
  return button;
}

const PIECE_NAME = { p: "pawn", n: "knight", b: "bishop", r: "rook", q: "queen" };

function renderCaptured() {
  const captured = state.captured || { white: [], black: [] };
  capturedEl.replaceChildren();
  const summary = [];
  for (const side of ["white", "black"]) {
    const symbols = captured[side] || [];
    const row = document.createElement("div");
    row.className = "captured-row";
    const who = document.createElement("span");
    who.className = "who";
    who.textContent = side;
    row.append(who);
    if (symbols.length === 0) {
      const empty = document.createElement("span");
      empty.className = "none";
      empty.textContent = "—";
      row.append(empty);
      summary.push(`${side} has captured nothing`);
    } else {
      const names = [];
      for (const symbol of symbols) {
        const letter = side === "white" ? symbol : symbol.toUpperCase();
        const piece = document.createElement("span");
        piece.className = `cap ${letter === letter.toUpperCase() ? "piece-w" : "piece-b"}`;
        piece.textContent = GLYPH[letter] || symbol;
        piece.title = PIECE_NAME[symbol] || "piece";
        row.append(piece);
        names.push(PIECE_NAME[symbol] || "piece");
      }
      summary.push(`${side} captured ${names.join(", ")}`);
    }
    capturedEl.append(row);
  }
  capturedEl.setAttribute("aria-label", summary.join(". "));
}

function renderLog() {
  const moves = state.showMoves === false ? [] : state.moves || [];
  const show = state.showMoves !== false;
  movesTitleEl.hidden = !show;
  logEl.hidden = !show;
  emptyLogEl.hidden = !show;
  logEl.replaceChildren();
  if (!show) return;
  emptyLogEl.classList.toggle("hidden", moves.length > 0);
  for (let i = 0; i < moves.length; i += 2) {
    const item = document.createElement("li");
    const white = document.createElement("span");
    white.textContent = moves[i];
    item.append(white);
    if (moves[i + 1]) {
      const black = document.createElement("span");
      black.textContent = moves[i + 1];
      item.append(black);
    }
    logEl.append(item);
  }
}

function legalDest(from, to) {
  const options = (state && state.legal && state.legal[from]) || [];
  return options.find((item) => item.to === to) || null;
}

function paintSelection() {
  for (const sq of boardEl.querySelectorAll(".sq")) {
    const name = sq.dataset.square;
    sq.classList.toggle("selected", name === selected);
    const dest = selected ? legalDest(selected, name) : null;
    sq.classList.toggle("hint", Boolean(dest && !dest.capture));
    sq.classList.toggle("capture", Boolean(dest && dest.capture));
  }
}

function onPointerDown(event) {
  if (event.button !== undefined && event.button !== 0) return;
  if (pendingPromo) return;
  const sq = event.target.closest("[data-square]");
  if (!sq || !state) return;
  const square = sq.dataset.square;
  if (selected && legalDest(selected, square)) {
    event.preventDefault();
    commitMove(selected, square);
    return;
  }
  const piece = pieces[square];
  if (!state.actions || !state.actions.move || !isOwn(piece, state.yourColor)) {
    selected = null;
    paintSelection();
    return;
  }
  event.preventDefault();
  boardEl.setPointerCapture(event.pointerId);
  drag = {
    pointerId: event.pointerId,
    from: square,
    x: event.clientX,
    y: event.clientY,
    moved: false,
    piece,
    ghost: null,
  };
}

function onPointerMove(event) {
  if (!drag || event.pointerId !== drag.pointerId) return;
  const distance = Math.hypot(event.clientX - drag.x, event.clientY - drag.y);
  if (!drag.moved && distance > 6) {
    drag.moved = true;
    const origin = boardEl.querySelector(`[data-square="${drag.from}"]`);
    if (origin) origin.classList.add("lift");
    const ghost = document.createElement("div");
    ghost.className = "ghost";
    const size = origin ? origin.getBoundingClientRect().width : 64;
    ghost.style.width = `${size}px`;
    ghost.style.height = `${size}px`;
    const floating = makePiece(drag.piece);
    floating.style.fontSize = `${Math.round(size * 0.78)}px`;
    ghost.append(floating);
    document.body.append(ghost);
    drag.ghost = ghost;
  }
  if (drag.ghost) {
    drag.ghost.style.left = `${event.clientX}px`;
    drag.ghost.style.top = `${event.clientY}px`;
  }
}

function onPointerUp(event) {
  if (!drag || event.pointerId !== drag.pointerId) return;
  const from = drag.from;
  const moved = drag.moved;
  const x = event.clientX;
  const y = event.clientY;
  cancelDrag();
  if (!moved) {
    selected = selected === from ? null : from;
    paintSelection();
    return;
  }
  const under = document.elementFromPoint(x, y);
  const sq = under && under.closest ? under.closest("[data-square]") : null;
  if (sq && legalDest(from, sq.dataset.square)) commitMove(from, sq.dataset.square);
  else {
    selected = from;
    paintSelection();
  }
}

function cancelDrag() {
  if (!drag) return;
  if (drag.ghost) drag.ghost.remove();
  for (const sq of boardEl.querySelectorAll(".lift")) sq.classList.remove("lift");
  drag = null;
}

function commitMove(from, to) {
  const dest = legalDest(from, to);
  selected = null;
  paintSelection();
  if (!dest) return;
  if (dest.promotion) openPromo(from, to);
  else send({ type: "move", from, to });
}

function openPromo(from, to) {
  pendingPromo = { from, to };
  promoPiecesEl.replaceChildren();
  const color = state.yourColor === "black" ? "b" : "w";
  for (const [piece, label] of [["q", "Queen"], ["r", "Rook"], ["b", "Bishop"], ["n", "Knight"]]) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = color === "w" ? "piece-w" : "piece-b";
    button.setAttribute("aria-label", label);
    button.textContent = GLYPH[color === "w" ? piece.toUpperCase() : piece];
    button.addEventListener("click", () => {
      const choice = pendingPromo;
      closePromo();
      if (choice) send({ type: "move", from: choice.from, to: choice.to, promotion: piece });
    });
    promoPiecesEl.append(button);
  }
  promoEl.hidden = false;
}

function closePromo() {
  pendingPromo = null;
  promoEl.hidden = true;
  promoPiecesEl.replaceChildren();
}

function toast(message) {
  toastEl.hidden = false;
  toastEl.textContent = message;
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    toastEl.hidden = true;
  }, 2400);
}

function send(payload) {
  if (socket && socket.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify(payload));
  }
}

function leaveRoom(event) {
  if (event) event.preventDefault();
  if (leaving) return;
  leaving = true;
  if (!socket || socket.readyState !== WebSocket.OPEN) {
    window.location.assign("/");
    return;
  }
  send({ type: "leave" });
  window.setTimeout(() => {
    if (window.location.pathname !== "/") window.location.assign("/");
  }, 400);
}

function connect() {
  if (!/^\d{4}$/.test(code)) {
    statusEl.textContent = "This page needs a 4-digit room code.";
    return;
  }
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  socket = new WebSocket(`${proto}//${window.location.host}/ws/${code}`);
  socket.addEventListener("open", () => {
    retryMs = 400;
  });
  socket.addEventListener("message", (event) => {
    let message;
    try {
      message = JSON.parse(event.data);
    } catch (_err) {
      return;
    }
    if (leaving) {
      window.location.assign("/");
      return;
    }
    if (message.type === "state") {
      state = message;
      render();
    } else if (message.type === "error" && message.message) {
      toast(message.message);
    }
  });
  socket.addEventListener("close", () => {
    if (leaving) return;
    if (!state) statusEl.textContent = "Reconnecting…";
    window.setTimeout(connect, retryMs);
    retryMs = Math.min(retryMs * 2, 4000);
  });
}

connect();
