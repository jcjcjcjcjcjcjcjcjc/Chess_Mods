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
const shopEl = document.getElementById("shop");
const shopPointsEl = document.getElementById("shop-points");
const shopPiecesEl = document.getElementById("shop-pieces");
const shopSellEl = document.getElementById("shop-sell");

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
let shopPick = null;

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
shopPiecesEl.addEventListener("pointerdown", onShopPointerDown);
shopPiecesEl.addEventListener("pointermove", onPointerMove);
shopPiecesEl.addEventListener("pointerup", onPointerUp);
shopPiecesEl.addEventListener("pointercancel", onPointerUp);
shopSellEl.addEventListener("click", sellSelected);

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
  selected = null;
  shopPick = null;
  if (!state) {
    closePromo();
    return;
  }
  const kept = pendingPromo && legalDest(pendingPromo.from, pendingPromo.to);
  if (!kept || !kept.promotion) closePromo();
  else {
    const offered = Array.isArray(kept.pieces) && kept.pieces.length
      ? kept.pieces.join("")
      : "qrbn";
    if (pendingPromo.offered !== offered) openPromo(pendingPromo.from, pendingPromo.to, kept.pieces);
  }
  pieces = piecesFromFen(state.fen);
  renderChrome();
  renderShop();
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
  const field = state.field || null;
  const drop = new Set(field && Array.isArray(field.drop) ? field.drop : []);
  boardEl.replaceChildren();
  squares.forEach((square) => {
    const el = document.createElement("div");
    const file = square.charCodeAt(0) - 97;
    const rank = Number(square[1]);
    const light = (file + rank) % 2 === 0;
    el.className = `sq ${light ? "light" : "dark"}`;
    el.dataset.square = square;
    const fogged = Array.isArray(state.visible) && !state.visible.includes(square);
    const gone = field ? !squareInField(square, field) : false;
    if (fogged) el.classList.add("fog");
    if (gone) el.classList.add("gone");
    if (drop.has(square)) el.classList.add("doom");
    if (!fogged && !gone && state.lastMove && (state.lastMove.from === square || state.lastMove.to === square)) {
      el.classList.add("last");
    }
    if (state.checkSquare === square) el.classList.add("check");
    const piece = fogged || gone ? null : pieces[square];
    if (piece) el.append(makePiece(piece));
    if (drop.has(square)) {
      const mark = document.createElement("span");
      mark.className = "drop-mark";
      mark.setAttribute("aria-hidden", "true");
      el.append(mark);
    }
    const leftFile = field
      ? (orientation === "black" ? field.right : field.left)
      : (orientation === "black" ? "h" : "a");
    const bottomRank = field
      ? (orientation === "black" ? field.top : field.bottom)
      : (orientation === "black" ? "8" : "1");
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
    if (fogged) {
      const cover = document.createElement("span");
      cover.className = "fog-cover";
      cover.setAttribute("aria-hidden", "true");
      el.append(cover);
    }
    const label = fogged ? "hidden" : gone ? "off the board" : squareLabel(square, piece);
    el.setAttribute("aria-label", drop.has(square) ? `${label}, drops next` : label);
    boardEl.append(el);
  });
}

function squareInField(square, field) {
  const file = square.charCodeAt(0);
  const rank = Number(square[1]);
  return file >= field.left.charCodeAt(0)
    && file <= field.right.charCodeAt(0)
    && rank >= Number(field.bottom)
    && rank <= Number(field.top);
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
  if (actions.ready || actions.showReady) {
    const ready = addAction("Ready", () => {
      if (ready.disabled) return;
      send({ type: "ready" });
    }, "primary");
    ready.disabled = !actions.ready;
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

function shopItem(id) {
  const stock = (state && state.chest && state.chest.stock) || [];
  return stock.find((item) => item.id === id) || null;
}

function shopSquares(id) {
  const item = shopItem(id);
  return item && item.squares ? item.squares : [];
}

function canSell(square) {
  return Boolean(state && state.chest && state.chest.sell && state.chest.sell.includes(square));
}

function renderShop() {
  const chest = state.chest;
  shopEl.hidden = !chest;
  shopSellEl.disabled = true;
  if (!chest) {
    shopPointsEl.textContent = "";
    shopPiecesEl.replaceChildren();
    return;
  }
  shopPointsEl.textContent = `${chest.points} points left`;
  shopPiecesEl.replaceChildren();
  const names = { p: "Pawn", n: "Knight", b: "Bishop", r: "Rook", q: "Queen" };
  for (const item of chest.stock || []) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "shop-piece";
    button.dataset.shop = item.id;
    button.dataset.count = String(item.count);
    button.disabled = !item.squares || !item.squares.length;
    button.setAttribute(
      "aria-label",
      `${names[item.id] || "Piece"}, ${item.cost} points, ${item.count} placed`,
    );
    const glyph = document.createElement("span");
    glyph.className = "shop-glyph";
    const letter = state.yourColor === "black" ? item.id : item.id.toUpperCase();
    glyph.textContent = GLYPH[letter] || letter;
    const meta = document.createElement("span");
    meta.className = "shop-meta";
    meta.textContent = item.count ? `${item.cost} · ${item.count}` : String(item.cost);
    button.append(glyph, meta);
    shopPiecesEl.append(button);
  }
}

function paintSelection() {
  const targets = shopPick ? shopSquares(shopPick) : null;
  for (const sq of boardEl.querySelectorAll(".sq")) {
    const name = sq.dataset.square;
    sq.classList.toggle("selected", name === selected);
    const dest = !shopPick && selected ? legalDest(selected, name) : null;
    const buy = targets ? targets.includes(name) : false;
    sq.classList.toggle("hint", buy || Boolean(dest && !dest.capture));
    sq.classList.toggle("capture", Boolean(dest && dest.capture));
  }
  for (const button of shopPiecesEl.querySelectorAll("[data-shop]")) {
    button.classList.toggle("selected", button.dataset.shop === shopPick);
  }
  shopSellEl.disabled = !canSell(selected);
}

function sellSelected() {
  if (!canSell(selected)) return;
  const from = selected;
  selected = null;
  shopPick = null;
  paintSelection();
  send({ type: "sell", from });
}

function onPointerDown(event) {
  if (event.button !== undefined && event.button !== 0) return;
  if (pendingPromo) return;
  const sq = event.target.closest("[data-square]");
  if (!sq || !state) return;
  const square = sq.dataset.square;
  if (shopPick && shopSquares(shopPick).includes(square)) {
    event.preventDefault();
    const piece = shopPick;
    shopPick = null;
    selected = null;
    paintSelection();
    send({ type: "buy", piece, to: square });
    return;
  }
  if (selected && legalDest(selected, square)) {
    event.preventDefault();
    commitMove(selected, square);
    return;
  }
  shopPick = null;
  const piece = pieces[square];
  const onlyListed = state.mode === "puppet"
    || state.mode === "sacrifice"
    || (state.mode === "killstreak" && state.streak);
  const allowed = onlyListed
    ? Boolean(state.legal && state.legal[square] && state.legal[square].length)
    : isOwn(piece, state.yourColor);
  if (!state.actions || !state.actions.move || !allowed) {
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

function onShopPointerDown(event) {
  if (event.button !== undefined && event.button !== 0) return;
  const button = event.target.closest("[data-shop]");
  if (!button || button.disabled || !state || !state.chest) return;
  event.preventDefault();
  shopPiecesEl.setPointerCapture(event.pointerId);
  const letter = state.yourColor === "black" ? button.dataset.shop : button.dataset.shop.toUpperCase();
  drag = {
    pointerId: event.pointerId,
    from: null,
    shop: button.dataset.shop,
    x: event.clientX,
    y: event.clientY,
    moved: false,
    piece: letter,
    ghost: null,
  };
}

function onPointerMove(event) {
  if (!drag || event.pointerId !== drag.pointerId) return;
  const distance = Math.hypot(event.clientX - drag.x, event.clientY - drag.y);
  if (!drag.moved && distance > 6) {
    drag.moved = true;
    const origin = drag.from ? boardEl.querySelector(`[data-square="${drag.from}"]`) : null;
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
  const shop = drag.shop;
  const moved = drag.moved;
  const x = event.clientX;
  const y = event.clientY;
  cancelDrag();
  if (shop) {
    const under = document.elementFromPoint(x, y);
    const sq = under && under.closest ? under.closest("[data-square]") : null;
    if (moved && sq && shopSquares(shop).includes(sq.dataset.square)) {
      shopPick = null;
      selected = null;
      paintSelection();
      send({ type: "buy", piece: shop, to: sq.dataset.square });
      return;
    }
    shopPick = shopPick === shop && !moved ? null : shop;
    selected = null;
    paintSelection();
    return;
  }
  if (!moved) {
    selected = selected === from ? null : from;
    paintSelection();
    return;
  }
  const under = document.elementFromPoint(x, y);
  const sq = under && under.closest ? under.closest("[data-square]") : null;
  const ontoShop = under && shopEl.contains(under);
  if (ontoShop && canSell(from)) {
    selected = null;
    shopPick = null;
    paintSelection();
    send({ type: "sell", from });
    return;
  }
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
  if (dest.promotion) openPromo(from, to, dest.pieces);
  else send({ type: "move", from, to });
}

function openPromo(from, to, pieceList) {
  const allowed = Array.isArray(pieceList) && pieceList.length
    ? pieceList
    : ["q", "r", "b", "n"];
  pendingPromo = { from, to, offered: allowed.join("") };
  promoPiecesEl.replaceChildren();
  const moving = pieces[from] || "";
  const color = moving && moving === moving.toUpperCase() ? "w" : "b";
  for (const [piece, label] of [["q", "Queen"], ["r", "Rook"], ["b", "Bishop"], ["n", "Knight"]]) {
    if (!allowed.includes(piece)) continue;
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

function homePath() {
  const version = document.documentElement.dataset.assetVersion;
  return version ? `/?v=${encodeURIComponent(version)}` : "/";
}

function leaveRoom(event) {
  if (event) event.preventDefault();
  if (leaving) return;
  leaving = true;
  if (!socket || socket.readyState !== WebSocket.OPEN) {
    window.location.assign(homePath());
    return;
  }
  send({ type: "leave" });
  window.setTimeout(() => {
    if (window.location.pathname !== "/") window.location.assign(homePath());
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
      window.location.assign(homePath());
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
