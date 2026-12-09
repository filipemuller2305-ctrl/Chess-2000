"use strict";

/**
 * Tabuleiro reutilizável: desenha um FEN e, quando interativo, permite mover
 * clicando (ou arrastando) a peça e depois a casa de destino. Os lances legais
 * vêm do servidor (lista UCI), então o tabuleiro não precisa conhecer as regras.
 */
class ChessBoard {
  static PIECES = { k: "♚", q: "♛", r: "♜", b: "♝", n: "♞", p: "♟" };

  constructor(container, { onMove } = {}) {
    this.el = container;
    this.onMove = onMove || (() => {});
    this.fen = "8/8/8/8/8/8/8/8 w - - 0 1";
    this.legal = [];
    this.flipped = false;
    this.interactive = false;
    this.selected = null;
    this.lastMove = null;
    this.marks = {};
    this.el.addEventListener("pointerdown", (e) => this._down(e));
    this.el.addEventListener("pointerup", (e) => this._up(e));
  }

  set({ fen, legal, lastMove, interactive, flipped, marks } = {}) {
    if (fen !== undefined) this.fen = fen;
    if (legal !== undefined) this.legal = legal;
    if (lastMove !== undefined) this.lastMove = lastMove;
    if (interactive !== undefined) this.interactive = interactive;
    if (flipped !== undefined) this.flipped = flipped;
    this.marks = marks || {};
    this.selected = null;
    this.render();
  }

  pieceAt(square) {
    const rows = this.fen.split(" ")[0].split("/");
    const file = square.charCodeAt(0) - 97;
    const rank = +square[1];
    let f = 0;
    for (const ch of rows[8 - rank]) {
      if (/\d/.test(ch)) f += +ch;
      else { if (f === file) return ch; f++; }
    }
    return null;
  }

  turn() { return this.fen.split(" ")[1]; }

  render() {
    this.el.replaceChildren();
    const targets = this.selected
      ? new Set(this.legal.filter((m) => m.startsWith(this.selected)).map((m) => m.slice(2, 4)))
      : new Set();
    for (let r = 0; r < 8; r++) {
      for (let c = 0; c < 8; c++) {
        const file = this.flipped ? 7 - c : c;
        const rank = this.flipped ? r : 7 - r;
        const name = "abcdefgh"[file] + (rank + 1);
        const sq = document.createElement("div");
        sq.className = "sq " + ((file + rank) % 2 ? "l" : "d");
        sq.dataset.sq = name;
        if (this.lastMove && (this.lastMove.slice(0, 2) === name || this.lastMove.slice(2, 4) === name)) sq.classList.add("hl");
        if (this.selected === name) sq.classList.add("sel");
        if (this.marks[name]) sq.classList.add(this.marks[name]);
        const p = this.pieceAt(name);
        if (p) {
          const span = document.createElement("span");
          span.className = "pc " + (p === p.toUpperCase() ? "w" : "b");
          span.textContent = ChessBoard.PIECES[p.toLowerCase()];
          sq.append(span);
        }
        if (targets.has(name)) sq.classList.add(p ? "cap" : "dot");
        if (c === 0) sq.append(Object.assign(document.createElement("span"), { className: "coord r", textContent: rank + 1 }));
        if (r === 7) sq.append(Object.assign(document.createElement("span"), { className: "coord f", textContent: "abcdefgh"[file] }));
        this.el.append(sq);
      }
    }
  }

  _square(e) {
    const t = document.elementFromPoint(e.clientX, e.clientY);
    const sq = t && t.closest(".sq");
    return sq && this.el.contains(sq) ? sq.dataset.sq : null;
  }

  _down(e) {
    if (!this.interactive) return;
    const name = this._square(e);
    if (!name) return;
    if (this.selected && this._tryMove(this.selected, name)) return;
    const hasMoves = this.legal.some((m) => m.startsWith(name));
    this.selected = hasMoves ? name : null;
    this.dragFrom = this.selected;
    this.render();
  }

  _up(e) {
    if (!this.interactive || !this.dragFrom) return;
    const name = this._square(e);
    const from = this.dragFrom;
    this.dragFrom = null;
    if (name && name !== from) this._tryMove(from, name);
  }

  _tryMove(from, to) {
    const options = this.legal.filter((m) => m.slice(0, 4) === from + to);
    if (!options.length) return false;
    this.selected = null;
    if (options.length === 1) { this.onMove(options[0]); return true; }
    choosePromotion(this.turn() === "w").then((piece) => {
      if (piece) this.onMove(from + to + piece);
      else this.render();
    });
    return true;
  }
}

/** Escolha da peça de promoção (dama, torre, bispo ou cavalo). */
function choosePromotion(white) {
  const box = document.getElementById("promo");
  return new Promise((resolve) => {
    box.replaceChildren();
    for (const p of ["q", "r", "b", "n"]) {
      const b = document.createElement("button");
      b.className = "pc " + (white ? "w" : "b");
      b.textContent = ChessBoard.PIECES[p];
      b.onclick = () => { box.hidden = true; resolve(p); };
      box.append(b);
    }
    const cancel = document.createElement("button");
    cancel.textContent = "✕";
    cancel.onclick = () => { box.hidden = true; resolve(null); };
    box.append(cancel);
    box.hidden = false;
  });
}
