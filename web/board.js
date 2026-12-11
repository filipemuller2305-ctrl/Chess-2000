"use strict";

/**
 * Tabuleiro reutilizável: desenha um FEN e, quando interativo, permite mover
 * clicando (ou arrastando) a peça e depois a casa de destino. Os lances legais
 * vêm do servidor (lista UCI), então o tabuleiro não precisa conhecer as regras.
 * `applyMoveVisual` só redesenha o lance localmente (resposta imediata), antes
 * de o servidor confirmar.
 */
const VS15 = "︎"; // força a versão "texto" dos símbolos (evita emoji no Windows/celular)

class ChessBoard {
  static PIECES = { k: "♚", q: "♛", r: "♜", b: "♝", n: "♞", p: "♟" };
  static glyph(p) { return ChessBoard.PIECES[p.toLowerCase()] + VS15; }

  constructor(container, { onMove } = {}) {
    this.el = container;
    this.onMove = onMove || (() => {});
    this.fen = "8/8/8/8/8/8/8/8 w - - 0 1";
    this.legal = [];
    this.flipped = false;
    this.interactive = false;
    this.selected = null;
    this.lastMove = null;
    this.check = false;
    this.marks = {};
    this.arrows = [];      // ["e2e4", ...] desenhadas com o botão direito
    this.circles = new Set();
    this.el.addEventListener("pointerdown", (e) => this._down(e));
    this.el.addEventListener("pointermove", (e) => this._move(e));
    this.el.addEventListener("pointerup", (e) => this._up(e));
    this.el.addEventListener("pointercancel", () => this._endDrag());
    this.el.addEventListener("contextmenu", (e) => e.preventDefault());
    // Impede o "arrastar" nativo do navegador (texto/imagem fantasma do tabuleiro).
    this.el.addEventListener("dragstart", (e) => e.preventDefault());
    this.el.addEventListener("selectstart", (e) => e.preventDefault());
  }

  set({ fen, legal, lastMove, interactive, flipped, marks, check } = {}) {
    if (fen !== undefined) this.fen = fen;
    if (legal !== undefined) this.legal = legal;
    if (lastMove !== undefined) this.lastMove = lastMove;
    if (interactive !== undefined) this.interactive = interactive;
    if (flipped !== undefined) this.flipped = flipped;
    if (check !== undefined) this.check = check;
    this.marks = marks || {};
    this.selected = null;
    this.render();
  }

  grid() {
    return this.fen.split(" ")[0].split("/").map((row) => {
      const out = [];
      for (const ch of row) if (/\d/.test(ch)) out.push(...Array(+ch).fill(null)); else out.push(ch);
      return out;
    });
  }

  pieceAt(square) {
    return this.grid()[8 - +square[1]][square.charCodeAt(0) - 97];
  }

  turn() { return this.fen.split(" ")[1]; }

  /** Aplica o lance só visualmente (roque, en passant e promoção incluídos). */
  applyMoveVisual(uci) {
    const g = this.grid();
    const at = (s) => [8 - +s[1], s.charCodeAt(0) - 97];
    const [fr, fc] = at(uci.slice(0, 2));
    const [tr, tc] = at(uci.slice(2, 4));
    const piece = g[fr][fc];
    if (!piece) return { capture: false };
    let capture = g[tr][tc] !== null;
    if (piece.toLowerCase() === "p" && fc !== tc && !g[tr][tc]) { g[fr][tc] = null; capture = true; }
    if (piece.toLowerCase() === "k" && Math.abs(tc - fc) === 2) {
      const [rf, rt] = tc > fc ? [7, 5] : [0, 3];
      g[fr][rt] = g[fr][rf]; g[fr][rf] = null;
    }
    g[tr][tc] = uci[4] ? (piece === piece.toUpperCase() ? uci[4].toUpperCase() : uci[4]) : piece;
    g[fr][fc] = null;
    const placement = g.map((row) => {
      let s = "", n = 0;
      for (const p of row) { if (p) { s += (n || "") + p; n = 0; } else n++; }
      return s + (n || "");
    }).join("/");
    const parts = this.fen.split(" ");
    parts[0] = placement;
    parts[1] = parts[1] === "w" ? "b" : "w";
    this.set({ fen: parts.join(" "), lastMove: uci, interactive: false, check: false, legal: [], flipped: this.flipped });
    return { capture };
  }

  _kingSquare(color) {
    const k = color === "w" ? "K" : "k";
    const g = this.grid();
    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) if (g[r][c] === k) return "abcdefgh"[c] + (8 - r);
    return null;
  }

  render() {
    this.el.replaceChildren();
    this.el.classList.toggle("interactive", this.interactive);
    const g = this.grid();
    const targets = this.selected
      ? new Set(this.legal.filter((m) => m.startsWith(this.selected)).map((m) => m.slice(2, 4)))
      : new Set();
    const checkSq = this.check ? this._kingSquare(this.turn()) : null;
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
        if (checkSq === name) sq.classList.add("check");
        if (this.marks[name]) sq.classList.add(this.marks[name]);
        const p = g[7 - rank][file];
        if (p) {
          const span = document.createElement("span");
          span.className = "pc " + (p === p.toUpperCase() ? "w" : "b");
          span.textContent = ChessBoard.glyph(p);
          sq.append(span);
        }
        if (targets.has(name)) sq.classList.add(p ? "cap" : "dot");
        if (c === 0) sq.append(Object.assign(document.createElement("span"), { className: "coord r", textContent: rank + 1 }));
        if (r === 7) sq.append(Object.assign(document.createElement("span"), { className: "coord f", textContent: "abcdefgh"[file] }));
        this.el.append(sq);
      }
    }
    this._drawArrows();
  }

  /* ------------------------------------------------ setas (botão direito) */
  _center(sq) {
    const f = sq.charCodeAt(0) - 97, r = +sq[1];
    return this.flipped ? [7 - f + 0.5, r - 0.5] : [f + 0.5, 8 - r + 0.5];
  }

  _drawArrows(preview = null) {
    const NS = "http://www.w3.org/2000/svg";
    const mk = (tag, attrs) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };
    let svg = this.el.querySelector("svg.arrows");
    if (!svg) { svg = mk("svg", { class: "arrows", viewBox: "0 0 8 8" }); this.el.append(svg); }
    const g = mk("g", { opacity: "0.8" });
    const color = "#15781b";
    for (const c of this.circles) {
      const [x, y] = this._center(c);
      g.append(mk("circle", { cx: x, cy: y, r: 0.44, fill: "none", stroke: color, "stroke-width": 0.07 }));
    }
    const list = preview ? [...this.arrows, preview] : this.arrows;
    for (const a of list) {
      const p1 = this._center(a.slice(0, 2)), p2 = this._center(a.slice(2, 4));
      const dx = p2[0] - p1[0], dy = p2[1] - p1[1];
      const pts = [p1];
      if ((Math.abs(dx) === 1 && Math.abs(dy) === 2) || (Math.abs(dx) === 2 && Math.abs(dy) === 1)) {
        pts.push(Math.abs(dx) > Math.abs(dy) ? [p1[0] + dx, p1[1]] : [p1[0], p1[1] + dy]); // seta em L do cavalo
      }
      const prev = pts[pts.length - 1];
      const len = Math.hypot(p2[0] - prev[0], p2[1] - prev[1]);
      const u = [(p2[0] - prev[0]) / len, (p2[1] - prev[1]) / len];
      const tip = [p2[0] - u[0] * 0.1, p2[1] - u[1] * 0.1];
      const base = [tip[0] - u[0] * 0.42, tip[1] - u[1] * 0.42];
      pts.push(base);
      g.append(mk("polyline", { points: pts.map((p) => p.join(",")).join(" "), fill: "none", stroke: color,
        "stroke-width": 0.17, "stroke-linejoin": "round" }));
      const n = [-u[1] * 0.24, u[0] * 0.24];
      g.append(mk("polygon", { fill: color,
        points: [tip, [base[0] + n[0], base[1] + n[1]], [base[0] - n[0], base[1] - n[1]]].map((p) => p.join(",")).join(" ") }));
    }
    svg.replaceChildren(g);
  }

  /** Desenha setas fixas (ex.: o lance candidato), como as do botão direito. */
  setArrows(list) {
    this.arrows = [...list];
    this._drawArrows();
  }

  clearArrows() {
    if (!this.arrows.length && !this.circles.size) return;
    this.arrows = []; this.circles.clear();
    this._drawArrows();
  }

  _square(e) {
    const t = document.elementFromPoint(e.clientX, e.clientY);
    const sq = t && t.closest(".sq");
    return sq && this.el.contains(sq) ? sq.dataset.sq : null;
  }

  _down(e) {
    if (e.pointerType === "mouse") e.preventDefault(); // sem seleção de texto nem drag nativo
    if (window.getSelection) window.getSelection().removeAllRanges();
    const name = this._square(e);
    if (e.button === 2) {
      if (!name) return;
      this.arrowFrom = name;
      try { this.el.setPointerCapture(e.pointerId); } catch { /* ok */ }
      return;
    }
    if (e.button === 0) this.clearArrows();
    if (!this.interactive) {
      // Fora do modo de lance, o clique numa casa pode marcar a casa (treino CCAT).
      if (e.button === 0 && name && this.onSquareClick) this.onSquareClick(name);
      return;
    }
    if (!name) return;
    if (this.selected && this.selected !== name && this._tryMove(this.selected, name)) return;
    const hasMoves = this.legal.some((m) => m.startsWith(name));
    this.selected = hasMoves ? name : null;
    this.render();
    if (this.selected) {
      this.dragFrom = name;
      this.dragStart = [e.clientX, e.clientY];
      try { this.el.setPointerCapture(e.pointerId); } catch { /* ok */ }
    }
  }

  _move(e) {
    if (this.arrowFrom) {
      const to = this._square(e);
      this._drawArrows(to && to !== this.arrowFrom ? this.arrowFrom + to : null);
      return;
    }
    if (!this.dragFrom) return;
    if (!this.ghost) {
      if (Math.hypot(e.clientX - this.dragStart[0], e.clientY - this.dragStart[1]) < 6) return;
      const sqEl = this.el.querySelector(`[data-sq="${this.dragFrom}"]`);
      const pc = sqEl && sqEl.querySelector(".pc");
      if (!pc) return;
      this.ghost = pc.cloneNode(true);
      this.ghost.classList.add("ghost");
      this.ghost.style.fontSize = (this.el.clientWidth * 0.125) + "px";
      document.body.append(this.ghost);
      sqEl.classList.add("dragging");
    }
    this.ghost.style.left = e.clientX + "px";
    this.ghost.style.top = e.clientY + "px";
  }

  _endDrag() {
    if (this.ghost) { this.ghost.remove(); this.ghost = null; }
    this.el.querySelectorAll(".dragging").forEach((n) => n.classList.remove("dragging"));
    this.dragFrom = null;
  }

  _up(e) {
    if (this.arrowFrom) {
      const from = this.arrowFrom, to = this._square(e);
      this.arrowFrom = null;
      if (to === from) this.circles.has(to) ? this.circles.delete(to) : this.circles.add(to);
      else if (to) {
        const i = this.arrows.indexOf(from + to);
        i >= 0 ? this.arrows.splice(i, 1) : this.arrows.push(from + to);
      }
      this._drawArrows();
      return;
    }
    if (!this.interactive || !this.dragFrom) { this._endDrag(); return; }
    const name = this._square(e);
    const from = this.dragFrom;
    this._endDrag();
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
      b.textContent = ChessBoard.glyph(p);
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

/** Sons curtos gerados com WebAudio (sem arquivos de áudio). */
const Sound = {
  ctx: null,
  enabled: localStorage.getItem("cc2000.sound") !== "false",
  _tone(freq, dur, type = "sine", gain = 0.18, delay = 0) {
    if (!this.enabled) return;
    try {
      this.ctx = this.ctx || new (window.AudioContext || window.webkitAudioContext)();
      const t = this.ctx.currentTime + delay;
      const o = this.ctx.createOscillator();
      const g = this.ctx.createGain();
      o.type = type; o.frequency.setValueAtTime(freq, t);
      g.gain.setValueAtTime(gain, t);
      g.gain.exponentialRampToValueAtTime(0.001, t + dur);
      o.connect(g).connect(this.ctx.destination);
      o.start(t); o.stop(t + dur);
    } catch { /* sem áudio disponível */ }
  },
  move() { this._tone(520, 0.07, "triangle", 0.22); },
  capture() { this._tone(300, 0.09, "square", 0.12); this._tone(180, 0.1, "triangle", 0.18, 0.03); },
  check() { this._tone(880, 0.12, "sawtooth", 0.08); },
  good() { this._tone(660, 0.1); this._tone(990, 0.16, "sine", 0.18, 0.09); },
  bad() { this._tone(220, 0.2, "sawtooth", 0.08); },
  end() { [523, 659, 784].forEach((f, i) => this._tone(f, 0.25, "sine", 0.15, i * 0.12)); },
};
