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
const BAD_LABELS = new Set(["Mistake", "Miss", "Blunder"]);
const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const EMPTY_FEN = "8/8/8/8/8/8/8/8 w - - 0 1";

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
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const radio = (name) => document.querySelector(`input[name="${name}"]:checked`).value;
const setRadio = (name, value) => {
  const r = document.querySelector(`input[name="${name}"][value="${value}"]`);
  if (r) r.checked = true;
};

const rating = () => parseInt($("rating").value, 10) || 1200;
/** Chaves de progresso guardadas no servidor (o localStorage é só cache). */
const SERVER_KEYS = new Set(["results", "streak", "rating", "log", "playSettings"]);
const syncTimers = {};
const store = {
  get(key, fallback) { try { return JSON.parse(localStorage.getItem("cc2000." + key)) ?? fallback; } catch { return fallback; } },
  set(key, value) {
    localStorage.setItem("cc2000." + key, JSON.stringify(value));
    if (!SERVER_KEYS.has(key)) return;
    clearTimeout(syncTimers[key]);
    syncTimers[key] = setTimeout(() => {
      api(`/api/user/state/${key}`, { value }, "PUT").catch(() => { /* offline: fica no cache */ });
    }, 500);
  },
};

/** Traz o progresso do servidor. Na primeira vez, migra o localStorage antigo. */
async function syncState() {
  try {
    if (!localStorage.getItem("cc2000.migrated")) {
      const state = {};
      for (const k of SERVER_KEYS) { const v = store.get(k, null); if (v != null) state[k] = v; }
      const mistakes = store.get("mistakes", []);
      if (Object.keys(state).length || mistakes.length) {
        const r = await api("/api/import", { state, mistakes });
        if (r.cards) toast(`${r.cards} erro(s) antigo(s) migrado(s) para a Revisão.`, "info");
      }
      localStorage.setItem("cc2000.migrated", "1");
    }
    const server = await api("/api/user/state");
    for (const [k, v] of Object.entries(server)) localStorage.setItem("cc2000." + k, JSON.stringify(v));
  } catch { /* servidor fora do ar: usa o cache local */ }
}

const TZ = (() => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch { return ""; } })();

async function api(path, body, method = "POST") {
  let res;
  const headers = TZ ? { "X-Timezone": TZ } : {};
  try {
    res = await fetch(path, body === undefined ? { headers } : {
      method, headers: { ...headers, "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
  } catch {
    throw new Error("Servidor fora do ar. Verifique se o uvicorn ainda está rodando.");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : res.statusText);
  return data;
}

let toastTimer = null;
function toast(msg, kind = "error") {
  const t = $("toast");
  t.textContent = msg;
  t.className = "toast " + kind;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, kind === "error" ? 5000 : 2800);
}

function badge(label) {
  return el("span", { class: "badge", style: `background:${COLORS[label]}` }, LABELS_PT[label] || label);
}

/** Rótulos da taxonomia de erros (carregados do servidor no início). */
let TAX = { phases: {}, kinds: {}, motifs: {} };
async function loadTaxonomy() {
  try { TAX = await api("/api/taxonomy"); } catch { /* sem rótulos: mostra os códigos */ }
}

/** Chips com o tipo, os motivos e a fase de um erro. */
function tagChips(tags) {
  if (!tags) return null;
  return el("div", { class: "tagline" },
    el("span", { class: "tag kind" }, TAX.kinds[tags.kind] || tags.kind),
    ...(tags.motifs || []).map((m) => el("span", { class: "tag" }, TAX.motifs[m] || m)),
    el("span", { class: "tag" }, TAX.phases[tags.phase] || tags.phase));
}

function setStatus(node, text, kind = "") {
  node.className = "status " + kind;
  node.textContent = text;
}

/** Registro de atividades (alimenta o painel Início). */
const activity = {
  all() { return store.get("log", []); },
  add(entry) {
    const log = this.all();
    log.push({ t: Date.now(), ...entry });
    store.set("log", log.slice(-400));
  },
  today() {
    const start = new Date(); start.setHours(0, 0, 0, 0);
    return this.all().filter((e) => e.t >= start.getTime());
  },
};

async function askCoach(box, m, onLine = null) {
  box.hidden = false;
  box.replaceChildren(el("p", { class: "muted" }, "Consultando o Coach..."));
  try {
    const r = await api("/api/coach", {
      user_rating: rating(), fen_before: m.fen_before, move_played: m.san,
      classification: m.classification.label, eval_before: m.eval_before, eval_after: m.eval_after,
      best_engine_move: m.best_engine_move, pv_line: m.pv_line || [],
    });
    box.replaceChildren(
      el("h3", {}, "🎓 ", r.move_label),
      el("p", {}, el("b", {}, r.one_sentence_summary)),
      el("p", {}, r.detailed_explanation),
      el("p", {}, "Conceito: ", el("b", {}, r.tactical_concept)),
      el("p", { class: "tip" }, "💡 " + r.actionable_tip),
      ...(onLine ? coachLines(r.lines || [], onLine) : []),
      el("p", { class: "muted small" }, r.source === "offline"
        ? "Coach offline (gratuito): explicação gerada pelo Stockfish e por regras do tabuleiro."
        : "Explicação gerada pelo Claude."),
    );
    box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (e) {
    box.replaceChildren(el("p", { class: "fail" }, "Coach indisponível: " + e.message));
  }
}

/** Linhas citadas pelo Coach, com lances clicáveis que abrem a variante no tabuleiro. */
function coachLines(lines, onLine) {
  if (!lines.length) return [];
  return [el("div", { class: "coach-lines" },
    el("p", { class: "muted small" }, "Veja no tabuleiro (clique num lance):"),
    ...lines.map((ln) => el("div", { class: "cline" },
      el("button", { class: "linebtn", onclick: () => onLine(ln, ln.moves.length) }, "▶ " + ln.title),
      el("span", { class: "chips" }, ...lineChips(ln.start_fen, ln.moves, -1, (i) => onLine(ln, i + 1))))))];
}

/** Lances numerados (1. e4 e5 2. ...) a partir de um FEN. */
function lineChips(startFen, moves, curIdx, onClick) {
  const parts = startFen.split(" ");
  let num = parseInt(parts[5] || "1", 10);
  let white = parts[1] === "w";
  const out = [];
  moves.forEach((m, i) => {
    if (white) out.push(el("span", { class: "num" }, num + "."));
    else if (i === 0) out.push(el("span", { class: "num" }, num + "..."));
    out.push(el("span", { class: "chip" + (i === curIdx ? " cur" : ""), onclick: () => onClick(i) }, m.san));
    if (!white) num++;
    white = !white;
  });
  return out;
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

/** Peças capturadas e saldo de material a partir do FEN. */
const VALUES = { p: 1, n: 3, b: 3, r: 5, q: 9 };
const FULL = { p: 8, n: 2, b: 2, r: 2, q: 1 };
function material(fen) {
  const count = { w: { p: 0, n: 0, b: 0, r: 0, q: 0 }, b: { p: 0, n: 0, b: 0, r: 0, q: 0 } };
  for (const ch of fen.split(" ")[0]) {
    const lc = ch.toLowerCase();
    if (lc in VALUES) count[ch === lc ? "b" : "w"][lc]++;
  }
  const score = (c) => Object.entries(count[c]).reduce((s, [p, n]) => s + VALUES[p] * n, 0);
  // capturou[c] = peças do adversário que faltam (aproximação: ignora promoções)
  const captured = (c) => {
    const opp = c === "w" ? "b" : "w";
    let s = "";
    for (const p of ["q", "r", "b", "n", "p"]) {
      const missing = Math.max(0, FULL[p] - count[opp][p]);
      s += ChessBoard.glyph(opp === "w" ? p.toUpperCase() : p).repeat(missing);
    }
    return s;
  };
  const diff = score("w") - score("b");
  return { w: { caps: captured("w"), plus: diff > 0 ? diff : 0 }, b: { caps: captured("b"), plus: diff < 0 ? -diff : 0 } };
}

function renderBar(node, { name, color, fen, turn }) {
  const mat = material(fen)[color];
  const who = node.querySelector(".who");
  who.replaceChildren(el("span", { class: "dot-c", style: `background:${color === "w" ? "#f2f2f2" : "#222"}` }), name);
  who.classList.toggle("turn", !!turn);
  node.querySelector(".mat").replaceChildren(...[mat.caps, mat.plus ? el("b", {}, "+" + mat.plus) : null].filter(Boolean));
}

// ============================================================== JOGAR ====

const play = {
  board: null, startFen: START_FEN, moves: [], sans: [], userColor: "w",
  started: false, over: false, busy: false, result: null, aiRating: 1200,
};

function strengthText(v) { return v >= 3200 ? "Máxima" : String(v); }

function playInit() {
  play.board = new ChessBoard($("play-board"), { onMove: playUserMove });
  play.board.set({ fen: START_FEN, interactive: false });
  const s = store.get("playSettings", null);
  $("play-strength").value = s ? s.strength : rating();
  if (s) { setRadio("play-color", s.color); $("play-feedback").checked = s.feedback; }
  $("play-strength-label").textContent = strengthText(+$("play-strength").value);
  $("play-strength").oninput = () => { $("play-strength-label").textContent = strengthText(+$("play-strength").value); };
  $("play-new").onclick = playNew;
  $("play-undo").onclick = playUndo;
  $("play-flip").onclick = () => { play.board.set({ flipped: !play.board.flipped, legal: play.board.legal }); playBars(); };
  $("play-resign").onclick = () => {
    if (!play.started || play.over || play.busy) return;
    if (!confirm("Abandonar a partida?")) return;
    playFinish(play.userColor === "w" ? "0-1" : "1-0", "Você abandonou.");
  };
  playBars();
}

function playBars() {
  const fen = play.board.fen;
  const bottomColor = play.board.flipped ? "b" : "w";
  const name = (c) => (!play.started ? (c === "w" ? "Brancas" : "Pretas")
    : c === play.userColor ? "Você" : `IA · ${strengthText(play.aiRating)}`);
  const turn = play.started && !play.over ? play.board.turn() : null;
  renderBar($("play-bottom"), { name: name(bottomColor), color: bottomColor, fen, turn: turn === bottomColor });
  const top = bottomColor === "w" ? "b" : "w";
  renderBar($("play-top"), { name: name(top), color: top, fen, turn: turn === top });
}

function playPill(text, kind = "") {
  const p = $("play-status");
  p.hidden = !text;
  p.className = "status-pill " + kind;
  p.textContent = text;
}

async function playNew() {
  const choice = radio("play-color");
  play.aiRating = parseInt($("play-strength").value, 10) || 1200;
  store.set("playSettings", { color: choice, strength: play.aiRating, feedback: $("play-feedback").checked });
  play.userColor = choice === "random" ? (Math.random() < 0.5 ? "w" : "b") : choice[0];
  play.startFen = $("play-fen").value.trim() || START_FEN;
  play.moves = []; play.sans = []; play.mistakes = []; play.over = false; play.result = null; play.started = true;
  $("play-feedback-box").hidden = true; $("play-banner").hidden = true;
  try {
    const st = await api("/api/play/state", { start_fen: play.startFen, moves: [] });
    $("play-setup").open = false;
    play.board.set({ fen: st.fen, legal: st.legal_moves, lastMove: null, flipped: play.userColor === "b", interactive: false, check: false });
    renderPlayMoves();
    playBars();
    if (st.turn[0] !== play.userColor) await playRequest(null);
    else playReady(st);
    if (window.matchMedia("(max-width: 980px)").matches) $("play-board").scrollIntoView({ behavior: "smooth", block: "center" });
  } catch (e) {
    play.started = false;
    toast(e.message);
  }
}

function playReady(st) {
  play.board.set({ fen: st.fen, legal: st.legal_moves, lastMove: play.board.lastMove, interactive: !st.is_over,
    flipped: play.board.flipped, check: st.is_check });
  playBars();
  if (st.is_over) {
    const msg = { checkmate: "Xeque-mate.", stalemate: "Afogamento.", insufficient_material: "Material insuficiente.",
      threefold_repetition: "Repetição tripla.", fivefold_repetition: "Repetição.", fifty_moves: "Regra dos 50 lances.",
      seventyfive_moves: "Regra dos 75 lances." }[st.reason] || "Fim de jogo.";
    playFinish(st.result, msg);
  } else {
    playPill(st.is_check ? "Xeque! Sua vez." : "Sua vez.", st.is_check ? "check" : "");
  }
}

function playFinish(result, msg) {
  play.over = true; play.result = result;
  play.board.set({ interactive: false, legal: [], lastMove: play.board.lastMove, flipped: play.board.flipped, check: play.board.check });
  playBars();
  playPill("");
  const won = (result === "1-0" && play.userColor === "w") || (result === "0-1" && play.userColor === "b");
  const draw = result === "1/2-1/2";
  const kind = draw ? "draw" : won ? "win" : "loss";
  const b = $("play-banner");
  b.className = "card banner " + kind;
  b.replaceChildren(
    el("h2", {}, draw ? "Empate" : won ? "Você venceu! 🎉" : "Você perdeu"),
    el("p", { class: "muted" }, `${msg} (${result}) · ${Math.ceil(play.sans.length / 2)} lances contra IA ${strengthText(play.aiRating)}`),
    (play.mistakes || []).length ? el("div", { class: "banner-mistakes" },
      el("p", { class: "small muted" }, "Seus lances a revisar (clique para o Coach explicar):"),
      ...play.mistakes.map((m) => el("button", { class: "mchip", onclick: () => playAnalyze(m.ply) },
        `${Math.floor((m.ply - 1) / 2) + 1}${m.ply % 2 ? "." : "..."} ${m.san} `, badge(m.label)))) : null,
    el("div", { class: "actions" },
      play.sans.length ? el("button", { class: "primary", onclick: () => playAnalyze() }, "🎓 Revisar com o Coach") : null,
      el("button", { onclick: playNew }, "↻ Revanche"),
      el("button", { onclick: () => { $("play-setup").open = true; $("play-setup").scrollIntoView({ behavior: "smooth" }); } }, "⚙ Mudar ajustes")),
  );
  b.hidden = false;
  Sound.end();
  activity.add({ type: "game", result: kind, text: `Partida vs IA ${strengthText(play.aiRating)}: ${draw ? "empate" : won ? "vitória" : "derrota"}` });
}

async function playAnalyze(targetPly = null) {
  const pgn = pgnFrom(play.sans, play.startFen, play.result || "*");
  setRadio("side", play.userColor === "w" ? "white" : "black");
  switchTab("analysis");
  // Reaproveita a análise se a mesma partida já foi analisada.
  if (!(state.game && state.pgn === pgn)) {
    $("pgn").value = pgn;
    if (!(await analyze())) return;
  }
  const me = radio("side");
  let ply = targetPly;
  if (!ply) {
    const bad = state.game.moves.filter((m) => m.color === me && BAD_LABELS.has(m.classification.label));
    bad.sort((a, b) => b.classification.delta_xp - a.classification.delta_xp);
    ply = bad.length ? bad[0].ply : null;
  }
  if (!ply) return;
  showPly(ply);
  askCoach($("coachbox"), state.game.moves[ply - 1], loadCoachLine);
}

function moveSound(san, capture) {
  if (/[+#]/.test(san || "")) Sound.check();
  else if (capture || (san || "").includes("x")) Sound.capture();
  else Sound.move();
}

async function playUserMove(uci) {
  if (play.busy || play.over) return;
  const prevFen = play.board.fen;
  const { capture } = play.board.applyMoveVisual(uci);
  capture ? Sound.capture() : Sound.move();
  playBars();
  await playRequest(uci, prevFen);
}

async function playRequest(uci, prevFen = null) {
  play.busy = true;
  const t0 = Date.now();
  if (!uci) play.board.set({ interactive: false, legal: play.board.legal, lastMove: play.board.lastMove, flipped: play.board.flipped });
  playPill("IA pensando...", "thinking");
  try {
    const r = await api("/api/play/move", {
      start_fen: play.startFen, moves: play.moves, move: uci, rating: play.aiRating,
      feedback: $("play-feedback").checked,
    });
    if (r.user_move) {
      play.moves.push(r.user_move.uci); play.sans.push(r.user_move.san);
      const c = r.user_move.classification;
      if (c) {
        showPlayFeedback(r.user_move);
        if (["Inaccuracy", "Mistake", "Miss", "Blunder"].includes(c.label))
          play.mistakes.push({ ply: play.moves.length, san: r.user_move.san, label: c.label });
      }
    }
    if (r.engine_move) {
      await sleep(Math.max(0, 350 - (Date.now() - t0)));
      play.moves.push(r.engine_move.uci); play.sans.push(r.engine_move.san);
      play.board.lastMove = r.engine_move.uci;
      moveSound(r.engine_move.san);
    }
    renderPlayMoves();
    playReady(r.state);
  } catch (e) {
    toast(e.message);
    if (prevFen) play.board.set({ fen: prevFen, lastMove: play.moves[play.moves.length - 1] || null, flipped: play.board.flipped });
    const st = await api("/api/play/state", { start_fen: play.startFen, moves: play.moves }).catch(() => null);
    if (st) playReady(st); else playPill("Erro: " + e.message, "error");
  } finally {
    play.busy = false;
  }
}

function showPlayFeedback(m) {
  const c = m.classification;
  const box = $("play-feedback-box");
  box.hidden = false;
  const parts = [el("div", { class: "feedback-head" }, el("b", {}, m.san), badge(c.label), el("span", {}, c.symbol))];
  if (!GOOD_LABELS.has(c.label) && c.label !== "Good")
    parts.push(el("p", { class: "muted small" }, "O Coach explica este lance no final da partida."));
  box.replaceChildren(...parts);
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
  play.mistakes = (play.mistakes || []).filter((m) => m.ply <= n);
  play.over = false; $("play-banner").hidden = true; $("play-feedback-box").hidden = true;
  api("/api/play/state", { start_fen: play.startFen, moves: play.moves }).then((st) => {
    play.board.lastMove = play.moves[play.moves.length - 1] || null;
    renderPlayMoves();
    playReady(st);
  }).catch((e) => toast(e.message));
}

function renderPlayMoves() {
  const startTurn = play.startFen.split(" ")[1];
  let num = parseInt(play.startFen.split(" ")[5] || "1", 10);
  const out = [];
  let white = startTurn === "w";
  play.sans.forEach((san, i) => {
    if (white) out.push(el("span", { class: "num" }, num + "."));
    else if (i === 0) out.push(el("span", { class: "num" }, num + "..."));
    out.push(el("span", { class: "mvs" + (i === play.sans.length - 1 ? " last" : "") }, san));
    if (!white) num++;
    white = !white;
  });
  const box = $("play-moves");
  box.replaceChildren(...(out.length ? out : [el("span", { class: "muted" }, "Nenhum lance ainda.")]));
  box.scrollTop = box.scrollHeight;
}

// ========================================================= EXERCÍCIOS ====

const ex = {
  board: null, data: null, sub: "tactics", current: null, step: 0, fen: null,
  failed: false, done: false, drillMoves: [], busy: false,
  // revisão espaçada
  cards: [], stats: null, reviewMoves: [], hint: false, hintStage: 0, t0: 0,
  // treino por motivo (vindo do painel de pontos fracos): { label, themes }
  filter: null,
  // "Para você": puzzles não tentados perto do rating tático (servidor)
  suggest: null, rating: null,
  // repertório de aberturas: visão geral do servidor e o treino em curso
  rep: null, op: null,
  // lições: lista, lição aberta e etapa (exemplos ou prática)
  lessons: null, lesson: null, lsMode: "examples",
  // CCAT: modo, estatísticas e as peças marcadas no modo Ameaças
  ccat: { stats: null, marked: new Set(), stage: null },
};

const AUTO = "auto"; // valor do seletor de trilha para o modo "Para você"

function exInit() {
  ex.board = new ChessBoard($("ex-board"), { onMove: exUserMove });
  ex.board.set({ fen: EMPTY_FEN });
  const sel = $("ex-track");
  sel.append(el("option", { value: AUTO }, "Para você"));
  for (let t = 1; t <= 6; t++) sel.append(el("option", { value: t }, `Trilha ${t}`));
  sel.value = AUTO;
  sel.onchange = async () => { ex.current = null; await refreshSuggest(); renderExList(); renderExStats(); exNext(); };
  document.querySelectorAll(".subtab").forEach((b) => b.onclick = () => exSelectSub(b.dataset.sub));
  $("ex-next").onclick = exNext;
  $("ex-retry").onclick = () => ex.current && exStart(ex.current);
  $("ex-solution").onclick = exShowSolution;
  opInit();
  ex.board.onSquareClick = ccatSquare;
  document.querySelectorAll('input[name="ccat-mode"]').forEach((r) => r.addEventListener("change", () => {
    ex.current = null; ccatDesc(); renderExList(); renderExStats(); exNext();
  }));
  $("ccat-train").onclick = () => openCcat("threats");
  if (window.matchMedia("(max-width: 980px)").matches) $("ex-list").closest("details").open = false;
}

async function loadExercises() {
  if (!ex.data) ex.data = await api("/api/exercises");
  return ex.data;
}

async function exSelectSub(sub) {
  document.querySelectorAll(".subtab").forEach((x) => x.classList.toggle("active", x.dataset.sub === sub));
  ex.sub = sub;
  ex.board.clearArrows();
  if (sub !== "tactics") ex.filter = null;
  $("ex-rating").hidden = sub !== "tactics" || !ex.rating;
  renderExFilter();
  ex.current = null;
  if (sub === "review") await loadCards();
  if (sub === "tactics") await refreshSuggest();
  $("op-tools").hidden = sub !== "openings";
  if (sub === "openings") { await loadRepertoire(); opSearch(); }
  $("ex-next").textContent = "Próximo ▶";
  if (sub === "lessons") { ex.lesson = null; await loadLessons(); }
  $("ccat-tools").hidden = sub !== "ccat";
  if (sub === "ccat") { ccatDesc(); await ccatLoadStats(); }
  renderExList(); renderExStats(); exNext();
}

function renderExFilter() {
  const chip = $("ex-filter");
  const on = ex.sub === "tactics" && ex.filter;
  chip.hidden = !on;
  $("ex-track-wrap").hidden = ex.sub !== "tactics" || !!on;
  if (on) chip.replaceChildren(`Treino: ${ex.filter.label}`,
    el("button", { title: "Remover filtro", onclick: () => { ex.filter = null; exSelectSub("tactics"); } }, "✕"));
}

/** Abre as táticas filtradas pelos temas de um ponto fraco. */
async function trainMotif(label, themes) {
  if (!$("exercises").classList.contains("active")) switchTab("exercises");
  try { await loadExercises(); } catch (e) { toast(e.message); return; }
  await exSelectSub("tactics");
  ex.filter = { label, themes };
  ex.current = null;
  await refreshSuggest();
  renderExFilter(); renderExList(); renderExStats(); exNext();
}

/** Táticas vêm do servidor (pelo rating) no modo "Para você" e no treino por motivo. */
function exSuggestMode() {
  return ex.sub === "tactics" && (!!ex.filter || $("ex-track").value === AUTO);
}

async function refreshSuggest() {
  if (!exSuggestMode()) return;
  const q = new URLSearchParams({ limit: "30" });
  for (const t of (ex.filter ? ex.filter.themes : [])) q.append("theme", t);
  try {
    ex.suggest = await api(`/api/puzzles/suggested?${q}`);
    setRating(ex.suggest.rating);
  } catch (e) { toast(e.message); ex.suggest = null; }
}

/** Atualiza o chip do rating tático; `delta` vem da tentativa recém-registrada. */
function setRating(r, delta = null) {
  if (!r) return;
  ex.rating = r;
  const chip = $("ex-rating");
  chip.hidden = ex.sub !== "tactics";
  chip.replaceChildren(`Rating tático ${r.rating}${r.provisional ? "?" : ""}`);
  chip.title = `Glicko-2 · desvio ±${r.rd} · ${r.games} puzzle(s)` + (r.provisional ? " · provisório" : "");
  if (delta != null) {
    chip.append(el("span", { class: "delta " + (delta >= 0 ? "up" : "down") }, (delta >= 0 ? " +" : " ") + delta));
  }
}

/** Resposta do servidor após a 1ª tentativa de um puzzle (null se já tentado). */
function onRatingUpdate(r) {
  if (!r) return;
  if (ex.sub === "lessons" && ex.lesson) lsRefresh();
  setRating(r, r.delta);
  if (ex.suggest) { ex.suggest.stale = true; ex.suggest.available = Math.max(0, ex.suggest.available - 1); }
  renderExStats();
}

/** Abre a Revisão de hoje (Exercícios › Revisão). */
async function openReview() {
  if (!$("exercises").classList.contains("active")) switchTab("exercises");
  await exSelectSub("review");
}

async function loadCards() {
  try {
    const [all, q] = await Promise.all([api("/api/review/cards"), api("/api/review/queue")]);
    ex.cards = all.cards;
    ex.stats = q.stats;
  } catch (e) { toast(e.message); }
}

async function exLoad() {
  try { await loadExercises(); } catch (e) { toast(e.message); return; }
  if (ex.sub === "review") await loadCards();
  if (!ex.current && $("ex-track").value !== AUTO) $("ex-track").value = currentTrackId();
  if (!ex.current || !ex.suggest) await refreshSuggest();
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
  if (exSuggestMode() && ex.suggest && ex.suggest.puzzles.length) {
    const items = ex.suggest.puzzles.map((p) => ({ kind: "puzzle", ...p }));
    // O puzzle aberto continua na lista mesmo depois de tentado.
    if (ex.current && ex.current.kind === "puzzle" && !items.some((i) => i.id === ex.current.id)) items.unshift(ex.current);
    return items;
  }
  if (ex.sub === "tactics" && ex.filter) {
    // Tema esgotado: todos os puzzles do tema, começando pelos da trilha atual.
    const themes = new Set(ex.filter.themes);
    const cur = currentTrackId();
    return ex.data.puzzles.filter((p) => p.themes.some((t) => themes.has(t)))
      .sort((a, b) => Math.abs(a.track - cur) - Math.abs(b.track - cur) || a.track - b.track || a.id.localeCompare(b.id))
      .map((p) => ({ kind: "puzzle", ...p }));
  }
  if (ex.sub === "tactics") return ex.data.puzzles.filter((p) => p.track === track).map((p) => ({ kind: "puzzle", ...p }));
  if (ex.sub === "drills") return endgameItems();
  if (ex.sub === "openings") return openingItems();
  if (ex.sub === "lessons") return lessonItems();
  if (ex.sub === "ccat") return ccatItems();
  return ex.cards.map((c) => ({ ...c, kind: "card", id: c.id }));
}

// ----------------------------------------------------------------- CCAT --

const ccatMode = () => radio("ccat-mode");

const CCAT_DESC = {
  threats: "Checagem defensiva: o adversário acabou de jogar. Marque as suas peças que ele ganharia se fosse a vez "
    + "dele (atacadas sem defesa suficiente, ou por peça de menor valor) e diga se ele ameaça mate.",
  blunder: "Último passo do CCAT: antes de soltar a peça, confira se o lance é seguro. Se não for, mostre a "
    + "resposta do adversário que castiga.",
};

function ccatDesc() { $("ccat-desc").textContent = CCAT_DESC[ccatMode()]; }

/** Abre Exercícios › CCAT no modo pedido. */
async function openCcat(mode) {
  if (!$("exercises").classList.contains("active")) switchTab("exercises");
  try { await loadExercises(); } catch (e) { toast(e.message); return; }
  setRadio("ccat-mode", mode);
  await exSelectSub("ccat");
}

async function ccatLoadStats() {
  try { ex.ccat.stats = await api("/api/ccat/stats"); } catch (e) { toast(e.message); }
}

function ccatItems() {
  const st = ex.ccat.stats && ex.ccat.stats[ccatMode()];
  if (!st) return [];
  return st.recent.map((r, i) => {
    let label;
    if (ccatMode() === "threats") {
      const parts = [];
      if (r.missed && r.missed.length) parts.push(`esqueceu ${r.missed.join(", ")}`);
      if (r.extra && r.extra.length) parts.push(`marcou à toa ${r.extra.join(", ")}`);
      if (r.mate_ok === false) parts.push("errou o mate");
      label = parts.length ? parts.join(" · ") : `${r.threats} ameaça(s), todas vistas`;
    } else {
      label = r.correct ? (r.truth === "safe" ? "seguro: certo" : "inseguro: certo" + (r.refuted === true ? " · refutação achada" : r.refuted === false ? " · refutação não achada" : ""))
        : r.truth === "safe" ? "alarme falso (era seguro)" : "deixou passar (não era seguro)";
    }
    return { kind: "ccat-hist", id: `h${i}`, correct: r.correct, label };
  });
}

function ccatStart(item) {
  ex.board.clearArrows();
  ex.current = item; ex.done = false; ex.busy = false; ex.step = 0;
  ex.startToken = (ex.startToken || 0) + 1;
  $("ex-coach").hidden = true;
  $("ex-next").textContent = "Próximo ▶";
  $("ex-next").classList.remove("primary");
  setStatus($("ex-result"), "");
}

async function ccatNext() {
  if (ccatMode() === "threats") {
    let p;
    try { p = await api("/api/ccat/threats/next"); } catch (e) { toast(e.message); return; }
    return ccatShow({ ...p, kind: "ccat", mode: "threats", id: "thr-" + p.ref });
  }
  let r;
  try { r = await api("/api/ccat/blunder/next"); } catch (e) { toast(e.message); return; }
  if (!r.item) {
    ex.current = null; ex.ccat.stage = null;
    ex.board.set({ fen: EMPTY_FEN });
    $("ex-title").textContent = "CCAT · Blunder check";
    $("ex-prompt").textContent = r.available ? "Você já respondeu todos os itens disponíveis. 👏"
      : "A base do blunder check não está instalada (scripts/generate_blunder_checks.py).";
    setStatus($("ex-result"), "");
    return;
  }
  ccatShow({ ...r.item, kind: "ccat", mode: "blunder" });
}

/** Mostra um item do CCAT (também usado por "Recomeçar"; só a 1ª resposta conta). */
function ccatShow(item) {
  if (item.mode === "threats") {
    const p = item;
    ccatStart(item);
    ex.ccat.marked = new Set(); ex.ccat.stage = "mark";
    $("ex-solution").textContent = "✔ Conferir";
    ex.board.set({ fen: p.fen, legal: [], lastMove: p.last_move || null, flipped: p.user_color === "black", interactive: false });
    $("ex-title").textContent = "CCAT · Ameaças";
    const mate = el("input", { type: "checkbox", id: "ccat-mate" });
    $("ex-prompt").replaceChildren(
      el("b", {}, "O adversário acabou de jogar. Se fosse a vez dele de novo, o que ele ganharia?"),
      el("span", { class: "muted" }, " Clique nas suas peças (não peões) que ele captura com ganho. Clique de novo para desmarcar."),
      el("div", { class: "ccat-ask" }, el("label", {}, mate, "Ele ameaça mate em 1"),
        el("button", { class: "small-btn", onclick: ccatSubmitThreats }, "Conferir")));
    return;
  }
  const it = item;
  ccatStart(item);
  ex.ccat.stage = "ask";
  $("ex-solution").textContent = "💡 Dica";
  ex.board.set({ fen: it.fen, legal: [], flipped: it.user_color === "black", interactive: false,
    marks: { [it.move.slice(0, 2)]: "hint", [it.move.slice(2, 4)]: "hint" } });
  ex.board.setArrows([it.move.slice(0, 4)]);
  $("ex-title").textContent = `CCAT · Blunder check · ${it.rating}`;
  $("ex-prompt").replaceChildren(
    el("b", {}, `Você pensa em jogar ${it.san}. É seguro?`),
    el("span", { class: "muted" }, " Imagine o lance feito e procure os xeques, capturas e ameaças do adversário."),
    el("div", { class: "ccat-ask" },
      el("button", { class: "small-btn", onclick: () => ccatAnswer(true) }, "✔ Seguro"),
      el("button", { class: "small-btn", onclick: () => ccatAnswer(false) }, "✘ Não é seguro")));
}

function ccatHint(item) {
  if (ex.ccat.stage === "ask") {
    setStatus($("ex-result"), `💡 Depois de ${item.san}, o que ficou sem defesa? Que peça sua saiu de onde defendia algo? `
      + "Quais xeques e capturas o adversário passa a ter?");
  } else if (ex.ccat.stage === "refute") {
    setStatus($("ex-result"), "💡 Comece pelos xeques e capturas. O lance que castiga costuma ser forçante.");
  }
}

function ccatSquare(sq) {
  const it = ex.current;
  if (ex.sub !== "ccat" || !it || it.mode !== "threats" || ex.ccat.stage !== "mark") return;
  const p = ex.board.pieceAt(sq);
  const mine = p && (it.user_color === "white" ? p === p.toUpperCase() : p === p.toLowerCase());
  if (!mine || "pPkK".includes(p)) return;
  ex.ccat.marked.has(sq) ? ex.ccat.marked.delete(sq) : ex.ccat.marked.add(sq);
  ex.board.marks = Object.fromEntries([...ex.ccat.marked].map((x) => [x, "danger"]));
  ex.board.render();
}

async function ccatSubmitThreats() {
  const it = ex.current;
  if (!it || it.mode !== "threats" || ex.ccat.stage !== "mark") return;
  const mate = $("ccat-mate") ? $("ccat-mate").checked : false;
  let r;
  try { r = await api("/api/ccat/threats/check", { ref: it.ref, marked: [...ex.ccat.marked], mate }); } catch (e) { toast(e.message); return; }
  ex.ccat.stage = "done"; ex.done = true;
  const marks = {};
  for (const x of r.threats.pieces) marks[x.square] = r.missed.includes(x.square) ? "miss" : "good";
  for (const sq of r.extra) marks[sq] = "extra";
  ex.board.marks = marks; ex.board.render();
  const lines = r.threats.pieces.map((x) => el("li", {},
    `${r.missed.includes(x.square) ? "✘ esqueceu: " : "✔ "}${x.piece} em ${x.square}: ${x.attackers.join(" ou ")} ganha ${x.gain} ponto(s)`));
  for (const sq of r.extra) lines.push(el("li", {}, `✘ ${sq} não estava em perigo: está defendida o bastante (ou não é atacada).`));
  lines.push(el("li", {}, r.threats.mates.length ? `${r.mate_ok ? "✔" : "✘"} Ameaça de mate: ${r.threats.mates.join(", ")}`
    : `${r.mate_ok ? "✔" : "✘"} Não havia ameaça de mate em 1.`));
  if (!r.threats.pieces.length) lines.unshift(el("li", {}, "Nenhuma peça sua estava em perigo."));
  setStatus($("ex-result"), r.correct ? "✔ Checagem completa!" : "✘ Faltou algo na checagem:", r.correct ? "ok" : "error");
  $("ex-result").append(el("ul", { class: "ccat-list" }, ...lines));
  r.correct ? Sound.good() : Sound.bad();
  exFlash(r.correct);
  $("ex-next").classList.add("primary");
  activity.add({ type: "ccat", ok: r.correct, text: `CCAT ameaças ${r.correct ? "✔" : "✘"}` });
  await ccatLoadStats(); renderExList(); renderExStats();
}

const fmtEval = (cp) => Math.abs(cp) >= 50000 ? (cp > 0 ? "mate a favor" : "mate contra") : (cp > 0 ? "+" : "") + (cp / 100).toFixed(1);

function ccatLineText(v) {
  const line = v.line_san && v.line_san.length ? ` Linha: ${v.line_san.join(" ")}.` : "";
  return `${line} Avaliação: ${fmtEval(v.eval_before)} antes, ${fmtEval(v.eval_after)} depois do lance.`;
}

function ccatVerdictText(v, correct) {
  if (v.safe) return (correct ? "✔ Seguro. " : "✘ Alarme falso: o lance é seguro. ") + "Nenhuma resposta ganha material." + ccatLineText(v);
  return (correct ? "" : "✘ Não é seguro! ") + `${v.refutation_san} castiga.` + ccatLineText(v);
}

async function ccatAnswer(safe) {
  const it = ex.current;
  if (!it || it.mode !== "blunder" || ex.ccat.stage !== "ask" || ex.busy) return;
  ex.busy = true;
  let r;
  try { r = await api(`/api/ccat/blunder/${it.id}/answer`, { safe }); } catch (e) { toast(e.message); ex.busy = false; return; }
  ex.busy = false;
  // O candidato é jogado no tabuleiro.
  ex.board.setArrows([]);
  if (r.refute) {
    ex.ccat.stage = "refute";
    Sound.good();
    ex.board.set({ fen: r.fen, legal: r.legal_moves, lastMove: it.move, interactive: true, flipped: ex.board.flipped, check: r.is_check });
    setStatus($("ex-result"), `✔ Certo, ${it.san} não é seguro. Agora mostre por quê: jogue o lance do adversário que castiga.`, "ok");
    return;
  }
  ex.ccat.stage = "done"; ex.done = true;
  const { capture } = ex.board.applyMoveVisual(it.move);
  capture ? Sound.capture() : Sound.move();
  setStatus($("ex-result"), ccatVerdictText(r.verdict, r.correct), r.correct ? "ok" : "error");
  r.correct ? Sound.good() : Sound.bad();
  exFlash(r.correct);
  $("ex-next").classList.add("primary");
  activity.add({ type: "ccat", ok: r.correct, text: `Blunder check ${it.san} ${r.correct ? "✔" : "✘"}` });
  await ccatLoadStats(); renderExList(); renderExStats();
}

async function ccatRefute(item, uci) {
  if (ex.ccat.stage !== "refute") return;
  const r = await api(`/api/ccat/blunder/${item.id}/refute`, { move: uci });
  ex.ccat.stage = "done"; ex.done = true;
  ex.board.set({ fen: ex.board.fen, legal: [], interactive: false, flipped: ex.board.flipped, lastMove: uci });
  setStatus($("ex-result"), r.found
    ? `✔ Isso, ${r.played_san} castiga.`
      + (r.played_san !== r.verdict.refutation_san ? ` O motor indica ${r.verdict.refutation_san}.` : "")
      + ccatLineText(r.verdict)
    : `✘ ${r.played_san} não castiga. ` + ccatVerdictText(r.verdict, true),
    r.found ? "ok" : "error");
  r.found ? Sound.good() : Sound.bad();
  exFlash(r.found);
  $("ex-next").classList.add("primary");
  activity.add({ type: "ccat", ok: r.found, text: `Blunder check ${item.san}: refutação ${r.found ? "✔" : "✘"}` });
  await ccatLoadStats(); renderExList(); renderExStats();
}

// --------------------------------------------------------------- lições --

function lessonItems() {
  if (ex.lesson && ex.lsMode === "practice") return ex.lesson.puzzles.map((p) => ({ kind: "puzzle", ...p }));
  return (ex.lessons || []).map((l) => ({ ...l, kind: "lesson", id: "lesson-" + l.id, lessonId: l.id }));
}

async function loadLessons() {
  try { ex.lessons = (await api("/api/lessons")).lessons; } catch (e) { toast(e.message); }
}

/** Abre uma lição (Exercícios › Lições), por exemplo a partir do painel de fraquezas. */
async function openLesson(id) {
  if (!$("exercises").classList.contains("active")) switchTab("exercises");
  try { await loadExercises(); } catch (e) { toast(e.message); return; }
  await exSelectSub("lessons");
  await lsOpen(id);
}

/** Cabeçalho da lista quando uma lição está aberta. */
function lessonHead() {
  const l = ex.lesson;
  const pr = l.progress;
  return el("div", { class: "ls-head" },
    el("div", { class: "ls-head-row" }, el("button", { class: "small-btn", onclick: lsBack }, "← Lições"), el("b", {}, l.title),
      el("span", { class: "due" }, ex.lsMode === "practice" && pr && pr.total ? `${pr.done}/${pr.total}` : "")),
    ex.lsMode === "practice"
      ? el("button", { class: "small-btn", onclick: () => { ex.lsMode = "examples"; ex.current = null; renderExList(); renderExStats(); lsShowExample(0); } }, "Rever exemplos")
      : el("button", { class: "small-btn", onclick: lsPractice }, `Ir para a prática (${l.puzzles.length} puzzles)`));
}

async function lsBack() {
  ex.lesson = null; ex.current = null;
  $("ex-next").textContent = "Próximo ▶";
  await loadLessons();
  renderExList(); renderExStats(); lsNext();
}

async function lsOpen(id) {
  let d;
  try { d = await api(`/api/lessons/${id}`); } catch (e) { toast(e.message); return; }
  ex.lesson = d; ex.lsMode = "examples";
  renderExList(); renderExStats();
  lsShowExample(0);
}

async function lsRefresh() {
  if (!ex.lesson) return;
  try { ex.lesson = { ...ex.lesson, ...(await api(`/api/lessons/${ex.lesson.id}`)) }; } catch { return; }
  renderExList(); renderExStats();
}

function lessonBody(open) {
  const l = ex.lesson;
  return el("details", { class: "lesson-body", ...(open ? { open: "" } : {}) },
    el("summary", {}, "📘 A lição"),
    ...l.body.map((t) => el("p", {}, t)),
    el("b", {}, "Pergunte-se:"),
    el("ul", {}, ...l.checklist.map((t) => el("li", {}, t))));
}

async function lsShowExample(i) {
  const l = ex.lesson;
  const e = l.examples[i];
  const item = { ...e, kind: "example", id: `ex-${l.id}-${i}`, index: i };
  ex.current = item; ex.step = 0; ex.done = false; ex.busy = false; ex.failed = false;
  const token = ex.startToken = (ex.startToken || 0) + 1;
  $("ex-coach").hidden = true;
  $("ex-solution").textContent = "👁 Ver solução";
  $("ex-next").textContent = i + 1 < l.examples.length ? "Próximo ▶" : "Praticar ▶";
  $("ex-next").classList.remove("primary");
  setStatus($("ex-result"), "");
  $("ex-title").textContent = `${l.title} · Exemplo ${i + 1} de ${l.examples.length}`;
  // No celular a explicação começa fechada, para o tabuleiro aparecer sem rolar.
  $("ex-prompt").replaceChildren(el("b", {}, e.prompt), lessonBody(i === 0 && window.innerWidth > 700));
  let st;
  try { st = await api("/api/play/state", { start_fen: e.fen, moves: [] }); } catch (err) { toast(err.message); return; }
  if (token !== ex.startToken) return;
  ex.board.set({ fen: st.fen, legal: st.legal_moves, lastMove: e.last_move || null, flipped: e.user_color === "black",
    interactive: true, check: st.is_check });
}

async function lsMove(item, uci, prev) {
  const r = await api(`/api/lessons/${ex.lesson.id}/examples/${item.index}/check`, { step: ex.step, move: uci });
  if (!r.correct) {
    ex.failed = true;
    Sound.bad(); exFlash(false);
    setStatus($("ex-result"), "✘ Não é esse. Releia a pergunta, tente de novo ou veja a solução.", "error");
    await sleep(450);
    ex.board.set({ ...prev, interactive: true, flipped: ex.board.flipped });
    return;
  }
  ex.step = r.next_step;
  if (r.reply) {
    setStatus($("ex-result"), "✔ Isso! Veja a resposta...", "ok");
    await sleep(450);
    moveSound(null, false);
  }
  ex.board.set({ fen: r.fen, legal: r.done ? [] : r.legal_moves, interactive: !r.done, flipped: ex.board.flipped,
    lastMove: r.reply || uci, check: r.is_check });
  if (r.done) return lsExampleDone(item, false);
  setStatus($("ex-result"), "✔ Isso! Continue...", "ok");
}

function lsExampleDone(item, shown) {
  ex.done = true;
  setStatus($("ex-result"), shown ? "Solução: " : ex.failed ? "✔ Resolvido. " : "✔ Correto de primeira! ", shown ? "" : "ok");
  $("ex-result").append(el("b", {}, movesFrom(item)), el("span", { class: "ls-explain" }, item.explain));
  if (!shown) { Sound.good(); exFlash(true); }
  $("ex-next").classList.add("primary");
}

/** Lances da solução, numerados a partir da posição do exemplo. */
function movesFrom(item) {
  const fen = item.fen.split(" ");
  let n = parseInt(fen[5], 10) || 1;
  let white = fen[1] === "w";
  const out = [];
  item.solution_san.forEach((m, i) => {
    out.push(white ? `${n}.${m}` : i === 0 ? `${n}...${m}` : m);
    if (!white) n++;
    white = !white;
  });
  return out.join(" ");
}

async function lsReveal(item) {
  if (ex.done || ex.busy) return;
  ex.busy = true;
  const token = ex.startToken;
  ex.board.set({ fen: ex.board.fen, legal: [], interactive: false, flipped: ex.board.flipped, lastMove: ex.board.lastMove, check: ex.board.check });
  for (let k = ex.step; k < item.solution.length; k++) {
    await sleep(550);
    if (token !== ex.startToken) return;
    const { capture } = ex.board.applyMoveVisual(item.solution[k]);
    capture ? Sound.capture() : Sound.move();
  }
  ex.busy = false;
  lsExampleDone(item, true);
}

async function lsPractice() {
  ex.lsMode = "practice"; ex.current = null;
  $("ex-next").textContent = "Próximo ▶";
  await lsRefresh();
  lsNext();
}

async function lsNext() {
  const l = ex.lesson;
  if (!l) {
    ex.current = null;
    ex.board.set({ fen: EMPTY_FEN });
    $("ex-coach").hidden = true;
    $("ex-title").textContent = "Lições";
    const rec = (ex.lessons || []).filter((x) => x.recommended);
    $("ex-prompt").replaceChildren(el("b", {}, "Escolha uma lição na lista."),
      el("span", { class: "muted" }, " Cada uma tem uma explicação curta, 3 exemplos e 10 puzzles do tema."
        + (rec.length ? " ★ = recomendada pelos erros das suas partidas." : "")));
    setStatus($("ex-result"), "");
    return;
  }
  if (ex.lsMode === "examples") {
    const i = ex.current && ex.current.kind === "example" ? ex.current.index + 1 : 0;
    if (i < l.examples.length) return lsShowExample(i);
    return lsPractice();
  }
  const results = store.get("results", {});
  const next = l.puzzles.find((p) => !p.attempt && !results[p.id] && (!ex.current || p.id !== ex.current.id));
  if (next) return exStart({ kind: "puzzle", ...next });
  lsSummary();
}

function lsSummary() {
  const l = ex.lesson;
  const pr = l.progress || { done: 0, wins: 0, total: 0 };
  ex.current = null;
  $("ex-title").textContent = `${l.title} · prática`;
  $("ex-next").classList.remove("primary");
  if (!pr.total) {
    $("ex-prompt").replaceChildren(el("b", {}, "Ainda não há puzzles deste tema na sua base."),
      el("span", { class: "muted" }, " Os exemplos e a explicação continuam valendo."));
    setStatus($("ex-result"), "");
    return;
  }
  const good = pr.wins >= 0.8 * pr.total;
  $("ex-prompt").replaceChildren(el("b", {}, `Prática concluída: ${pr.wins}/${pr.total} de primeira.`),
    el("span", { class: "muted" }, good ? " Tema dominado. Que tal a próxima lição?"
      : " Releia os exemplos e tente outro conjunto: os erros já foram para a sua Revisão."));
  setStatus($("ex-result"), "");
  $("ex-result").append(el("div", { class: "ls-actions" },
    el("button", { class: "small-btn", onclick: async () => {
      try { ex.lesson = await api(`/api/lessons/${l.id}/new-set`, {}); } catch (e) { toast(e.message); return; }
      renderExList(); renderExStats(); lsNext();
    } }, "Novo conjunto de puzzles"),
    el("button", { class: "small-btn", onclick: () => { ex.lsMode = "examples"; ex.current = null; renderExList(); renderExStats(); lsShowExample(0); } }, "Rever exemplos"),
    el("button", { class: "small-btn", onclick: lsBack }, "Outras lições")));
}

// ------------------------------------------------ aberturas (repertório) --

function openingItems() {
  return ((ex.rep && ex.rep.lines) || []).map((l) => ({ ...l, kind: "line", id: "line-" + l.id, lineId: l.id }));
}

async function loadRepertoire() {
  try { ex.rep = await api("/api/repertoire"); } catch (e) { toast(e.message); }
}

/** Abre Exercícios › Aberturas. */
async function openOpenings() {
  if (!$("exercises").classList.contains("active")) switchTab("exercises");
  try { await loadExercises(); } catch (e) { toast(e.message); return; }
  await exSelectSub("openings");
}

/** Lances numerados: 1.e4 c5 2.Nf3 ... */
function movesText(moves, max = 12) {
  const out = [];
  moves.slice(0, max).forEach((m, i) => out.push(i % 2 === 0 ? `${i / 2 + 1}.${m}` : m));
  return out.join(" ") + (moves.length > max ? " …" : "");
}

function opInit() {
  let timer = null;
  $("op-q").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(opSearch, 250); });
  $("op-add-moves").onclick = () => {
    const moves = $("op-moves").value.split(/\s+/).map((t) => t.replace(/^\d+\.+/, "")).filter(Boolean);
    opAdd(moves, null).then((ok) => { if (ok) $("op-moves").value = ""; });
  };
}

async function opSearch() {
  const q = $("op-q").value.trim();
  let r;
  try { r = await api(`/api/openings/search?${new URLSearchParams({ q, limit: "30" })}`); } catch (e) { toast(e.message); return; }
  const rows = r.openings.map((o) => el("div", { class: "op-res" },
    el("span", { class: "t" }, `${o.eco} · ${o.name}`, el("small", { title: o.name_en }, movesText(o.moves))),
    el("button", { class: "small-btn", title: "Adicionar ao repertório", onclick: () => opAdd(o.moves, o.name) }, "+")));
  $("op-results").replaceChildren(...(q ? [] : [el("small", { class: "muted" }, "Sugestões (linhas das trilhas):")]),
    ...(rows.length ? rows : [el("small", { class: "muted" }, "Nada encontrado.")]));
}

async function opAdd(moves, name) {
  if (!moves.length) return false;
  const color = radio("op-color");
  try {
    const r = await api("/api/repertoire/lines", { color, moves, name });
    toast(r.created ? `Linha adicionada: ${r.line.user_plies.length} lance(s) seu(s) para memorizar.` : "Essa linha já está no seu repertório.", "info");
  } catch (e) { toast(e.message); return false; }
  await loadRepertoire();
  renderExList(); renderExStats();
  if (!ex.current) opNext();
  return true;
}

async function opDelete(item) {
  if (!confirm(`Remover "${item.name}" do repertório?`)) return;
  try { await api(`/api/repertoire/lines/${item.lineId}`, {}, "DELETE"); } catch (e) { toast(e.message); return; }
  if (ex.current && ex.current.id === item.id) ex.current = null;
  await loadRepertoire();
  renderExList(); renderExStats();
  if (!ex.current) opNext();
}

async function opNext() {
  let r;
  try { r = await api("/api/repertoire/next"); } catch (e) { toast(e.message); return; }
  if (!r.line) {
    ex.current = null;
    ex.board.set({ fen: START_FEN, interactive: false });
    $("ex-title").textContent = "Repertório";
    $("ex-prompt").textContent = "Monte seu repertório: busque uma abertura na lista ao lado, escolha a cor e adicione. Depois o app joga as respostas do adversário e cobra os seus lances.";
    setStatus($("ex-result"), "");
    return;
  }
  opStart({ ...r.line, kind: "line", id: "line-" + r.line.id, lineId: r.line.id });
}

async function opStart(item) {
  ex.current = item; ex.done = false; ex.busy = false; ex.hint = false;
  ex.op = { ply: 0, first: true, ok: 0 };
  const token = ex.startToken = (ex.startToken || 0) + 1;
  $("ex-coach").hidden = true;
  $("ex-solution").textContent = "💡 Dica";
  $("ex-next").classList.remove("primary");
  setStatus($("ex-result"), "");
  renderExList();
  const side = item.color === "white" ? "Brancas" : "Pretas";
  $("ex-title").textContent = `Repertório · ${item.name}`;
  $("ex-prompt").replaceChildren(el("b", {}, `Você joga de ${side}. Jogue a sua linha.`),
    el("span", { class: "muted" }, item.practice || !item.due ? " Treino livre: nenhum lance vencido nesta linha."
      : ` ${item.due} lance(s) para revisar.`));
  ex.board.set({ fen: START_FEN, interactive: false, flipped: item.color === "black" });
  await opAdvance(token);
}

/** Joga os lances do adversário até a vez do jogador (ou o fim da linha). */
async function opAdvance(token) {
  const it = ex.current;
  const userPlies = new Set(it.user_plies);
  const lastUser = Math.max(...it.user_plies);
  // inclui os lances finais do adversário, para a linha terminar na posição salva
  while (ex.op.ply < it.moves_uci.length && !userPlies.has(ex.op.ply)) {
    await sleep(ex.op.ply ? 450 : 250);
    if (token !== ex.startToken) return;
    const { capture } = ex.board.applyMoveVisual(it.moves_uci[ex.op.ply]);
    capture ? Sound.capture() : Sound.move();
    ex.op.ply++;
  }
  if (ex.op.ply > lastUser) return opFinish();
  let st;
  try { st = await api("/api/play/state", { start_fen: START_FEN, moves: it.moves_uci.slice(0, ex.op.ply) }); } catch (e) { toast(e.message); return; }
  if (token !== ex.startToken) return;
  ex.board.set({ fen: st.fen, legal: st.legal_moves, interactive: true, flipped: it.color === "black",
    lastMove: ex.op.ply ? it.moves_uci[ex.op.ply - 1] : null, check: st.is_check });
}

async function opMove(item, uci, prev) {
  const r = await api(`/api/repertoire/lines/${item.lineId}/answer`,
    { ply: ex.op.ply, move: uci, first_try: ex.op.first, hint_used: ex.hint });
  if (!r.correct) {
    ex.op.first = false;
    Sound.bad(); exFlash(false);
    setStatus($("ex-result"), `✘ ${r.played_san} não é o seu repertório. Aqui você joga ${r.expected.san}.`, "error");
    await sleep(450);
    const e = r.expected.uci;
    ex.board.set({ ...prev, interactive: true, flipped: ex.board.flipped, marks: { [e.slice(0, 2)]: "hint", [e.slice(2, 4)]: "hint" } });
    return;
  }
  if (ex.op.first && !ex.hint) ex.op.ok++;
  setStatus($("ex-result"), `✔ ${r.expected.san}` + (r.next ? ` · próxima revisão deste lance: ${r.next}` : ""), "ok");
  ex.op.ply++; ex.op.first = true; ex.hint = false;
  await opAdvance(ex.startToken);
}

function opHint(item) {
  if (ex.done || ex.busy) return;
  ex.hint = true;
  const e = item.moves_uci[ex.op.ply];
  ex.board.set({ fen: ex.board.fen, legal: ex.board.legal, interactive: true, flipped: ex.board.flipped, check: ex.board.check,
    lastMove: ex.board.lastMove, marks: { [e.slice(0, 2)]: "hint", [e.slice(2, 4)]: "hint" } });
  setStatus($("ex-result"), "💡 Mova a peça destacada para a casa destacada (este lance volta logo para revisão).");
}

async function opFinish() {
  const it = ex.current;
  ex.done = true;
  ex.board.set({ fen: ex.board.fen, legal: [], interactive: false, flipped: ex.board.flipped, lastMove: ex.board.lastMove, check: ex.board.check });
  const n = it.user_plies.length;
  setStatus($("ex-result"), `✔ Linha concluída: ${ex.op.ok}/${n} lance(s) de primeira.`, ex.op.ok === n ? "ok" : "");
  ex.op.ok === n ? Sound.good() : Sound.move();
  $("ex-next").classList.add("primary");
  activity.add({ type: "opening", ok: ex.op.ok === n, text: `Repertório: ${it.name} (${ex.op.ok}/${n})` });
  await loadRepertoire();
  renderExList(); renderExStats();
}

// ------------------------------------------------- finais (currículo) ----

/** Drills na ordem do currículo: unidade por unidade, chave → variação → aplicação. */
function endgameItems() {
  const byId = Object.fromEntries(ex.data.drills.map((d) => [d.id, d]));
  return (ex.data.endgame_units || []).flatMap((u) => u.drills.filter((id) => byId[id])
    .map((id, i) => ({ kind: "drill", ...byId[id], unitData: u, step: i })));
}

/** A etapa só abre depois da anterior da mesma unidade. */
function drillLockedBy(it) {
  if (it.kind !== "drill" || !it.unitData || it.step === 0) return null;
  const prev = it.unitData.drills[it.step - 1];
  return exResult(prev) ? null : prev;
}

function unitProgress(u) {
  return u.drills.filter((id) => exResult(id)).length;
}

function dueText(c) {
  if (c.suspended) return "ponto cego";
  if (c.in_queue) return c.is_new ? "novo" : "hoje";
  if (c.due_now) return c.is_new ? "novo (amanhã)" : "vencido";
  const s = (new Date(c.due) - Date.now()) / 1000;
  if (s < 3600) return `em ${Math.max(1, Math.round(s / 60))} min`;
  if (s < 86400) return `em ${Math.round(s / 3600)} h`;
  const d = Math.round(s / 86400);
  return d === 1 ? "amanhã" : `em ${d} dias`;
}

function cardTitle(c) {
  return c.source === "puzzle" ? `Puzzle ${c.puzzle_id} · ${(c.themes || []).join(", ")}`
    : `${c.played_san} (lance ${c.move_number ?? "?"})${c.label ? " · " + LABELS_PT[c.label] : ""}`;
}

function exResult(id) { return store.get("results", {})[id]; }

function renderExList() {
  const items = exItems();
  const list = $("ex-list");
  if (!items.length) {
    if (ex.sub === "lessons" && ex.lesson) {
      list.replaceChildren(lessonHead(), el("p", { class: "muted" }, "Ainda não há puzzles deste tema na sua base de puzzles."));
      return;
    }
    if (ex.sub === "ccat") {
      list.replaceChildren(el("p", { class: "muted" }, "Suas respostas aparecem aqui."));
      return;
    }
    list.replaceChildren(el("p", { class: "muted" }, ex.sub === "openings"
      ? "Nenhuma linha ainda. Busque uma abertura acima (ou digite uma linha própria) e adicione ao seu repertório."
      : ex.sub === "review"
      ? "Nenhum card ainda. Analise uma partida: seus erros, capivaradas e oportunidades perdidas viram cards de revisão aqui. Puzzles que você errar de primeira também entram."
      : "Nenhum exercício nesta trilha."));
    return;
  }
  const rows = [];
  if (ex.sub === "lessons" && ex.lesson) rows.push(lessonHead());
  for (const it of items) {
    if (it.kind === "drill" && it.unitData && it.step === 0) {
      const u = it.unitData;
      rows.push(el("div", { class: "unit-head" }, el("b", {}, u.title),
        el("span", { class: "muted" }, ` Trilha${u.tracks[0] === u.tracks[1] ? "" : "s"} ${u.tracks[0]}${u.tracks[0] === u.tracks[1] ? "" : "–" + u.tracks[1]}`),
        el("span", { class: "due" }, `${unitProgress(u)}/${u.drills.length}`)));
    }
    rows.push(it);
  }
  list.replaceChildren(...rows.map((it) => {
    if (it instanceof Node) return it;
    if (it.kind === "ccat-hist") {
      return el("div", { class: "exitem" }, el("span", { class: it.correct ? "ok" : "warn" }, it.correct ? "✔" : "✘"),
        el("span", {}, it.label));
    }
    if (it.kind === "lesson") {
      const pr = it.progress;
      const icon = pr && pr.completed_at ? "✔" : it.recommended ? "★" : "○";
      return el("div", { class: "exitem" + (ex.lesson && ex.lesson.id === it.lessonId ? " cur" : ""), onclick: () => exStart(it),
        title: it.summary },
        el("span", { class: icon === "★" ? "star" : icon === "✔" ? "ok" : "muted" }, icon), el("span", {}, it.title),
        el("span", { class: "due" + (it.recommended ? " now" : "") }, pr && pr.total ? `${pr.done}/${pr.total}` : it.recommended ? "recomendada" : ""));
    }
    if (it.kind === "line") {
      const del = el("button", { class: "del", title: "Remover do repertório", onclick: (e) => { e.stopPropagation(); opDelete(it); } }, "✕");
      return el("div", { class: "exitem" + (ex.current && ex.current.id === it.id ? " cur" : ""), onclick: () => exStart(it) },
        el("span", {}, it.color === "white" ? "♔" : "♚"), el("span", {}, it.name),
        el("span", { class: "due" + (it.due ? " now" : "") }, it.due ? `${it.due} p/ revisar` : `${it.nodes} lance(s)`), del);
    }
    if (it.kind === "drill" && it.unitData) {
      const r = exResult(it.id);
      const locked = drillLockedBy(it);
      const icon = r ? "✔" : locked ? "🔒" : "○";
      return el("div", { class: "exitem" + (locked ? " locked" : "") + (ex.current && ex.current.id === it.id ? " cur" : ""),
        onclick: () => exStart(it) },
        el("span", { class: r ? "ok" : "muted" }, icon), el("span", {}, `${it.stage_text}: ${it.title}`));
    }
    if (it.kind === "card") {
      const icon = it.suspended ? "⛔" : it.in_queue ? "●" : "○";
      return el("div", { class: "exitem" + (it.suspended ? " susp" : "") + (ex.current && ex.current.id === it.id ? " cur" : ""), onclick: () => exStart(it) },
        el("span", { class: it.in_queue ? "ok" : "muted" }, icon), el("span", {}, cardTitle(it)),
        el("span", { class: "due" + (it.in_queue ? " now" : "") }, dueText(it)));
    }
    const r = exResult(it.id);
    // Na prática das lições, a tentativa registrada no servidor também conta.
    const icon = r ? (r.first ? "✔" : "✱") : it.attempt === "loss" ? "✘" : it.attempt === "win" ? "✔" : "○";
    const label = it.kind === "puzzle" ? (hideThemes(it) ? `${it.id} · ?` : `${it.id} · ${it.themes.join(", ")}`) + (exSuggestMode() && it.rating ? ` · ${it.rating}` : "")
      : it.kind === "drill" ? `${it.id} · T${it.track} · ${it.title}` : `${it.san_played} (lance ${it.move_number}) · ${LABELS_PT[it.label]}`;
    return el("div", { class: "exitem" + (ex.current && ex.current.id === it.id ? " cur" : ""), onclick: () => exStart(it) },
      el("span", { class: r ? (r.first ? "ok" : "warn") : it.attempt ? (it.attempt === "win" ? "ok" : "warn") : "muted" }, icon), el("span", {}, label));
  }));
  const cur = list.querySelector(".cur");
  if (cur) cur.scrollIntoView({ block: "nearest" });
}

function renderExStats() {
  if (ex.sub === "review") {
    const st = ex.stats;
    const total = st ? st.in_queue + st.done_today : 0;
    $("ex-progress").style.width = total ? (100 * st.done_today / total) + "%" : "0";
    $("ex-stats").textContent = st ? `${st.in_queue} na fila hoje · ${st.done_today} feito(s) hoje · ${st.total_cards} card(s)`
      + (st.retention_30d != null ? ` · retenção (30 dias) ${st.retention_30d}%` : "")
      + (st.suspended ? ` · ${st.suspended} ponto(s) cego(s)` : "") : "";
    $("ex-streak").hidden = true;
    return;
  }
  if (ex.sub === "ccat") {
    $("ex-streak").hidden = true;
    const st = ex.ccat.stats && ex.ccat.stats[ccatMode()];
    $("ex-progress").style.width = st && st.recent_accuracy != null ? st.recent_accuracy + "%" : "0";
    if (!st || !st.answered) { $("ex-stats").textContent = ""; return; }
    let txt = `${st.correct}/${st.answered} certas · últimas 20: ${st.recent_accuracy}%`;
    if (ccatMode() === "blunder") {
      txt += ` · deixou passar ${st.missed} · alarmes falsos ${st.false_alarms}`;
      if (st.refutations_tried) txt += ` · refutações achadas ${st.refutations_found}/${st.refutations_tried}`;
    }
    $("ex-stats").textContent = txt;
    return;
  }
  if (ex.sub === "lessons") {
    $("ex-streak").hidden = true;
    if (ex.lesson && ex.lsMode === "practice") {
      const pr = ex.lesson.progress;
      $("ex-progress").style.width = pr && pr.total ? (100 * pr.done / pr.total) + "%" : "0";
      $("ex-stats").textContent = pr && pr.total ? `Prática: ${pr.done}/${pr.total} feitos · ${pr.wins} de primeira` : "";
      return;
    }
    const all = ex.lessons || [];
    const done = all.filter((l) => l.progress && l.progress.completed_at).length;
    $("ex-progress").style.width = all.length ? (100 * done / all.length) + "%" : "0";
    $("ex-stats").textContent = all.length ? `${done}/${all.length} lições concluídas` : "";
    return;
  }
  if (ex.sub === "openings") {
    const st = ex.rep && ex.rep.stats;
    const side = (c, n) => `${n}: ${st[c].lines} linha(s), ${st[c].nodes} lance(s), ${st[c].due} p/ revisar`;
    $("ex-progress").style.width = "0";
    $("ex-stats").textContent = st ? `${side("white", "Brancas")} · ${side("black", "Pretas")}` : "";
    $("ex-streak").hidden = true;
    return;
  }
  if (exSuggestMode() && ex.suggest) {
    const n = ex.suggest.available;
    const what = ex.filter ? ex.filter.label : "perto do seu rating";
    $("ex-progress").style.width = "0";
    $("ex-stats").textContent = `${n} puzzle(s) novo(s) (${what})`
      + (ex.rating ? ` · ${ex.rating.games} feito(s) · rating ${ex.rating.rating} ±${ex.rating.rd}` : "");
    const streak = store.get("streak", 0);
    $("ex-streak").hidden = streak < 2;
    $("ex-streak").textContent = `🔥 ${streak} seguidos`;
    return;
  }
  const items = exItems();
  const results = store.get("results", {});
  const solved = items.filter((i) => results[i.id]).length;
  const first = items.filter((i) => results[i.id] && results[i.id].first).length;
  $("ex-progress").style.width = items.length ? (100 * solved / items.length) + "%" : "0";
  const what = ex.sub === "tactics" ? (ex.filter ? `${ex.filter.label}, todos já tentados` : `Trilha ${$("ex-track").value}`) : "etapas do currículo de finais";
  $("ex-stats").textContent = items.length
    ? `${solved}/${items.length} resolvidos (${what})` + (solved ? ` · ${Math.round(100 * first / solved)}% de primeira` : "")
    : "";
  const streak = store.get("streak", 0);
  $("ex-streak").hidden = streak < 2;
  $("ex-streak").textContent = `🔥 ${streak} seguidos`;
}

function tacticsAccuracy(track) {
  if (!ex.data) return null;
  const ids = new Set(ex.data.puzzles.filter((p) => p.track === track).map((p) => p.id));
  const tried = Object.entries(store.get("results", {})).filter(([id]) => ids.has(id));
  return tried.length ? Math.round(100 * tried.filter(([, r]) => r.first).length / tried.length) : null;
}

function exSave(item, first) {
  const results = store.get("results", {});
  if (!results[item.id]) results[item.id] = { first };
  store.set("results", results);
  if (item.kind === "puzzle") store.set("streak", first ? store.get("streak", 0) + 1 : 0);
  const name = item.kind === "puzzle" ? `Tática ${item.id}` : `Final: ${item.title}`;
  activity.add({ type: item.kind, ok: first, text: `${name} ${first ? "✔ de primeira" : "✔ resolvido"}` });
  renderExStats();
  renderExList();
}

async function exNext() {
  if (ex.sub === "openings") return opNext();
  if (ex.sub === "lessons") return lsNext();
  if (ex.sub === "ccat") return ccatNext();
  if (exSuggestMode() && (!ex.suggest || ex.suggest.stale)) {
    await refreshSuggest();
    ex.current = null;
    renderExStats();
  }
  if (exSuggestMode() && ex.suggest && ex.suggest.puzzles.length) {
    // O mais perto do rating atual primeiro.
    const target = ex.rating ? ex.rating.rating : rating();
    const next = ex.suggest.puzzles.filter((p) => !ex.current || p.id !== ex.current.id)
      .sort((a, b) => Math.abs(a.rating - target) - Math.abs(b.rating - target))[0];
    if (next) { exStart({ kind: "puzzle", ...next }); return; }
  }
  const items = exItems();
  if (ex.sub === "drills" && items.length) {
    // Próxima etapa liberada e não concluída; primeiro as unidades da sua trilha (ou abaixo).
    const open = items.filter((i) => !exResult(i.id) && !drillLockedBy(i) && (!ex.current || i.id !== ex.current.id));
    const cur = currentTrackId();
    const next = open.find((i) => i.unitData.tracks[0] <= cur) || open[0];
    if (next) { exStart(next); return; }
  }
  if (ex.sub === "review") {
    const queue = items.filter((c) => c.in_queue);
    if (!queue.length) {
      ex.current = null;
      ex.board.set({ fen: EMPTY_FEN });
      $("ex-coach").hidden = true;
      $("ex-title").textContent = "Revisão";
      const st = ex.stats;
      const next = st && st.next_due ? ` Próximo card: ${dueText({ due: st.next_due })}.` : "";
      $("ex-prompt").textContent = items.length ? "✔ Revisão de hoje concluída." + next
        : "Analise uma partida para criar seus primeiros cards.";
      setStatus($("ex-result"), "");
      return;
    }
    const idx = ex.current ? queue.findIndex((c) => c.id === ex.current.id) : -1;
    exStart(queue[(idx + 1) % queue.length]);
    return;
  }
  if (!items.length) {
    ex.current = null;
    ex.board.set({ fen: EMPTY_FEN });
    $("ex-title").textContent = "";
    $("ex-prompt").textContent = "";
    setStatus($("ex-result"), "");
    return;
  }
  const idx = ex.current ? items.findIndex((i) => i.id === ex.current.id) : -1;
  const rest = [...items.slice(idx + 1), ...items.slice(0, idx + 1)];
  exStart(rest.find((i) => !exResult(i.id)) || rest[0]);
}

function exFlash(ok) {
  const b = $("ex-board");
  b.classList.remove("flash-ok", "flash-bad");
  void b.offsetWidth;
  b.classList.add(ok ? "flash-ok" : "flash-bad");
}

async function exStart(item) {
  const lockedBy = drillLockedBy(item);
  if (lockedBy) {
    const prev = ex.data.drills.find((d) => d.id === lockedBy);
    toast(`Conclua antes: ${prev ? prev.title : lockedBy}.`, "info");
    return;
  }
  if (item.kind === "line") return opStart(item);
  if (item.kind === "lesson") return lsOpen(item.lessonId);
  if (item.kind === "ccat") return ccatShow(item);
  $("ex-next").textContent = "Próximo ▶";
  ex.current = item; ex.step = 0; ex.failed = false; ex.done = false; ex.drillMoves = []; ex.busy = false;
  ex.fen = item.fen;
  ex.reviewMoves = []; ex.hint = false; ex.hintStage = 0; ex.t0 = Date.now();
  $("ex-solution").textContent = "💡 Dica";
  $("ex-coach").hidden = true;
  setStatus($("ex-result"), "");
  $("ex-next").classList.remove("primary");
  renderExList();
  const token = ex.startToken = (ex.startToken || 0) + 1;
  let st;
  try { st = await api("/api/play/state", { start_fen: ex.fen, moves: [] }); } catch (e) { toast(e.message); return; }
  if (token !== ex.startToken) return; // outro exercício foi aberto enquanto carregava
  const userWhite = st.turn === "white";
  ex.board.set({ fen: st.fen, legal: st.legal_moves, lastMove: item.last_move || null, flipped: !userWhite, interactive: true, check: st.is_check });
  const side = userWhite ? "Brancas" : "Pretas";
  if (item.kind === "puzzle") {
    $("ex-title").textContent = hideThemes(item) ? `Puzzle · ${item.rating}` : item.themes.join(" · ");
    // Com os temas escondidos, o número de lances também denunciaria a tática.
    $("ex-prompt").replaceChildren(el("b", {}, puzzleGoal(item, side, hideThemes(item))),
      hideThemes(item) ? "" : el("span", { class: "muted" }, ` ${item.user_moves} lance${item.user_moves > 1 ? "s" : ""} seu${item.user_moves > 1 ? "s" : ""}.`));
  } else if (item.kind === "drill") {
    $("ex-title").textContent = item.unitData ? `${item.unitData.title} · ${item.stage_text}` : item.title;
    $("ex-prompt").replaceChildren(el("b", {}, `${item.title}. Você joga de ${side}. ${item.goal_text}`));
    if (item.unitData && item.stage === "key" && item.step === 0) {
      $("ex-prompt").append(el("span", { class: "lesson" }, "📘 " + item.unitData.lesson));
    }
  } else {
    const n = item.user_moves;
    const cont = n > 1 ? ` Depois, continue a linha: ${n} lances seus.` : "";
    const free = item.due_now ? "" : " (Treino livre: este card não está vencido e não conta na revisão.)";
    if (item.source === "puzzle") {
      $("ex-title").textContent = `Revisão · puzzle ${item.puzzle_id}`;
      $("ex-prompt").replaceChildren(el("b", {}, puzzleGoal(item, side)),
        el("span", { class: "muted" }, ` Você errou este puzzle antes.${cont}${free}`));
    } else {
      $("ex-title").textContent = `Revisão · da sua partida` + (item.move_number ? ` (lance ${item.move_number})` : "");
      $("ex-prompt").replaceChildren(el("b", {}, `${side} jogam. Encontre um lance melhor.`),
        el("span", { class: "muted" }, ` Na partida você jogou ${item.played_san}` + (item.label ? ` (${LABELS_PT[item.label]})` : "") + `.${cont}${free}`));
    }
    if (item.tags) $("ex-prompt").append(tagChips(item.tags));
    if (item.suspended) setStatus($("ex-result"), "⛔ Ponto cego: você errou este card muitas vezes e ele saiu da fila. ", "error");
    if (item.suspended) $("ex-result").append(el("button", { class: "small-btn", onclick: () => cardUnsuspend(item) }, "Reativar"));
  }
}

async function exUserMove(uci) {
  const item = ex.current;
  if (!item || ex.done || ex.busy) return;
  ex.busy = true;
  const prev = { fen: ex.board.fen, legal: ex.board.legal, lastMove: ex.board.lastMove, check: ex.board.check };
  const { capture } = ex.board.applyMoveVisual(uci);
  capture ? Sound.capture() : Sound.move();
  try {
    if (item.kind === "puzzle") await exPuzzleMove(item, uci, prev);
    else if (item.kind === "drill") await exDrillMove(item, uci);
    else if (item.kind === "line") await opMove(item, uci, prev);
    else if (item.kind === "example") await lsMove(item, uci, prev);
    else if (item.kind === "ccat") await ccatRefute(item, uci);
    else await exCardMove(item, uci, prev);
  } catch (e) {
    toast(e.message);
    ex.board.set({ ...prev, interactive: true, flipped: ex.board.flipped });
  } finally {
    ex.busy = false;
  }
}

/**
 * Temas escondidos até resolver: no "Para você" (táticas e posições sem tática
 * misturadas, como numa partida) e sempre nos puzzles sem tática.
 */
function hideThemes(item) {
  if (item.kind !== "puzzle" || exResult(item.id) || (ex.current && ex.current.id === item.id && ex.done)) return false;
  return item.type === "quiet" || (ex.sub === "tactics" && !ex.filter && $("ex-track").value === AUTO);
}

function puzzleGoal(item, side, neutral = false) {
  if (item.mate_in) return `${side} jogam e dão mate em ${item.mate_in}.`;
  if (neutral || item.goal === "quiet") return `${side} jogam. Encontre um bom lance.`;
  if (item.goal === "equality") return `${side} jogam e salvam a posição.`;
  if (item.goal === "advantage") return `${side} jogam e ganham vantagem.`;
  return `${side} jogam e ganham material.`;
}

function sanLine(sans) { return sans.join(" "); }

/** Puzzle sem tática: por que o lance não serve (sem entregar a resposta). */
function quietWrongText(fb) {
  if (fb.verdict === "imprecise") {
    return `✘ ${fb.san} é impreciso: perde ${fb.drop}% de chance de vitória. Há um lance melhor. Tente de novo.`;
  }
  const line = fb.line_san.length > 1 ? ` Veja: ${sanLine(fb.line_san)}.` : "";
  const tip = fb.forcing ? " Não há tática aqui: procure um lance tranquilo que melhore sua posição." : "";
  return `✘ ${fb.san} perde ${fb.drop}% de chance de vitória.${line}${tip}`;
}

function quietRightText(fb) {
  const parts = [fb.best_san === fb.san ? `Não havia tática: ${fb.san} era o melhor lance.`
    : `Não havia tática. O melhor era ${fb.best_san}; o seu também serve.`];
  const others = fb.good_san.filter((x) => x !== fb.best_san);
  if (others.length) parts.push(`Também serviam: ${others.join(", ")}.`);
  if (fb.game_san && fb.game_san !== fb.san) {
    parts.push(`Na partida original jogaram ${fb.game_san}?, que perde ${fb.game_drop}% de chance`
      + (fb.game_line_san.length > 1 ? `: ${sanLine(fb.game_line_san)}.` : "."));
  }
  return parts.join(" ");
}

/** Puzzle errado na primeira tentativa vira card de revisão. */
function markPuzzleMissed(item) {
  if (ex.failed || exResult(item.id)) return;
  api(`/api/review/cards/puzzle/${item.id}`, {})
    .then((r) => { if (r.created) toast("Puzzle adicionado à sua Revisão.", "info"); })
    .catch(() => {});
}

async function exPuzzleMove(item, uci, prev) {
  const r = await api(`/api/exercises/puzzle/${item.id}/check`, { step: ex.step, move: uci });
  onRatingUpdate(r.rating);
  if (!r.correct) {
    markPuzzleMissed(item);
    ex.failed = true;
    Sound.bad(); exFlash(false);
    setStatus($("ex-result"), r.feedback ? quietWrongText(r.feedback) : "✘ Não é esse. Tente de novo (ou peça uma dica).", "error");
    store.set("streak", 0); renderExStats();
    await sleep(450);
    ex.board.set({ ...prev, interactive: true, flipped: ex.board.flipped });
    return;
  }
  ex.step = r.next_step;
  if (r.reply) {
    setStatus($("ex-result"), "✔ Boa! Aguarde a resposta...", "ok");
    await sleep(450);
    moveSound(null, false);
  }
  if (r.done) {
    ex.done = true;
    ex.board.set({ fen: r.fen, legal: [], interactive: false, flipped: ex.board.flipped, lastMove: r.reply || uci, check: r.is_check });
    setStatus($("ex-result"), ex.failed ? "✔ Resolvido (com erro antes)." : "✔ Correto! Resolvido de primeira.", "ok");
    if (r.feedback) $("ex-result").append(el("div", { class: "quiet-fb" }, quietRightText(r.feedback)));
    $("ex-title").textContent = item.themes.join(" · ");
    Sound.good(); exFlash(true);
    exSave(item, !ex.failed);
    $("ex-next").classList.add("primary");
  } else {
    setStatus($("ex-result"), "✔ Boa! Continue...", "ok");
    ex.board.set({ fen: r.fen, legal: r.legal_moves, interactive: true, flipped: ex.board.flipped, lastMove: r.reply, check: r.is_check });
  }
}

async function exDrillMove(item, uci) {
  setStatus($("ex-result"), "Engine respondendo...");
  const t0 = Date.now();
  const r = await api(`/api/exercises/drill/${item.id}/move`, { moves: ex.drillMoves, move: uci });
  ex.drillMoves.push(r.user_move.uci);
  if (r.engine_move) {
    ex.drillMoves.push(r.engine_move.uci);
    await sleep(Math.max(0, 350 - (Date.now() - t0)));
    moveSound(r.engine_move.san);
  }
  const s = r.status;
  const live = s.state === "playing";
  ex.board.set({ fen: r.state.fen, legal: r.state.legal_moves, interactive: live, flipped: ex.board.flipped,
    lastMove: r.engine_move ? r.engine_move.uci : uci, check: r.state.is_check });
  if (live) setStatus($("ex-result"), `Lance ${s.user_moves} de ${item.max_moves}.`);
  else {
    ex.done = true;
    const ok = s.state === "success";
    setStatus($("ex-result"), (ok ? "✔ " : "✘ ") + s.message, ok ? "ok" : "error");
    ok ? Sound.good() : Sound.bad();
    exFlash(ok);
    if (ok) exSave(item, true);
    $("ex-next").classList.add("primary");
  }
}

async function exCardMove(item, uci, prev) {
  setStatus($("ex-result"), "Conferindo...");
  const t0 = Date.now();
  const r = await api(`/api/review/${item.id}/move`, {
    moves: ex.reviewMoves, move: uci, hint_used: ex.hint, elapsed_ms: Date.now() - ex.t0,
  });
  if (!r.correct) {
    Sound.bad(); exFlash(false);
    await sleep(350);
    ex.board.set({ ...prev, interactive: false, flipped: ex.board.flipped,
      marks: { [r.solution.uci.slice(0, 2)]: "hint", [r.solution.uci.slice(2, 4)]: "hint" } });
    await cardFinish(item, r);
    return;
  }
  ex.reviewMoves.push(r.user_move.uci);
  if (r.reply) {
    ex.reviewMoves.push(r.reply.uci);
    await sleep(Math.max(0, 400 - (Date.now() - t0)));
    moveSound(r.reply.san);
  }
  ex.board.set({ fen: r.state.fen, legal: r.done ? [] : r.state.legal_moves, interactive: !r.done, flipped: ex.board.flipped,
    lastMove: r.reply ? r.reply.uci : uci, check: r.state.is_check });
  if (r.done) await cardFinish(item, r);
  else {
    ex.hintStage = 0; $("ex-solution").textContent = "💡 Dica";
    const made = ex.reviewMoves.length / 2;
    setStatus($("ex-result"), `✔ Certo! Agora continue a linha (lance ${made + 1} de ${item.user_moves}).`, "ok");
  }
}

const OUTCOME_TEXT = {
  pass: "✔ Correto! Você encontrou o lance e a continuação.",
  partial: "◐ Você achou a ideia, mas errou a continuação.",
  fail: "✘ Não é esse lance.",
  gave_up: "🏳 Solução mostrada.",
};
const RATING_PT = { Again: "de novo", Hard: "difícil", Good: "bom", Easy: "fácil" };

async function cardFinish(item, r) {
  ex.done = true;
  ex.board.set({ fen: ex.board.fen, legal: [], interactive: false, flipped: ex.board.flipped,
    lastMove: ex.board.lastMove, check: ex.board.check, marks: ex.board.marks });
  const ok = r.outcome === "pass";
  if (ok) { Sound.good(); exFlash(true); }
  const sol = r.solution ? ` O certo era ${r.solution.san}.` : "";
  const rv = r.review;
  const sched = rv.recorded ? ` Nota: ${RATING_PT[rv.rating_name]} · volta ${rv.interval === "1 dia" ? "amanhã" : "em " + rv.interval}.`
    : " (Treino livre: não registrado.)";
  const leech = rv.recorded && rv.suspended ? " ⛔ Card suspenso: virou ponto cego." : "";
  setStatus($("ex-result"), OUTCOME_TEXT[r.outcome] + sol + sched + leech, ok ? "ok" : "error");
  if (rv.recorded) activity.add({ type: "review", ok, text: `Revisão: ${cardTitle(item)} ${ok ? "✔" : "✘"}` });
  $("ex-next").classList.add("primary");
  cardReveal(item, r.reveal);
  await loadCards();
  renderExList(); renderExStats();
}

/** Depois da revisão: Coach (cards de erro) e a linha da solução no tabuleiro. */
async function cardReveal(item, rv) {
  const box = $("ex-coach");
  const onLine = (ln, idx) => {
    const cur = idx ? ln.moves[idx - 1] : null;
    ex.board.set({ fen: cur ? cur.fen : ln.start_fen, lastMove: cur ? cur.uci : null, flipped: ex.board.flipped,
      interactive: false, legal: [], check: cur ? /[+#]/.test(cur.san) : false });
  };
  let line = null;
  try {
    const r = await api("/api/line", { fen: item.fen, moves: rv.solution_uci });
    line = { title: "Solução completa", start_fen: item.fen, moves: r.moves };
  } catch { /* sem linha */ }
  if (item.source === "mistake" && rv.played_san) {
    let m = {
      fen_before: item.fen, san: rv.played_san, classification: { label: rv.label || "Mistake" },
      eval_before: rv.eval_before, eval_after: rv.eval_after, best_engine_move: rv.best_san, pv_line: rv.pv_san || [],
    };
    if (m.eval_before == null || m.eval_after == null) {
      // Cards migrados do navegador não guardaram as avaliações: calcula agora.
      try {
        const a = await api("/api/analyze-move", { fen: item.fen, move: rv.played_san, depth: 14 });
        m = { ...m, eval_before: a.eval_before, eval_after: a.eval_after, classification: a.classification,
          best_engine_move: m.best_engine_move || a.best_engine_move };
      } catch { m = { ...m, eval_before: 0, eval_after: 0 }; }
    }
    await askCoach(box, m, onLine);
    if (line) box.append(...coachLines([line], onLine));
  } else if (line) {
    box.hidden = false;
    box.replaceChildren(el("h3", {}, "Solução"), ...coachLines([line], onLine));
  }
}

async function cardUnsuspend(item) {
  try {
    await api(`/api/review/${item.id}/unsuspend`, {});
    await loadCards();
    renderExList(); renderExStats();
    const fresh = ex.cards.find((c) => c.id === item.id);
    if (fresh) exStart({ ...fresh, kind: "card" });
  } catch (e) { toast(e.message); }
}

async function exShowSolution() {
  const item = ex.current;
  if (!item || ex.done || ex.busy) return;
  if (item.kind === "card") return cardHint(item);
  if (item.kind === "line") return opHint(item);
  if (item.kind === "example") return lsReveal(item);
  if (item.kind === "ccat") return item.mode === "threats" ? ccatSubmitThreats() : ccatHint(item);
  if (item.kind === "puzzle") markPuzzleMissed(item);
  ex.failed = true;
  if (item.kind === "puzzle") {
    store.set("streak", 0); renderExStats();
    try {
      const r = await api(`/api/exercises/puzzle/${item.id}/hint`, { step: ex.step, move: "" });
      onRatingUpdate(r.rating);
      ex.board.set({ fen: ex.board.fen, legal: ex.board.legal, interactive: true, flipped: ex.board.flipped, check: ex.board.check,
        lastMove: ex.board.lastMove, marks: { [r.move.slice(0, 2)]: "hint", [r.move.slice(2, 4)]: "hint" } });
      setStatus($("ex-result"), "💡 Mova a peça destacada para a casa destacada.");
    } catch (e) { toast(e.message); }
  } else {
    setStatus($("ex-result"), "💡 " + item.hint);
  }
}

/** 1º clique: mostra a peça a mover (a nota cai para "difícil"). 2º: a solução (nota "de novo"). */
async function cardHint(item) {
  ex.busy = true;
  try {
    if (ex.hintStage === 0) {
      const r = await api(`/api/review/${item.id}/hint`, { moves: ex.reviewMoves });
      ex.hint = true; ex.hintStage = 1;
      ex.board.set({ fen: ex.board.fen, legal: ex.board.legal, interactive: true, flipped: ex.board.flipped, check: ex.board.check,
        lastMove: ex.board.lastMove, marks: { [r.square]: "hint" } });
      setStatus($("ex-result"), "💡 Mova a peça destacada.");
      $("ex-solution").textContent = "🏳 Ver solução";
    } else {
      const r = await api(`/api/review/${item.id}/give-up`, { moves: ex.reviewMoves, hint_used: ex.hint, elapsed_ms: Date.now() - ex.t0 });
      ex.board.set({ fen: ex.board.fen, legal: [], interactive: false, flipped: ex.board.flipped, check: ex.board.check,
        lastMove: ex.board.lastMove, marks: { [r.solution.uci.slice(0, 2)]: "hint", [r.solution.uci.slice(2, 4)]: "hint" } });
      await cardFinish(item, { outcome: "gave_up", solution: r.solution, review: r.review, reveal: r.reveal });
    }
  } catch (e) { toast(e.message); } finally { ex.busy = false; }
}

// ============================================================ ANÁLISE ====

const state = { game: null, ply: 0, curriculum: null, board: null };
const winOf = (cp) => 1 / (1 + Math.pow(10, -cp / 400));

function renderEval(cpWhite) {
  const win = winOf(cpWhite);
  const flip = radio("side") === "black";
  $("evalfill").style.height = ((flip ? 1 - win : win) * 100) + "%";
  $("evalfill").style.top = flip ? "0" : "";
  $("evalfill").style.bottom = flip ? "" : "0";
  const abs = Math.abs(cpWhite);
  $("evaltext").textContent = abs >= 9000 ? "M" + (10000 - abs) : (cpWhite / 100).toFixed(1);
}

function renderChart() {
  const svg = $("evalchart");
  const moves = state.game.moves;
  const W = 600, H = 120, n = moves.length;
  const x = (i) => (n ? (i / n) * W : 0);
  const pts = [[0, H / 2], ...moves.map((m, i) => [x(i + 1), (1 - winOf(m.eval_white_after)) * H])];
  const line = pts.map(([a, b]) => `${a.toFixed(1)},${b.toFixed(1)}`).join(" L");
  const NS = "http://www.w3.org/2000/svg";
  const mk = (tag, attrs) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };
  svg.replaceChildren(
    mk("rect", { x: 0, y: 0, width: W, height: H, fill: "#2a2a2a" }),
    mk("path", { d: `M0,${H} L${line} L${W},${H} Z`, fill: "#e9e9e9" }),
    mk("line", { x1: 0, x2: W, y1: H / 2, y2: H / 2, stroke: "#888", "stroke-dasharray": "4 4", "stroke-width": 1 }),
  );
  const me = radio("side");
  moves.forEach((m, i) => {
    if (m.color !== me || !BAD_LABELS.has(m.classification.label)) return;
    svg.append(mk("circle", { cx: x(i + 1), cy: (1 - winOf(m.eval_white_after)) * H, r: 4.5, fill: COLORS[m.classification.label].replace(/var\((.*)\)/, (_, v) => getComputedStyle(document.body).getPropertyValue(v)), stroke: "#000", "stroke-width": 1 }));
  });
  svg.append(mk("line", { id: "chart-cursor", x1: 0, x2: 0, y1: 0, y2: H, stroke: "var(--accent)", "stroke-width": 2 }));
  updateChartCursor();
}

function updateChartCursor() {
  const c = document.getElementById("chart-cursor");
  if (!c || !state.game) return;
  const xx = state.game.moves.length ? (state.ply / state.game.moves.length) * 600 : 0;
  c.setAttribute("x1", xx); c.setAttribute("x2", xx);
}

function showPly(ply) {
  const moves = state.game.moves;
  state.ply = Math.max(0, Math.min(ply, moves.length));
  document.querySelectorAll(".mv").forEach((n) => n.classList.toggle("cur", +n.dataset.ply === state.ply));
  const cur = document.querySelector(".mv.cur");
  if (cur) cur.scrollIntoView({ block: "nearest" });
  updateChartCursor();
  $("coachbox").hidden = true;
  state.vari = null;
  $("variation").hidden = true;
  const flipped = radio("side") === "black";

  if (state.ply === 0) {
    state.board.set({ fen: moves.length ? moves[0].fen_before : START_FEN, lastMove: null, flipped, check: false });
    anLoadLegal();
    renderEval(0);
    $("moveinfo").replaceChildren(el("p", { class: "muted" }, "Posição inicial. Use ◀ ▶, as setas do teclado ou clique no gráfico."));
    return;
  }
  const m = moves[state.ply - 1];
  state.board.set({ fen: m.fen_after, lastMove: m.uci, flipped, check: /[+#]/.test(m.san) });
  anLoadLegal();
  renderEval(m.eval_white_after);
  const c = m.classification;
  const info = [
    el("div", { class: "feedback-head" }, el("h3", { style: "margin:0" }, `${m.move_number}${m.color === "white" ? "." : "..."} ${m.san}`), badge(c.label), el("span", {}, c.symbol)),
    el("p", { class: "muted small" }, `Win% ${c.win_pct_best}% → ${c.win_pct_played}%  ·  ΔXP ${(c.delta_xp * 100).toFixed(1)}%  ·  CPL ${m.cp_loss}`),
  ];
  if (m.opening) info.push(el("p", { class: "muted" }, "📖 " + m.opening));
  if (m.tags) info.push(tagChips(m.tags));
  if (m.best_engine_move && m.best_engine_move !== m.san && c.label !== "Book")
    info.push(el("p", {}, "Melhor lance: ", el("b", {}, m.best_engine_move), el("span", { class: "muted" }, "  " + m.pv_line.join(" "))));
  if (state.game.turning_point_ply === m.ply) info.push(el("p", { class: "fail" }, "⚠ Ponto de virada da partida."));
  if (c.label !== "Book") info.push(el("button", { onclick: () => askCoach($("coachbox"), m, loadCoachLine) }, "🎓 Explicar com o Coach"));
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
  const me = radio("side");
  const order = ["Brilliant", "Great", "Best", "Excellent", "Good", "Book", "Inaccuracy", "Mistake", "Miss", "Blunder"];
  const table = el("table", {},
    el("tr", {}, el("th", {}, ""), el("th", {}, "Brancas" + (me === "white" ? " (você)" : "")), el("th", {}, "Pretas" + (me === "black" ? " (você)" : ""))),
    el("tr", {}, el("td", {}, "CPL médio"), el("td", {}, String(s.white.acpl)), el("td", {}, String(s.black.acpl))),
    ...order.filter((k) => (s.white.counts[k] || 0) + (s.black.counts[k] || 0) > 0).map((k) => el("tr", {}, el("td", {}, badge(k)),
      el("td", {}, String(s.white.counts[k] || 0)), el("td", {}, String(s.black.counts[k] || 0)))),
  );
  const out = [el("h3", {}, "Resumo"), table];

  try {
    const track = await api(`/api/curriculum/rating/${rating()}`);
    await loadExercises();
    const mine = s[me];
    const prog = await api("/api/progress", {
      track_id: track.id, acpl: mine.acpl, blunders_per_game: mine.blunders, tactics_accuracy: tacticsAccuracy(track.id),
    });
    const names = { acpl: "CPL médio", blunders_per_game: "Capivaradas por partida", tactics_accuracy: "Acerto tático" };
    out.push(el("h3", { class: "mt" }, `Trilha ${track.id}: ${track.title}`), el("p", { class: "muted" }, track.approval_text));
    for (const [k, c] of Object.entries(prog.checks)) {
      const v = c.value == null ? "—" : c.value;
      out.push(el("p", { class: c.ok ? "ok" : "fail" }, `${c.ok ? "✔" : "✘"} ${names[k] || k}: ${v} (meta ${c.target})`));
    }
    out.push(el("p", { class: "muted small" }, "Métrica de uma única partida; a aprovação exige consistência em várias. O painel Início mostra a média das últimas análises."));
  } catch (e) { /* currículo opcional */ }
  $("summary").replaceChildren(...out);
}

// ----- variantes: exploração livre no tabuleiro (não altera a partida) -----

let legalToken = 0;
async function anLoadLegal() {
  const token = ++legalToken;
  const fen = state.board.fen;
  try {
    const r = await api("/api/line", { fen, moves: [] });
    if (token !== legalToken) return;
    state.board.set({ legal: r.state.legal_moves, interactive: !r.state.is_over, lastMove: state.board.lastMove,
      flipped: state.board.flipped, check: state.board.check });
  } catch { /* posição sem lances */ }
}

async function anMove(uci) {
  const fen = state.board.fen;
  const g = state.game;
  // Jogou o próprio lance da partida: apenas avança.
  if (!state.vari && g && state.ply < g.moves.length && g.moves[state.ply].uci === uci) { showPly(state.ply + 1); return; }
  const { capture } = state.board.applyMoveVisual(uci);
  try {
    const r = await api("/api/line", { fen, moves: [uci] });
    const mv = r.moves[0];
    moveSound(mv.san, capture);
    if (!state.vari) state.vari = { title: "Sua variante", startFen: fen, moves: [], idx: 0 };
    state.vari.moves = state.vari.moves.slice(0, state.vari.idx);
    state.vari.moves.push(mv);
    state.vari.idx = state.vari.moves.length;
    showVari();
  } catch (e) {
    toast(e.message);
    state.vari ? showVari() : showPly(state.ply);
  }
}

/** Abre no tabuleiro uma linha citada pelo Coach, parando no lance `idx`. */
function loadCoachLine(line, idx) {
  state.vari = { title: line.title, startFen: line.start_fen, moves: line.moves.slice(), idx };
  showVari();
  if (window.matchMedia("(max-width: 980px)").matches) $("board").scrollIntoView({ behavior: "smooth", block: "center" });
}

let variEvalToken = 0;
function showVari() {
  const v = state.vari;
  v.idx = Math.max(0, Math.min(v.idx, v.moves.length));
  const cur = v.idx ? v.moves[v.idx - 1] : null;
  state.board.set({ fen: cur ? cur.fen : v.startFen, lastMove: cur ? cur.uci : null, flipped: radio("side") === "black",
    check: cur ? /[+#]/.test(cur.san) : false, interactive: false });
  anLoadLegal();
  const box = $("variation");
  box.hidden = false;
  const evalP = el("p", { class: "muted small" }, "Avaliando...");
  box.replaceChildren(
    el("div", { class: "vari-head" }, el("h3", {}, "🔀 " + v.title),
      el("button", { class: "small-btn", onclick: () => showPly(state.ply) }, "✕ Voltar à partida")),
    el("p", { class: "muted small" }, "Linha secundária só para estudo: a partida não muda. Mova as peças para continuar explorando."),
    el("div", { class: "chips" }, ...lineChips(v.startFen, v.moves, v.idx - 1, (i) => { v.idx = i + 1; showVari(); })),
    el("div", { class: "vari-nav" },
      el("button", { onclick: () => { v.idx = 0; showVari(); } }, "⏮"),
      el("button", { onclick: () => { v.idx--; showVari(); } }, "◀"),
      el("button", { onclick: () => { v.idx++; showVari(); } }, "▶"),
      el("button", { onclick: () => { v.idx = v.moves.length; showVari(); } }, "⏭")),
    evalP,
  );
  const token = ++variEvalToken;
  api("/api/evaluate", { fen: state.board.fen, depth: 12 }).then((r) => {
    if (token !== variEvalToken) return;
    const white = r.pov === "white" ? r.eval_cp : -r.eval_cp;
    renderEval(white);
    const abs = Math.abs(white);
    const txt = abs >= 9000 ? `Mate para as ${white > 0 ? "Brancas" : "Pretas"}` : `${white > 0 ? "+" : ""}${(white / 100).toFixed(1)}`;
    evalP.textContent = `Engine: ${txt}` + (r.best_move ? ` · melhor lance: ${r.best_move}` : "");
  }).catch(() => { evalP.textContent = ""; });
}

async function analyze() {
  const pgn = $("pgn").value.trim();
  if (!pgn) { toast("Cole um PGN primeiro.", "info"); return false; }
  const btn = $("analyze");
  btn.disabled = true;
  setStatus($("status"), "Analisando com o Stockfish... (alguns segundos por lance)");
  try {
    const me = radio("side");
    state.game = await api("/api/analyze-game", { pgn, depth: parseInt($("depth").value, 10) || 14, user_color: me });
    state.pgn = pgn;
    $("result").hidden = false;
    const sm = state.game.summary[me];
    activity.add({ type: "analysis", acpl: sm.acpl, blunders: sm.blunders,
      text: `Análise: CPL ${sm.acpl}, ${sm.blunders} capivarada(s)` });
    const rv = state.game.review || {};
    const saved = rv.already_saved ? " Partida já salva antes: nenhum card novo."
      : ` ${rv.new_cards || 0} card(s) novo(s) na Revisão` + (rv.reinforced ? `; ${rv.reinforced} erro(s) repetido(s) voltaram para a fila.` : ".");
    setStatus($("status"), `${state.game.moves.length} lances analisados.${saved}`, "ok");
    if (rv.new_cards || rv.reinforced) $("status").append(" ", el("button", { class: "small-btn", onclick: openReview }, "Revisar agora"));
    const dev = state.game.repertoire;
    if (dev && dev.deviation) {
      $("status").append(el("div", { class: "small" }, `📖 Você saiu do seu repertório no lance ${dev.move_number}: jogou ${dev.played}, o seu repertório é ${dev.expected}. `,
        el("button", { class: "small-btn", onclick: openOpenings }, "Treinar aberturas")));
    }
    renderMoves();
    renderChart();
    showPly(state.game.turning_point_ply || 0);
    renderSummary();
    $("result").scrollIntoView({ behavior: "smooth", block: "start" });
    return true;
  } catch (e) {
    setStatus($("status"), "Erro: " + e.message, "error");
    return false;
  } finally {
    btn.disabled = false;
  }
}

// ============================================================ TRILHAS ====

async function getCurriculum() {
  if (!state.curriculum) state.curriculum = await api("/api/curriculum");
  return state.curriculum;
}

function currentTrack(tracks) {
  return tracks.find((t) => rating() >= t.min_rating && rating() < t.max_rating)
    || (rating() < tracks[0].min_rating ? tracks[0] : tracks[tracks.length - 1]);
}

async function loadCurriculum() {
  try { await getCurriculum(); } catch (e) { toast(e.message); return; }
  const { tracks, ccat, daily_routine, analysis_method } = state.curriculum;
  const current = currentTrack(tracks);
  const list = (items) => el("ul", {}, items.map((i) => el("li", {}, i)));

  $("tracks-list").replaceChildren(...tracks.map((t) => el("div", { class: "card track" + (t === current ? " current" : "") },
    t === current ? el("span", { class: "here" }, "Você está aqui") : null,
    el("h3", {}, `Trilha ${t.id} · ${t.min_rating}–${t.max_rating}`),
    el("p", {}, el("b", {}, t.title)),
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

// ============================================================= INÍCIO ====

const TIPS = [
  "Antes de cada lance, pergunte: o que o último lance do adversário ameaça?",
  "Peça que não está defendida é peça que pode cair. Confira todas as suas antes de jogar.",
  "Procure xeques, capturas e ameaças — nessa ordem — para você e para o adversário.",
  "Na abertura: centro, desenvolvimento e roque. Não mova a mesma peça duas vezes sem motivo.",
  "Depois de uma derrota, analise primeiro o ponto de virada: o lance em que a avaliação despencou.",
  "Calcule a sequência inteira do exercício antes de tocar na peça.",
  "Em finais de rei e peão, a oposição decide. Treine-a na aba Exercícios › Finais.",
  "Torres pertencem a colunas abertas e à sétima fileira.",
  "Quando estiver ganhando, troque peças — não peões.",
  "Um cavalo na borda vale menos: procure casas centrais e postos avançados.",
  "Use o tempo do relógio nos momentos críticos, não nos lances óbvios.",
  "Se encontrou um lance bom, procure um melhor antes de jogar.",
];

function ago(t) {
  const s = Math.round((Date.now() - t) / 1000);
  if (s < 60) return "agora";
  if (s < 3600) return `há ${Math.round(s / 60)} min`;
  if (s < 86400) return `há ${Math.round(s / 3600)} h`;
  const d = Math.round(s / 86400);
  return d === 1 ? "ontem" : `há ${d} dias`;
}

async function renderHomeReview() {
  let st;
  try { st = await api("/api/review/stats"); } catch { return; }
  const box = $("home-review");
  box.classList.toggle("empty", !st.in_queue);
  $("home-review-n").textContent = st.in_queue;
  $("home-review-sub").textContent = st.in_queue === 1 ? "card na fila" : "cards na fila";
  $("home-review-go").textContent = st.in_queue ? "Começar revisão" : "Ver meus cards";
  const parts = [];
  if (st.due_reviews || st.new_cards) parts.push(`${st.due_reviews} revisão(ões) + ${st.new_cards} novo(s)`);
  if (st.done_today) parts.push(`${st.done_today} feito(s) hoje`);
  if (!st.in_queue && st.total_cards) parts.push("✔ Tudo revisado por hoje");
  if (!st.total_cards) parts.push("Analise uma partida para criar seus primeiros cards");
  if (st.retention_30d != null) parts.push(`retenção ${st.retention_30d}%`);
  $("home-review-foot").textContent = parts.join(" · ");
  try {
    const rp = await api("/api/repertoire");
    const due = rp.stats.white.due + rp.stats.black.due;
    if (due) $("home-review-foot").append(" · ", el("a", { href: "#exercises", onclick: (e) => { e.preventDefault(); openOpenings(); } },
      `${due} lance(s) de abertura para revisar`));
  } catch { /* repertório é opcional na home */ }
}

function weakBars(title, rows) {
  return el("div", {}, el("h4", {}, title), ...(rows.length ? rows.slice(0, 5).map((r) => el("div", { class: "wbar" },
    el("span", {}, r.label), el("span", { class: "pct" }, r.pct + "%"),
    el("div", { class: "track" }, el("div", { style: `width:${r.pct}%` })))) : [el("p", { class: "muted small" }, "—")]));
}

async function renderHomeWeak() {
  let w;
  try { w = await api("/api/weaknesses"); } catch { return; }
  const body = [];
  if (w.untagged) body.push(el("p", { class: "small" }, `${w.untagged} card(s) antigo(s) ainda sem classificação. `,
    el("button", { class: "small-btn", onclick: async (e) => {
      e.target.disabled = true; e.target.textContent = "Classificando...";
      try { await api("/api/review/retag", {}); } catch (err) { toast(err.message); }
      renderHomeWeak();
    } }, "Classificar agora")));
  if (!w.total_errors) {
    body.push(el("p", { class: "muted" }, "Nenhum erro classificado ainda. Analise suas partidas para ver onde você mais erra."));
  } else {
    body.push(el("p", { class: "weak-head" }, w.headline ? w.headline.text
      : `${w.total_errors} erro(s) classificado(s). Com pelo menos 5, o painel aponta uma tendência.`));
    body.push(el("div", { class: "weak-cols" },
      weakBars("Motivo", w.by_motif), weakBars("Tipo", w.by_kind), weakBars("Fase", w.by_phase)));
    const actions = w.recommendations.filter((r) => r.puzzles).map((r) =>
      el("button", { onclick: () => trainMotif(r.label, r.themes) }, `Treinar: ${r.label} (${r.puzzles})`));
    for (const l of w.lessons || []) actions.push(el("button", { onclick: () => openLesson(l.id) }, `📖 Lição: ${l.title}`));
    if (w.ccat_blunder) actions.push(el("button", { onclick: () => openCcat("blunder") }, "🛡 Treinar blunder check"));
    if (w.endgame_drills) actions.push(el("button", { onclick: async () => { switchTab("exercises"); await exSelectSub("drills"); } }, "Treinar finais"));
    if (actions.length) body.push(el("div", { class: "weak-actions" }, ...actions));
  }
  $("home-weak-body").replaceChildren(...body);
}

async function renderHome() {
  renderHomeReview();
  renderHomeWeak();
  let cur;
  try { cur = currentTrack((await getCurriculum()).tracks); } catch (e) { toast(e.message); return; }
  loadExercises().then(renderHomeMetrics.bind(null, cur)).catch(() => {});
  api("/api/puzzles/rating").then((r) => { ex.rating = r; renderHomeMetrics(cur); }).catch(() => {});

  $("home-track-title").textContent = `Trilha ${cur.id} · ${cur.title}`;
  $("home-track-sub").textContent = `${cur.min_rating}–${cur.max_rating} Elo · ${cur.focus.slice(0, 2).join(" · ")}`;
  const pct = Math.max(0, Math.min(1, (rating() - cur.min_rating) / (cur.max_rating - cur.min_rating)));
  $("home-track-bar").style.width = (pct * 100).toFixed(0) + "%";
  $("home-track-range").textContent = rating() >= cur.max_rating ? "Você está no topo do currículo."
    : `Elo ${rating()} · faltam ${cur.max_rating - rating()} pontos para a próxima trilha.`;

  const today = activity.today();
  const puzzles = today.filter((e) => e.type === "puzzle").length;
  const games = today.filter((e) => e.type === "game").length;
  const analyses = today.filter((e) => e.type === "analysis").length;
  const routine = [
    { tab: "exercises", title: "Táticas", sub: "10 a 15 puzzles · 10–15 min", n: puzzles, goal: 10 },
    { tab: "play", title: "Partida", sub: "1 partida com o protocolo CCAT · 20–30 min", n: games, goal: 1 },
    { tab: "analysis", title: "Análise", sub: "Revise a partida (foco nas derrotas) · 10–15 min", n: analyses, goal: 1 },
  ];
  $("home-routine").replaceChildren(...routine.map((r) => el("li", { class: r.n >= r.goal ? "done" : "", onclick: () => switchTab(r.tab) },
    el("span", { class: "ck" }, r.n >= r.goal ? "✓" : ""),
    el("span", { class: "t" }, el("b", {}, r.title), el("span", {}, r.sub)),
    el("span", { class: "n" }, `${Math.min(r.n, r.goal)}/${r.goal}`))));

  const day = Math.floor(Date.now() / 86400000);
  $("home-tip").textContent = "💡 " + TIPS[day % TIPS.length];

  const recent = activity.all().slice(-6).reverse();
  $("home-recent").replaceChildren(...(recent.length ? recent.map((e) => el("li", {}, el("span", {}, e.text), el("time", {}, ago(e.t))))
    : [el("li", { class: "muted" }, "Nada ainda. Comece pela rotina de hoje!")]));
  renderHomeMetrics(cur);
}

function renderHomeMetrics(cur) {
  const an = activity.all().filter((e) => e.type === "analysis").slice(-5);
  const avg = (k) => (an.length ? Math.round(10 * an.reduce((s, e) => s + e[k], 0) / an.length) / 10 : null);
  const acpl = avg("acpl");
  const bl = avg("blunders");
  const tac = tacticsAccuracy(cur.id);
  const metric = (label, v, goal, ok) => el("div", { class: "metric" + (v == null ? "" : ok ? " good" : " bad") },
    el("div", { class: "v" }, v == null ? "—" : String(v)), el("div", { class: "l" }, label),
    el("div", { class: "g muted" }, goal));
  $("home-metrics").replaceChildren(
    metric("CPL médio", acpl, `meta < ${cur.max_acpl}`, acpl != null && acpl < cur.max_acpl),
    metric("Capivaradas", bl, cur.max_blunders_per_game != null ? `por partida · meta < ${cur.max_blunders_per_game}` : "por partida",
      bl != null && bl < (cur.max_blunders_per_game ?? 1)),
    metric("Acerto tático", tac == null ? null : tac + "%", cur.min_tactics_accuracy != null ? `meta > ${cur.min_tactics_accuracy}%` : `trilha ${cur.id}`,
      tac != null && tac > (cur.min_tactics_accuracy ?? 70)),
    tacticalRatingMetric(cur),
  );
}

function tacticalRatingMetric(cur) {
  const r = ex.rating;
  const played = r && r.games > 0;
  const box = el("div", { class: "metric" + (played && !r.provisional ? (r.rating >= cur.min_rating ? " good" : " bad") : "") },
    el("div", { class: "v" }, played ? `${r.rating}${r.provisional ? "?" : ""}` : "—"), el("div", { class: "l" }, "Rating tático"),
    el("div", { class: "g muted" }, !played ? "resolva puzzles para medir" : r.provisional ? `provisório · ${r.games} puzzle(s)` : `±${r.rd} · ${r.games} puzzles`));
  box.title = "Glicko-2: só a primeira tentativa de cada puzzle conta. Errar ou pedir dica conta como derrota.";
  return box;
}

// ============================================================ EVENTOS ====

const TABS = ["home", "play", "exercises", "analysis", "tracks"];

function switchTab(name) {
  if (!TABS.includes(name)) name = "home";
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x.dataset.tab === name));
  document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === name));
  if (location.hash !== "#" + name) history.replaceState(null, "", "#" + name);
  window.scrollTo({ top: 0 });
  if (name === "home") renderHome();
  if (name === "tracks") loadCurriculum();
  if (name === "exercises") exLoad();
}

document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
document.querySelectorAll("[data-nav]").forEach((b) => b.addEventListener("click", () => {
  if (!state.game) return;
  const n = state.game.moves.length;
  showPly({ first: 0, prev: state.ply - 1, next: state.ply + 1, last: n }[b.dataset.nav]);
}));
$("evalchart").addEventListener("click", (e) => {
  if (!state.game) return;
  const r = $("evalchart").getBoundingClientRect();
  showPly(Math.round(((e.clientX - r.left) / r.width) * state.game.moves.length));
});
document.addEventListener("keydown", (e) => {
  if (!state.game || !$("analysis").classList.contains("active")) return;
  if (["TEXTAREA", "INPUT", "SELECT"].includes(e.target.tagName)) return;
  if (state.vari) {
    if (e.key === "ArrowLeft") { e.preventDefault(); state.vari.idx--; showVari(); }
    if (e.key === "ArrowRight") { e.preventDefault(); state.vari.idx++; showVari(); }
    if (e.key === "Escape") showPly(state.ply);
    return;
  }
  if (e.key === "ArrowLeft") { e.preventDefault(); showPly(state.ply - 1); }
  if (e.key === "ArrowRight") { e.preventDefault(); showPly(state.ply + 1); }
  if (e.key === "Home") showPly(0);
  if (e.key === "End") showPly(state.game.moves.length);
});
$("analyze").addEventListener("click", analyze);
document.querySelectorAll('input[name="side"]').forEach((r) => r.addEventListener("change", () => {
  if (state.game) { renderChart(); showPly(state.ply); renderSummary(); }
}));
$("rating").addEventListener("change", () => {
  const v = Math.max(400, Math.min(3000, rating()));
  $("rating").value = v;
  store.set("rating", v);
  if (!store.get("playSettings", null)) { $("play-strength").value = v; $("play-strength-label").textContent = strengthText(v); }
  if ($("tracks").classList.contains("active")) loadCurriculum();
  if ($("home").classList.contains("active")) renderHome();
  if (state.game) renderSummary();
  if (ex.data && $("ex-track").value !== AUTO) { $("ex-track").value = currentTrackId(); renderExList(); renderExStats(); }
});
function renderSoundBtn() { $("sound-toggle").textContent = Sound.enabled ? "🔊" : "🔇"; }
$("sound-toggle").addEventListener("click", () => {
  Sound.enabled = !Sound.enabled;
  localStorage.setItem("cc2000.sound", String(Sound.enabled));
  renderSoundBtn();
  if (Sound.enabled) Sound.move();
});

$("home-review-go").addEventListener("click", openReview);

async function boot() {
  await Promise.all([syncState(), loadTaxonomy()]);
  $("rating").value = store.get("rating", 1200);
  renderSoundBtn();
  state.board = new ChessBoard($("board"), { onMove: anMove });
  playInit();
  exInit();
  switchTab(location.hash.slice(1) || "home");
  window.addEventListener("hashchange", () => switchTab(location.hash.slice(1)));
}
boot();
