"use strict";

const PIECES = { k: "♚", q: "♛", r: "♜", b: "♝", n: "♞", p: "♟" };
const COLORS = {
  Brilliant: "var(--brilliant)", Great: "var(--great)", Best: "var(--best)",
  Excellent: "var(--excellent)", Good: "var(--good)", Book: "var(--book)",
  Inaccuracy: "var(--inaccuracy)", Mistake: "var(--mistake)", Miss: "var(--miss)",
  Blunder: "var(--blunder)",
};
const LABELS_PT = {
  Brilliant: "Brilhante", Great: "Ótimo lance", Best: "Melhor", Excellent: "Excelente",
  Good: "Bom", Book: "Teoria", Inaccuracy: "Imprecisão", Mistake: "Erro",
  Miss: "Oportunidade perdida", Blunder: "Capivarada",
};
const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

const $ = (id) => document.getElementById(id);
const el = (tag, attrs = {}, ...children) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k === "style") node.style.cssText = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) if (c != null) node.append(c);
  return node;
};

const state = { game: null, ply: 0, curriculum: null };
const rating = () => parseInt($("rating").value, 10) || 1200;

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail ? JSON.stringify(data.detail).replace(/^"|"$/g, "") : res.statusText);
  return data;
}

// ------------------------------------------------------------- tabuleiro ---

function squareName(file, rank) { return "abcdefgh"[file] + (rank + 1); }

function renderBoard(fen, highlight = []) {
  const board = $("board");
  board.replaceChildren();
  const rows = fen.split(" ")[0].split("/");
  const flip = $("side").value === "black";
  const grid = [];
  rows.forEach((row, r) => {
    let f = 0;
    for (const ch of row) {
      if (/\d/.test(ch)) { for (let i = 0; i < +ch; i++) grid.push({ rank: 7 - r, file: f++ }); }
      else grid.push({ rank: 7 - r, file: f++, piece: ch });
    }
  });
  if (flip) grid.reverse();
  grid.forEach((s, i) => {
    const name = squareName(s.file, s.rank);
    const cls = ["sq", (s.file + s.rank) % 2 ? "l" : "d"];
    if (highlight.includes(name)) cls.push("hl");
    const sq = el("div", { class: cls.join(" ") });
    if (s.piece) {
      const white = s.piece === s.piece.toUpperCase();
      sq.append(el("span", { class: "pc " + (white ? "w" : "b") }, PIECES[s.piece.toLowerCase()]));
    }
    if (i % 8 === 0) sq.append(el("span", { class: "coord" }, String(s.rank + 1)));
    board.append(sq);
  });
}

function renderEval(cpWhite) {
  const win = 1 / (1 + Math.pow(10, -cpWhite / 400));
  const flip = $("side").value === "black";
  $("evalfill").style.height = ((flip ? 1 - win : win) * 100) + "%";
  $("evalfill").style.top = flip ? "0" : "";
  $("evalfill").style.bottom = flip ? "" : "0";
  const abs = Math.abs(cpWhite);
  $("evaltext").textContent = abs >= 9000 ? "M" + (10000 - abs) : (cpWhite / 100).toFixed(1);
}

// ---------------------------------------------------------------- análise --

function badge(label) {
  return el("span", { class: "badge", style: `background:${COLORS[label]}` }, LABELS_PT[label] || label);
}

function showPly(ply) {
  const moves = state.game.moves;
  state.ply = Math.max(0, Math.min(ply, moves.length));
  document.querySelectorAll(".mv").forEach((n) => n.classList.toggle("cur", +n.dataset.ply === state.ply));
  $("coachbox").hidden = true;

  if (state.ply === 0) {
    renderBoard(moves.length ? moves[0].fen_before : START_FEN);
    renderEval(0);
    $("moveinfo").replaceChildren(el("p", { class: "muted" }, "Posição inicial. Use ◀ ▶ ou as setas do teclado."));
    return;
  }
  const m = moves[state.ply - 1];
  renderBoard(m.fen_after, [m.uci.slice(0, 2), m.uci.slice(2, 4)]);
  renderEval(m.eval_white_after);
  const c = m.classification;
  const info = [
    el("h3", {}, `${m.move_number}${m.color === "white" ? "." : "..."} ${m.san} `, badge(c.label), " ", c.symbol),
    el("p", {}, `Win%: ${c.win_pct_best}% → ${c.win_pct_played}%  ·  ΔXP: ${(c.delta_xp * 100).toFixed(1)}%  ·  CPL: ${m.cp_loss}`),
  ];
  if (m.opening) info.push(el("p", { class: "muted" }, "📖 " + m.opening));
  if (m.best_engine_move && m.best_engine_move !== m.san && c.label !== "Book")
    info.push(el("p", {}, "Melhor lance: ", el("b", {}, m.best_engine_move), el("span", { class: "muted" }, "  " + m.pv_line.join(" "))));
  if (state.game.turning_point_ply === m.ply) info.push(el("p", { class: "fail" }, "⚠ Ponto de virada da partida."));
  info.push(el("button", { onclick: () => askCoach(m) }, "🎓 Explicar com o Coach AI"));
  $("moveinfo").replaceChildren(...info);
}

async function askCoach(m) {
  const box = $("coachbox");
  box.hidden = false;
  box.replaceChildren(el("p", { class: "muted" }, "Consultando o Coach AI..."));
  try {
    const r = await api("/api/coach", {
      user_rating: rating(), fen_before: m.fen_before, fen_after: m.fen_after, move_played: m.san,
      classification: m.classification.label, eval_before: m.eval_before, eval_after: m.eval_after,
      best_engine_move: m.best_engine_move, pv_line: m.pv_line,
    });
    box.replaceChildren(
      el("h3", {}, r.move_label),
      el("p", {}, el("b", {}, r.one_sentence_summary)),
      el("p", {}, r.detailed_explanation),
      el("p", {}, "Conceito: ", el("b", {}, r.tactical_concept)),
      el("p", { class: "tip" }, "💡 " + r.actionable_tip),
    );
  } catch (e) {
    box.replaceChildren(el("p", { class: "fail" }, "Coach indisponível: " + e.message));
  }
}

function renderMoves() {
  const list = $("moves");
  list.replaceChildren();
  for (const m of state.game.moves) {
    if (m.color === "white") list.append(el("span", { class: "num" }, m.move_number + "."));
    else if (m.ply === 1) list.append(el("span", { class: "num" }, m.move_number + "..."), el("span"));
    const c = m.classification;
    list.append(el("span", { class: "mv", "data-ply": m.ply, onclick: () => showPly(m.ply) },
      m.san, el("span", { class: "sym", style: `color:${COLORS[c.label]}` }, c.symbol)));
  }
}

async function renderSummary() {
  const s = state.game.summary;
  const me = $("side").value;
  const order = ["Brilliant", "Great", "Best", "Excellent", "Good", "Book", "Inaccuracy", "Mistake", "Miss", "Blunder"];
  const table = el("table", {},
    el("tr", {}, el("th", {}, ""), el("th", {}, "Brancas"), el("th", {}, "Pretas")),
    el("tr", {}, el("td", {}, "CPL médio"), el("td", {}, String(s.white.acpl)), el("td", {}, String(s.black.acpl))),
    ...order.map((k) => el("tr", {}, el("td", {}, badge(k)),
      el("td", {}, String(s.white.counts[k] || 0)), el("td", {}, String(s.black.counts[k] || 0)))),
  );
  const out = [el("h3", {}, "Resumo"), table];

  try {
    const track = await api(`/api/curriculum/rating/${rating()}`);
    const mine = s[me];
    const prog = await api("/api/progress", { track_id: track.id, acpl: mine.acpl, blunders_per_game: mine.blunders });
    out.push(el("h3", {}, `Trilha ${track.id}: ${track.title}`), el("p", { class: "muted" }, track.approval_text));
    for (const [k, c] of Object.entries(prog.checks)) {
      const v = c.value == null ? "—" : c.value;
      out.push(el("p", { class: c.ok ? "ok" : "fail" }, `${c.ok ? "✔" : "✘"} ${k}: ${v} (meta ${c.target})`));
    }
    out.push(el("p", { class: "muted" }, "Métrica de uma única partida; a aprovação exige consistência em várias partidas."));
  } catch (e) { /* currículo opcional */ }
  $("summary").replaceChildren(...out);
}

async function analyze() {
  const pgn = $("pgn").value.trim();
  if (!pgn) return;
  const btn = $("analyze");
  btn.disabled = true;
  $("status").className = "status";
  $("status").textContent = "Analisando com o Stockfish... (pode levar alguns segundos por lance)";
  try {
    state.game = await api("/api/analyze-game", { pgn, depth: parseInt($("depth").value, 10) || 14 });
    $("result").hidden = false;
    $("status").textContent = `${state.game.moves.length} lances analisados.`;
    renderMoves();
    showPly(state.game.turning_point_ply || 0);
    renderSummary();
  } catch (e) {
    $("status").className = "status error";
    $("status").textContent = "Erro: " + e.message;
  } finally {
    btn.disabled = false;
  }
}

// ----------------------------------------------------------------- trilhas -

async function loadCurriculum() {
  if (!state.curriculum) state.curriculum = await api("/api/curriculum");
  const { tracks, ccat, daily_routine, analysis_method } = state.curriculum;
  const current = tracks.find((t) => rating() >= t.min_rating && rating() < t.max_rating)
    || (rating() < 800 ? tracks[0] : tracks[tracks.length - 1]);
  const list = (items) => el("ul", {}, items.map((i) => el("li", {}, i)));

  $("tracks").replaceChildren(...tracks.map((t) => el("div", { class: "card track" + (t === current ? " current" : "") },
    el("h3", {}, `Trilha ${t.id} · ${t.min_rating}–${t.max_rating} Elo — ${t.title}`),
    el("h4", {}, "Foco didático"), list(t.focus),
    el("h4", {}, "Finais fundamentais"), list(t.endgames),
    t.openings.length ? el("h4", {}, "Aberturas") : null, t.openings.length ? list(t.openings) : null,
    el("h4", {}, "Bibliografia"), list(t.bibliography.map((b) => `${b.title} — ${b.author}`)),
    el("h4", {}, "Métrica de aprovação"), el("p", {}, t.approval_text),
  )));

  $("method").replaceChildren(
    el("div", { class: "card track" }, el("h3", {}, "Protocolo CCAT"),
      el("h4", {}, "Checagem defensiva"), list(ccat.defensive),
      el("h4", {}, "Checagem ofensiva"), list(Object.entries(ccat.offensive).map(([k, v]) => `${k}: ${v}`)),
      el("h4", {}, "Prioridades por fase"), list(Object.entries(ccat.phase_priorities).map(([k, v]) => `${k}: ${v}`))),
    el("div", { class: "card track" }, el("h3", {}, "Rotina diária (30 a 60 min)"),
      el("table", {}, el("tr", {}, ...["Bloco", "Atividade", "Duração", "Objetivo"].map((h) => el("th", {}, h))),
        ...daily_routine.map((r) => el("tr", {}, ...[r.block, r.activity, r.minutes + " min", r.goal].map((c) => el("td", {}, c)))))),
    el("div", { class: "card track" }, el("h3", {}, "Análise de partidas em 6 passos"),
      el("ol", {}, analysis_method.map((s) => el("li", {}, s)))),
  );
}

// ------------------------------------------------------------------ eventos -

document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === b));
  document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === b.dataset.tab));
  if (b.dataset.tab !== "analysis") loadCurriculum();
}));
document.querySelectorAll("[data-nav]").forEach((b) => b.addEventListener("click", () => {
  if (!state.game) return;
  const n = state.game.moves.length;
  showPly({ first: 0, prev: state.ply - 1, next: state.ply + 1, last: n }[b.dataset.nav]);
}));
document.addEventListener("keydown", (e) => {
  if (!state.game || e.target.tagName === "TEXTAREA" || e.target.tagName === "INPUT") return;
  if (e.key === "ArrowLeft") showPly(state.ply - 1);
  if (e.key === "ArrowRight") showPly(state.ply + 1);
});
$("analyze").addEventListener("click", analyze);
$("side").addEventListener("change", () => state.game && (showPly(state.ply), renderSummary()));
$("rating").addEventListener("change", () => { if (state.curriculum) loadCurriculum(); if (state.game) renderSummary(); });
