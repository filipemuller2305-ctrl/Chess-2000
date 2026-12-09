"use strict";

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
const GOOD_LABELS = new Set(["Brilliant", "Great", "Best", "Excellent", "Book"]);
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

const rating = () => parseInt($("rating").value, 10) || 1200;
const store = {
  get(key, fallback) { try { return JSON.parse(localStorage.getItem("cc2000." + key)) ?? fallback; } catch { return fallback; } },
  set(key, value) { localStorage.setItem("cc2000." + key, JSON.stringify(value)); },
};

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : res.statusText);
  return data;
}

function badge(label) {
  return el("span", { class: "badge", style: `background:${COLORS[label]}` }, LABELS_PT[label] || label);
}

function setStatus(node, text, kind = "") {
  node.className = "status " + kind;
  node.textContent = text;
}

async function askCoach(box, m) {
  box.hidden = false;
  box.replaceChildren(el("p", { class: "muted" }, "Consultando o Coach..."));
  try {
    const r = await api("/api/coach", {
      user_rating: rating(), fen_before: m.fen_before, move_played: m.san,
      classification: m.classification.label, eval_before: m.eval_before, eval_after: m.eval_after,
      best_engine_move: m.best_engine_move, pv_line: m.pv_line || [],
    });
    box.replaceChildren(
      el("h3", {}, r.move_label),
      el("p", {}, el("b", {}, r.one_sentence_summary)),
      el("p", {}, r.detailed_explanation),
      el("p", {}, "Conceito: ", el("b", {}, r.tactical_concept)),
      el("p", { class: "tip" }, "💡 " + r.actionable_tip),
      el("p", { class: "muted small" }, r.source === "offline"
        ? "Coach offline (gratuito): explicação gerada pelo Stockfish e por regras do tabuleiro."
        : "Explicação gerada pelo Claude."),
    );
  } catch (e) {
    box.replaceChildren(el("p", { class: "fail" }, "Coach indisponível: " + e.message));
  }
}

function pgnFrom(sans, startFen, result = "*") {
  const startTurn = startFen.split(" ")[1];
  let num = parseInt(startFen.split(" ")[5] || "1", 10);
  let out = startFen !== START_FEN ? `[SetUp "1"]\n[FEN "${startFen}"]\n\n` : "";
  let white = startTurn === "w";
  sans.forEach((san, i) => {
    if (white) out += `${num}. `;
    else if (i === 0) out += `${num}... `;
    out += san + " ";
    if (!white) num++;
    white = !white;
  });
  return out + result;
}

// ============================================================== JOGAR ====

const play = {
  board: null, startFen: START_FEN, moves: [], sans: [], userColor: "w",
  over: false, busy: false, lastFeedback: null,
};

function playInit() {
  play.board = new ChessBoard($("play-board"), { onMove: playUserMove });
  play.board.set({ fen: START_FEN, interactive: false });
  $("play-strength").value = rating();
  $("play-new").onclick = playNew;
  $("play-undo").onclick = playUndo;
  $("play-flip").onclick = () => play.board.set({ flipped: !play.board.flipped, legal: play.board.legal });
  $("play-resign").onclick = () => {
    if (!play.moves.length || play.over) return;
    playFinish(play.userColor === "w" ? "0-1" : "1-0", "Você abandonou.");
  };
  $("play-analyze").onclick = () => {
    $("pgn").value = pgnFrom(play.sans, play.startFen, play.result || "*");
    $("side").value = play.userColor === "w" ? "white" : "black";
    switchTab("analysis");
    analyze();
  };
}

async function playNew() {
  const choice = $("play-color").value;
  play.userColor = choice === "random" ? (Math.random() < 0.5 ? "w" : "b") : choice[0];
  play.startFen = $("play-fen").value.trim() || START_FEN;
  play.moves = []; play.sans = []; play.over = false; play.result = null;
  $("play-feedback-box").hidden = true; $("coach-play").hidden = true; $("play-analyze").hidden = true;
  try {
    const st = await api("/api/play/state", { start_fen: play.startFen, moves: [] });
    play.board.set({ fen: st.fen, legal: st.legal_moves, lastMove: null, flipped: play.userColor === "b", interactive: false });
    renderPlayMoves();
    if (st.turn[0] !== play.userColor) await playRequest(null);
    else playReady(st);
  } catch (e) {
    setStatus($("play-status"), "Erro: " + e.message, "error");
  }
}

function playReady(st) {
  play.board.set({ fen: st.fen, legal: st.legal_moves, lastMove: play.board.lastMove, interactive: !st.is_over, flipped: play.board.flipped });
  if (st.is_over) {
    const msg = { checkmate: "Xeque-mate.", stalemate: "Afogamento: empate.", insufficient_material: "Material insuficiente: empate.",
      threefold_repetition: "Repetição: empate.", fivefold_repetition: "Repetição: empate.", fifty_moves: "Regra dos 50 lances: empate.",
      seventyfive_moves: "Regra dos 75 lances: empate." }[st.reason] || "Fim de jogo.";
    playFinish(st.result, msg);
  } else {
    setStatus($("play-status"), st.is_check ? "Sua vez — você está em xeque!" : "Sua vez.");
  }
}

function playFinish(result, msg) {
  play.over = true; play.result = result;
  play.board.set({ interactive: false, legal: [], lastMove: play.board.lastMove, flipped: play.board.flipped });
  const won = (result === "1-0" && play.userColor === "w") || (result === "0-1" && play.userColor === "b");
  const text = result === "1/2-1/2" ? "½–½" : won ? "Você venceu!" : "Você perdeu.";
  setStatus($("play-status"), `${msg} ${text} (${result})`, won ? "ok" : "");
  $("play-analyze").hidden = false;
}

async function playUserMove(uci) {
  if (play.busy || play.over) return;
  await playRequest(uci);
}

async function playRequest(uci) {
  play.busy = true;
  play.board.set({ interactive: false, legal: play.board.legal, lastMove: uci || play.board.lastMove, flipped: play.board.flipped });
  setStatus($("play-status"), uci ? "IA pensando..." : "IA jogando...");
  try {
    const r = await api("/api/play/move", {
      start_fen: play.startFen, moves: play.moves, move: uci, rating: parseInt($("play-strength").value, 10) || 1200,
      feedback: $("play-feedback").checked,
    });
    if (r.user_move) {
      play.moves.push(r.user_move.uci); play.sans.push(r.user_move.san);
      if (r.user_move.classification) showPlayFeedback(r.user_move);
    }
    if (r.engine_move) { play.moves.push(r.engine_move.uci); play.sans.push(r.engine_move.san); }
    play.board.lastMove = r.engine_move ? r.engine_move.uci : uci;
    renderPlayMoves();
    playReady(r.state);
  } catch (e) {
    setStatus($("play-status"), "Erro: " + e.message, "error");
    play.board.set({ interactive: true, legal: play.board.legal, flipped: play.board.flipped });
  } finally {
    play.busy = false;
  }
}

function showPlayFeedback(m) {
  const c = m.classification;
  const box = $("play-feedback-box");
  box.hidden = false;
  $("coach-play").hidden = true;
  const parts = [el("h3", {}, `Seu lance ${m.san} `, badge(c.label), " ", c.symbol),
    el("p", { class: "muted" }, `Win%: ${c.win_pct_best}% → ${c.win_pct_played}%`)];
  if (!GOOD_LABELS.has(c.label) && m.best_engine_move)
    parts.push(el("p", {}, "Melhor era: ", el("b", {}, m.best_engine_move)));
  if (["Inaccuracy", "Mistake", "Miss", "Blunder"].includes(c.label))
    parts.push(el("button", { onclick: () => askCoach($("coach-play"), { ...m, classification: c }) }, "🎓 Por quê? (Coach AI)"));
  box.replaceChildren(...parts);
  play.lastFeedback = m;
}

function playUndo() {
  if (play.busy || !play.moves.length) return;
  // Volta até o último lance do usuário (desfaz a resposta da IA e o seu lance).
  const startTurn = play.startFen.split(" ")[1];
  const sideAt = (i) => (i % 2 === 0 ? startTurn : startTurn === "w" ? "b" : "w");
  let n = play.moves.length - 1;
  while (n >= 0 && sideAt(n) !== play.userColor) n--;
  if (n < 0) return;
  play.moves = play.moves.slice(0, n); play.sans = play.sans.slice(0, n);
  play.over = false; $("play-analyze").hidden = true;
  api("/api/play/state", { start_fen: play.startFen, moves: play.moves }).then((st) => {
    play.board.lastMove = play.moves[play.moves.length - 1] || null;
    renderPlayMoves();
    playReady(st);
  });
}

function renderPlayMoves() {
  const startTurn = play.startFen.split(" ")[1];
  let num = parseInt(play.startFen.split(" ")[5] || "1", 10);
  const out = [];
  let white = startTurn === "w";
  play.sans.forEach((san, i) => {
    if (white) out.push(el("span", { class: "num" }, num + "."));
    else if (i === 0) out.push(el("span", { class: "num" }, num + "..."));
    out.push(el("span", { class: "mvs" }, san));
    if (!white) num++;
    white = !white;
  });
  $("play-moves").replaceChildren(...(out.length ? out : [el("span", { class: "muted" }, "Nenhum lance ainda.")]));
}

// ========================================================= EXERCÍCIOS ====

const ex = {
  board: null, data: null, sub: "tactics", current: null, step: 0, fen: null,
  failed: false, done: false, drillMoves: [],
};

async function exInit() {
  ex.board = new ChessBoard($("ex-board"), { onMove: exUserMove });
  const sel = $("ex-track");
  for (let t = 1; t <= 6; t++) sel.append(el("option", { value: t }, `Trilha ${t}`));
  sel.onchange = () => { renderExList(); exNext(); };
  document.querySelectorAll(".subtab").forEach((b) => b.onclick = () => {
    document.querySelectorAll(".subtab").forEach((x) => x.classList.toggle("active", x === b));
    ex.sub = b.dataset.sub;
    $("ex-track-wrap").hidden = ex.sub === "mistakes";
    renderExList(); exNext();
  });
  $("ex-next").onclick = exNext;
  $("ex-retry").onclick = () => ex.current && exStart(ex.current);
  $("ex-solution").onclick = exShowSolution;
}

async function exLoad() {
  if (!ex.data) ex.data = await api("/api/exercises");
  $("ex-track").value = currentTrackId();
  renderExList();
  renderExStats();
  if (!ex.current) exNext();
}

function currentTrackId() {
  const r = rating();
  if (r < 1000) return 1;
  return Math.min(6, Math.floor((r - 1000) / 200) + 2);
}

function exItems() {
  const track = parseInt($("ex-track").value, 10);
  if (ex.sub === "tactics") return ex.data.puzzles.filter((p) => p.track === track).map((p) => ({ kind: "puzzle", ...p }));
  if (ex.sub === "drills") return ex.data.drills.filter((d) => d.track <= track).map((d) => ({ kind: "drill", ...d }));
  return store.get("mistakes", []).map((m, i) => ({ kind: "mistake", id: "M" + i, ...m }));
}

function exResult(id) { return store.get("results", {})[id]; }

function renderExList() {
  const items = exItems();
  const list = $("ex-list");
  if (!items.length) {
    list.replaceChildren(el("p", { class: "muted" }, ex.sub === "mistakes"
      ? "Nenhum erro salvo ainda. Analise uma partida: seus erros, capivaradas e oportunidades perdidas viram exercícios aqui."
      : "Nenhum exercício nesta trilha."));
    return;
  }
  list.replaceChildren(...items.map((it) => {
    const r = exResult(it.id);
    const icon = r ? (r.first ? "✔" : "✱") : "○";
    const label = it.kind === "puzzle" ? `${it.id} · ${it.themes.join(", ")}`
      : it.kind === "drill" ? `${it.id} · T${it.track} · ${it.title}` : `${it.san_played} (lance ${it.move_number}) · ${LABELS_PT[it.label]}`;
    return el("div", { class: "exitem" + (ex.current && ex.current.id === it.id ? " cur" : ""), onclick: () => exStart(it) },
      el("span", { class: r ? (r.first ? "ok" : "warn") : "muted" }, icon), " ", label);
  }));
}

function renderExStats() {
  const results = store.get("results", {});
  const parts = [];
  for (let t = 1; t <= 6; t++) {
    const ids = new Set(ex.data.puzzles.filter((p) => p.track === t).map((p) => p.id));
    const tried = Object.entries(results).filter(([id]) => ids.has(id));
    if (!tried.length) continue;
    const acc = Math.round(100 * tried.filter(([, r]) => r.first).length / tried.length);
    parts.push(`T${t}: ${acc}% (${tried.length})`);
  }
  $("ex-stats").textContent = parts.length ? "Acerto de primeira — " + parts.join(" · ") : "";
}

function tacticsAccuracy(track) {
  if (!ex.data) return null;
  const ids = new Set(ex.data.puzzles.filter((p) => p.track === track).map((p) => p.id));
  const tried = Object.entries(store.get("results", {})).filter(([id]) => ids.has(id));
  return tried.length ? Math.round(100 * tried.filter(([, r]) => r.first).length / tried.length) : null;
}

function exSave(id, first) {
  const results = store.get("results", {});
  if (!results[id]) results[id] = { first };
  store.set("results", results);
  renderExStats();
  renderExList();
}

function exNext() {
  const items = exItems();
  if (!items.length) { ex.current = null; ex.board.set({ fen: "8/8/8/8/8/8/8/8 w - - 0 1" }); $("ex-title").textContent = ""; $("ex-prompt").textContent = ""; return; }
  const idx = ex.current ? items.findIndex((i) => i.id === ex.current.id) : -1;
  const rest = [...items.slice(idx + 1), ...items.slice(0, idx + 1)];
  exStart(rest.find((i) => !exResult(i.id)) || rest[0]);
}

async function exStart(item) {
  ex.current = item; ex.step = 0; ex.failed = false; ex.done = false; ex.drillMoves = [];
  ex.fen = item.fen || item.fen_before;
  setStatus($("ex-result"), "");
  renderExList();
  const st = await api("/api/play/state", { start_fen: ex.fen, moves: [] });
  const userWhite = st.turn === "white";
  ex.board.set({ fen: st.fen, legal: st.legal_moves, lastMove: item.last_move || null, flipped: !userWhite, interactive: true });
  const side = userWhite ? "Brancas" : "Pretas";
  if (item.kind === "puzzle") {
    $("ex-title").textContent = item.themes.join(" · ");
    $("ex-prompt").textContent = item.mate_in ? `${side} jogam e dão mate em ${item.mate_in}.`
      : `${side} jogam e ganham material (${item.user_moves} lance${item.user_moves > 1 ? "s" : ""}).`;
  } else if (item.kind === "drill") {
    $("ex-title").textContent = item.title;
    $("ex-prompt").replaceChildren(el("b", {}, `Você joga de ${side}. ${item.goal_text}`), el("br"), el("span", { class: "muted" }, "💡 " + item.hint));
  } else {
    $("ex-title").textContent = `Da sua partida: lance ${item.move_number}`;
    $("ex-prompt").textContent = `${side} jogam. Na partida você jogou ${item.san_played} (${LABELS_PT[item.label]}). Encontre um lance melhor.`;
  }
}

async function exUserMove(uci) {
  const item = ex.current;
  if (!item || ex.done) return;
  ex.board.set({ interactive: false, legal: ex.board.legal, lastMove: uci, flipped: ex.board.flipped });
  try {
    if (item.kind === "puzzle") await exPuzzleMove(item, uci);
    else if (item.kind === "drill") await exDrillMove(item, uci);
    else await exMistakeMove(item, uci);
  } catch (e) {
    setStatus($("ex-result"), "Erro: " + e.message, "error");
    ex.board.set({ interactive: true, legal: ex.board.legal, flipped: ex.board.flipped });
  }
}

async function exPuzzleMove(item, uci) {
  const r = await api(`/api/exercises/puzzle/${item.id}/check`, { step: ex.step, move: uci });
  if (!r.correct) {
    ex.failed = true;
    setStatus($("ex-result"), "✘ Não é esse. Tente de novo (ou veja a solução).", "error");
    ex.board.set({ fen: r.fen, legal: r.legal_moves, interactive: true, flipped: ex.board.flipped, lastMove: item.last_move });
    return;
  }
  ex.step = r.next_step;
  if (r.done) {
    ex.done = true;
    ex.board.set({ fen: r.fen, legal: [], interactive: false, flipped: ex.board.flipped, lastMove: r.reply || uci });
    setStatus($("ex-result"), ex.failed ? "✔ Resolvido (com erro antes)." : "✔ Correto! Resolvido de primeira.", "ok");
    exSave(item.id, !ex.failed);
  } else {
    setStatus($("ex-result"), "✔ Boa! Continue...", "ok");
    ex.board.set({ fen: r.fen, legal: r.legal_moves, interactive: true, flipped: ex.board.flipped, lastMove: r.reply });
  }
}

async function exDrillMove(item, uci) {
  setStatus($("ex-result"), "Engine respondendo...");
  const r = await api(`/api/exercises/drill/${item.id}/move`, { moves: ex.drillMoves, move: uci });
  ex.drillMoves.push(r.user_move.uci);
  if (r.engine_move) ex.drillMoves.push(r.engine_move.uci);
  const s = r.status;
  const live = s.state === "playing";
  ex.board.set({ fen: r.state.fen, legal: r.state.legal_moves, interactive: live, flipped: ex.board.flipped, lastMove: r.engine_move ? r.engine_move.uci : uci });
  if (live) setStatus($("ex-result"), `Lance ${s.user_moves} de ${item.max_moves}.`);
  else {
    ex.done = true;
    setStatus($("ex-result"), (s.state === "success" ? "✔ " : "✘ ") + s.message, s.state === "success" ? "ok" : "error");
    if (s.state === "success") exSave(item.id, true);
  }
}

async function exMistakeMove(item, uci) {
  const r = await api("/api/analyze-move", { fen: item.fen_before, move: uci, depth: 14 });
  const label = r.classification.label;
  if (GOOD_LABELS.has(label) || label === "Good") {
    ex.done = true;
    ex.board.set({ fen: r.fen_after, legal: [], interactive: false, flipped: ex.board.flipped, lastMove: uci });
    setStatus($("ex-result"), `✔ ${r.move}: ${LABELS_PT[label]}! A engine sugeria ${r.best_engine_move}.`, "ok");
    exSave(item.id, !ex.failed);
  } else {
    ex.failed = true;
    setStatus($("ex-result"), `✘ ${r.move}: ${LABELS_PT[label]}. Tente de novo.`, "error");
    ex.board.set({ interactive: true, legal: ex.board.legal, flipped: ex.board.flipped, lastMove: null });
  }
}

async function exShowSolution() {
  const item = ex.current;
  if (!item || ex.done) return;
  ex.failed = true;
  if (item.kind === "puzzle") {
    const r = await api(`/api/exercises/puzzle/${item.id}/hint`, { step: ex.step, move: "" });
    ex.board.set({ fen: ex.board.fen, legal: ex.board.legal, interactive: true, flipped: ex.board.flipped,
      marks: { [r.move.slice(0, 2)]: "hint", [r.move.slice(2, 4)]: "hint" } });
    setStatus($("ex-result"), "Solução: mova a peça destacada para a casa destacada.");
  } else if (item.kind === "mistake") {
    setStatus($("ex-result"), `A engine sugeria ${item.best_engine_move}.`);
  } else {
    setStatus($("ex-result"), "💡 " + item.hint);
  }
}

function saveMistakes(game, userColor) {
  const saved = store.get("mistakes", []);
  const keys = new Set(saved.map((m) => m.fen_before + m.san_played));
  for (const m of game.moves) {
    if (m.color !== userColor || !["Mistake", "Miss", "Blunder"].includes(m.classification.label)) continue;
    if (keys.has(m.fen_before + m.san)) continue;
    saved.push({ fen_before: m.fen_before, san_played: m.san, best_engine_move: m.best_engine_move,
      move_number: m.move_number, label: m.classification.label });
  }
  store.set("mistakes", saved.slice(-60));
}

// ============================================================ ANÁLISE ====

const state = { game: null, ply: 0, curriculum: null, board: null };

function renderEval(cpWhite) {
  const win = 1 / (1 + Math.pow(10, -cpWhite / 400));
  const flip = $("side").value === "black";
  $("evalfill").style.height = ((flip ? 1 - win : win) * 100) + "%";
  $("evalfill").style.top = flip ? "0" : "";
  $("evalfill").style.bottom = flip ? "" : "0";
  const abs = Math.abs(cpWhite);
  $("evaltext").textContent = abs >= 9000 ? "M" + (10000 - abs) : (cpWhite / 100).toFixed(1);
}

function showPly(ply) {
  const moves = state.game.moves;
  state.ply = Math.max(0, Math.min(ply, moves.length));
  document.querySelectorAll(".mv").forEach((n) => n.classList.toggle("cur", +n.dataset.ply === state.ply));
  $("coachbox").hidden = true;
  const flipped = $("side").value === "black";

  if (state.ply === 0) {
    state.board.set({ fen: moves.length ? moves[0].fen_before : START_FEN, lastMove: null, flipped });
    renderEval(0);
    $("moveinfo").replaceChildren(el("p", { class: "muted" }, "Posição inicial. Use ◀ ▶ ou as setas do teclado."));
    return;
  }
  const m = moves[state.ply - 1];
  state.board.set({ fen: m.fen_after, lastMove: m.uci, flipped });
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
  info.push(el("button", { onclick: () => askCoach($("coachbox"), m) }, "🎓 Explicar com o Coach AI"));
  $("moveinfo").replaceChildren(...info);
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
    if (!ex.data) ex.data = await api("/api/exercises");
    const mine = s[me];
    const prog = await api("/api/progress", {
      track_id: track.id, acpl: mine.acpl, blunders_per_game: mine.blunders, tactics_accuracy: tacticsAccuracy(track.id),
    });
    out.push(el("h3", {}, `Trilha ${track.id}: ${track.title}`), el("p", { class: "muted" }, track.approval_text));
    for (const [k, c] of Object.entries(prog.checks)) {
      const v = c.value == null ? "—" : c.value;
      out.push(el("p", { class: c.ok ? "ok" : "fail" }, `${c.ok ? "✔" : "✘"} ${k}: ${v} (meta ${c.target})`));
    }
    out.push(el("p", { class: "muted" }, "Métrica de uma única partida; a aprovação exige consistência em várias partidas. O acerto tático vem da aba Exercícios."));
  } catch (e) { /* currículo opcional */ }
  $("summary").replaceChildren(...out);
}

async function analyze() {
  const pgn = $("pgn").value.trim();
  if (!pgn) return;
  const btn = $("analyze");
  btn.disabled = true;
  setStatus($("status"), "Analisando com o Stockfish... (pode levar alguns segundos por lance)");
  try {
    state.game = await api("/api/analyze-game", { pgn, depth: parseInt($("depth").value, 10) || 14 });
    $("result").hidden = false;
    saveMistakes(state.game, $("side").value);
    const nErr = state.game.moves.filter((m) => m.color === $("side").value && ["Mistake", "Miss", "Blunder"].includes(m.classification.label)).length;
    setStatus($("status"), `${state.game.moves.length} lances analisados. ${nErr} erro(s) seus foram salvos em Exercícios › Meus erros.`);
    renderMoves();
    showPly(state.game.turning_point_ply || 0);
    renderSummary();
  } catch (e) {
    setStatus($("status"), "Erro: " + e.message, "error");
  } finally {
    btn.disabled = false;
  }
}

// ============================================================ TRILHAS ====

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

// ============================================================ EVENTOS ====

function switchTab(name) {
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x.dataset.tab === name));
  document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === name));
  if (name === "tracks" || name === "method") loadCurriculum();
  if (name === "exercises") exLoad();
}

document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
document.querySelectorAll("[data-nav]").forEach((b) => b.addEventListener("click", () => {
  if (!state.game) return;
  const n = state.game.moves.length;
  showPly({ first: 0, prev: state.ply - 1, next: state.ply + 1, last: n }[b.dataset.nav]);
}));
document.addEventListener("keydown", (e) => {
  if (!state.game || !$("analysis").classList.contains("active")) return;
  if (["TEXTAREA", "INPUT", "SELECT"].includes(e.target.tagName)) return;
  if (e.key === "ArrowLeft") showPly(state.ply - 1);
  if (e.key === "ArrowRight") showPly(state.ply + 1);
});
$("analyze").addEventListener("click", analyze);
$("side").addEventListener("change", () => state.game && (showPly(state.ply), renderSummary()));
$("rating").addEventListener("change", () => {
  store.set("rating", rating());
  $("play-strength").value = rating();
  if (state.curriculum) loadCurriculum();
  if (state.game) renderSummary();
  if (ex.data) { $("ex-track").value = currentTrackId(); renderExList(); }
});

$("rating").value = store.get("rating", 1200);
state.board = new ChessBoard($("board"));
playInit();
exInit();
