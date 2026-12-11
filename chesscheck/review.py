"""Revisão espaçada (FSRS) dos erros do jogador e dos puzzles errados.

Fluxo:

1. Ao fim de cada análise de partida, os lances do jogador rotulados como
   Mistake, Blunder ou Miss viram cards (`save_game_cards`). Opcionalmente
   (`REQUIRE_ONLY_MOVE`), só entram erros em que o melhor lance é claramente
   superior ao 2º (critério do rótulo `Great`).
2. Puzzles errados na primeira tentativa também viram cards (`add_puzzle_card`).
3. Na revisão, o jogador precisa acertar o lance E continuar a linha
   (`user_moves`, normalmente 2 lances). Cards de erro aceitam qualquer lance
   que a engine considere bom (`mode="engine"`); cards de puzzle aceitam o lance
   da solução ou qualquer mate (`mode="exact"`). Se o jogador sai da linha
   salva com um lance aceito, a engine responde ao vivo.
4. A nota do FSRS é automática (`grade`): errou o 1º lance = Again; acertou o
   1º e errou a continuação, ou usou dica = Hard; tudo certo = Good; tudo
   certo e rápido = Easy.
"""

from __future__ import annotations

import hashlib
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import chess
import fsrs
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .analysis import GameAnalysis, MoveAnalysis, parse_pgn
from .classifier import ONLY_MOVE_GAP
from .db import Card, Game, Review, set_state, get_state, utcnow
from .engine import Analyzer
from .exercises import get_puzzle, load_puzzles
from .lessons import BY_ID as LESSON_BY_ID
from .lessons import lesson_for
from .quiet import THEME as QUIET_THEME
from .taxonomy import (
    KIND_PT,
    LINE_PLIES,
    MOTIF_PT,
    PHASE_PT,
    PUZZLE_THEME_MOTIF,
    TAXONOMY_VERSION,
    classify_error,
    puzzle_tags,
)
from .winprob import centipawns_to_win_pct

# Rótulos que viram card.
CARD_LABELS = {"Mistake", "Blunder", "Miss"}
# Exigir "lance único" (melhor lance >= ONLY_MOVE_GAP de Win% acima do 2º) para
# criar o card. Desligado: numa amostra de 6 partidas o filtro descartou 64% dos
# erros, inclusive metade das capivaradas. Como a revisão aceita qualquer lance
# bom (validação por tolerância), posições com vários lances bons não geram
# falso "errou"; só ficam mais fáceis.
REQUIRE_ONLY_MOVE = False
# Lances do jogador por card (o lance certo + a continuação).
LINE_USER_MOVES = 2
# Perda máxima de Win% (fração) para aceitar um lance que não é o da linha:
# o mesmo limite do rótulo `Good`.
ACCEPT_MAX_DELTA_XP = 0.05
# Limites diários.
NEW_PER_DAY = 10
REVIEWS_PER_DAY = 50
# Card com tantos lapsos é suspenso ("ponto cego").
LEECH_LAPSES = 6
# Abaixo deste tempo por lance, um acerto sem dica vale Easy.
EASY_MS_PER_MOVE = 10_000
# Profundidade da engine na validação dos lances.
REVIEW_DEPTH = 14

SCHEDULER = fsrs.Scheduler(desired_retention=0.9)

RATING_NAMES = {1: "Again", 2: "Hard", 3: "Good", 4: "Easy"}

# Chaves de estado do front que o servidor guarda.
STATE_KEYS = {"results", "streak", "rating", "log", "playSettings"}


# ------------------------------------------------------------ utilidades --

def position_key(fen: str) -> str:
    """FEN sem os contadores de lances: a mesma posição em partidas diferentes."""
    return " ".join(fen.split()[:4])


def moves_hash(pgn: str) -> str:
    game = parse_pgn(pgn)
    text = game.board().fen() + " " + " ".join(m.uci() for m in game.mainline_moves())
    return hashlib.sha256(text.encode()).hexdigest()


def new_fsrs_state(now: datetime) -> dict:
    return fsrs.Card(due=now).to_dict()


def timezone_for(name: str | None) -> timezone | ZoneInfo:
    if not name:
        return timezone.utc
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return timezone.utc


def day_start(now: datetime, tz: timezone | ZoneInfo) -> datetime:
    """Meia-noite local (no fuso do jogador), em UTC."""
    local = now.astimezone(tz)
    return datetime.combine(local.date(), time(0), tzinfo=tz).astimezone(timezone.utc)


def line_user_moves(fen: str, line: list[str], target: int = LINE_USER_MOVES) -> int:
    """Lances do jogador exigidos: `target`, ou menos se a linha termina a partida."""
    board = chess.Board(fen)
    for i, uci in enumerate(line):
        mv = chess.Move.from_uci(uci)
        if mv not in board.legal_moves:
            break
        board.push(mv)
        if i % 2 == 0 and board.is_game_over():
            return min(target, i // 2 + 1)
    return target


def san_line(fen: str, line: list[str]) -> list[str]:
    board = chess.Board(fen)
    out = []
    for uci in line:
        mv = chess.Move.from_uci(uci)
        if mv not in board.legal_moves:
            break
        out.append(board.san(mv))
        board.push(mv)
    return out


# ----------------------------------------------------------- agendamento --

def grade(outcome: str, hint_used: bool, elapsed_ms: int | None, user_moves_made: int) -> fsrs.Rating:
    """Nota automática do FSRS a partir do resultado da revisão."""
    if outcome in ("fail", "gave_up"):
        return fsrs.Rating.Again
    if outcome == "partial" or hint_used:
        return fsrs.Rating.Hard
    if elapsed_ms is not None and elapsed_ms < EASY_MS_PER_MOVE * max(1, user_moves_made):
        return fsrs.Rating.Easy
    return fsrs.Rating.Good


def apply_review(
    s: Session,
    card: Card,
    rating: fsrs.Rating,
    now: datetime,
    outcome: str,
    source: str = "review",
    elapsed_ms: int | None = None,
    hint_used: bool = False,
) -> Review:
    was_new = card.reps == 0
    state = fsrs.Card.from_dict(card.fsrs)
    state, _ = SCHEDULER.review_card(state, rating, review_datetime=now)
    card.fsrs = state.to_dict()
    card.due = state.due
    if rating == fsrs.Rating.Again and not was_new:
        card.lapses += 1
    card.reps += 1
    if card.lapses >= LEECH_LAPSES:
        card.suspended = True
    review = Review(
        user_id=card.user_id,
        card_id=card.id,
        reviewed_at=now,
        rating=int(rating),
        outcome=outcome,
        source=source,
        was_new=was_new,
        elapsed_ms=elapsed_ms,
        hint_used=hint_used,
    )
    s.add(review)
    return review


def is_due(card: Card, now: datetime) -> bool:
    return not card.suspended and card.due <= now


# ------------------------------------------------------- criação de cards --

def skip_reason(m: MoveAnalysis) -> str | None:
    """Por que um lance do jogador NÃO vira card (None = vira card)."""
    if m.classification.label not in CARD_LABELS:
        return "label"
    if not m.best_engine_uci:
        return "no_best"
    if REQUIRE_ONLY_MOVE and m.eval_second_best is not None:
        gap = centipawns_to_win_pct(m.eval_before) - centipawns_to_win_pct(m.eval_second_best)
        if gap < ONLY_MOVE_GAP:
            return "ambiguous"
    return None


def _find_card(s: Session, user_id: int, source: str, key: str, played: str) -> Card | None:
    return s.scalar(
        select(Card).where(
            Card.user_id == user_id,
            Card.source == source,
            Card.position_key == key,
            Card.played_uci == played,
        )
    )


def _new_card(user_id: int, now: datetime, **kw) -> Card:
    return Card(
        user_id=user_id,
        fsrs=new_fsrs_state(now),
        due=now,
        reps=0,
        lapses=0,
        suspended=False,
        created_at=now,
        **kw,
    )


def save_game_cards(
    s: Session,
    user_id: int,
    pgn: str,
    analysis: GameAnalysis,
    user_color: str,
    now: datetime | None = None,
) -> dict:
    """Salva a partida e cria os cards dos erros do jogador.

    A mesma partida analisada de novo não gera nada. O mesmo erro (mesma
    posição e mesmo lance) em outra partida não cria card novo: conta como
    lapso do card existente, que volta para a fila.
    """
    now = now or utcnow()
    h = moves_hash(pgn)
    game = s.scalar(select(Game).where(Game.user_id == user_id, Game.moves_hash == h))
    summary = {"game_id": None, "already_saved": False, "new_cards": 0, "reinforced": 0, "skipped": {}}
    if game is not None:
        summary.update(game_id=game.id, already_saved=True)
        return summary

    side = analysis.white if user_color == "white" else analysis.black
    game = Game(
        user_id=user_id,
        moves_hash=h,
        pgn=pgn,
        user_color=user_color,
        white=analysis.headers.get("White"),
        black=analysis.headers.get("Black"),
        result=analysis.headers.get("Result"),
        acpl=side.acpl,
        created_at=now,
    )
    s.add(game)
    s.flush()
    summary["game_id"] = game.id

    for m in analysis.moves:
        if m.color != user_color:
            continue
        reason = skip_reason(m)
        if reason:
            if reason != "label":
                summary["skipped"][reason] = summary["skipped"].get(reason, 0) + 1
            continue
        key = position_key(m.fen_before)
        existing = _find_card(s, user_id, "mistake", key, m.uci)
        if existing is not None:
            summary["reinforced"] += 1
            if existing.reps > 0 and not existing.suspended:
                apply_review(s, existing, fsrs.Rating.Again, now, outcome="repeated", source="game")
            continue
        line = m.pv_uci[: 2 * LINE_USER_MOVES - 1] or [m.best_engine_uci]
        s.add(
            _new_card(
                user_id,
                now,
                source="mistake",
                ref=f"{game.id}:{m.ply}",
                game_id=game.id,
                position_key=key,
                fen=m.fen_before,
                played_uci=m.uci,
                mode="engine",
                line=line,
                user_moves=line_user_moves(m.fen_before, line),
                meta={
                    "played_san": m.san,
                    "label": m.classification.label,
                    "move_number": m.move_number,
                    "eval_before": m.eval_before,
                    "eval_after": m.eval_after,
                    "best_san": m.best_engine_move,
                    "pv_san": m.pv_line,
                    "tags": m.tags,
                },
            )
        )
        summary["new_cards"] += 1
    s.commit()
    return summary


def add_puzzle_card(s: Session, user_id: int, puzzle: dict, now: datetime | None = None) -> tuple[Card, bool]:
    """Card de um puzzle errado na primeira tentativa. Devolve (card, criado?)."""
    now = now or utcnow()
    key = position_key(puzzle["fen"])
    existing = _find_card(s, user_id, "puzzle", key, "")
    if existing is not None:
        return existing, False
    line = list(puzzle["solution"])
    card = _new_card(
        user_id,
        now,
        source="puzzle",
        ref=puzzle["id"],
        position_key=key,
        fen=puzzle["fen"],
        played_uci="",
        # Puzzle "sem tática": vale qualquer lance que a engine considere bom.
        mode="engine" if puzzle.get("type") == "quiet" else "exact",
        line=line,
        user_moves=(len(line) + 1) // 2,
        meta={
            "type": puzzle.get("type", "tactic"),
            "themes": puzzle.get("themes", []),
            "mate_in": puzzle.get("mate_in"),
            "goal": puzzle.get("goal"),
            "last_move": puzzle.get("last_move"),
            "track": puzzle.get("track"),
            "tags": puzzle_tags(puzzle).to_dict(),
        },
    )
    s.add(card)
    s.commit()
    return card, True


def import_local(s: Session, user_id: int, state: dict, mistakes: list[dict], now: datetime | None = None) -> dict:
    """Migra o `localStorage` antigo: estado do front e a lista "Meus erros".

    O servidor é a fonte da verdade: chaves que já existem nele não são
    sobrescritas. Os erros antigos não têm a linha da engine nem o 2º melhor
    lance; viram cards com a linha [melhor lance] e a continuação é jogada
    ao vivo pela engine.
    """
    now = now or utcnow()
    current = get_state(s, user_id)
    keys = 0
    for k, v in (state or {}).items():
        if k in STATE_KEYS and k not in current:
            set_state(s, user_id, k, v)
            keys += 1
    created = 0
    for m in mistakes or []:
        try:
            board = chess.Board(m["fen_before"])
            played = board.parse_san(m["san_played"])
            best = board.parse_san(m["best_engine_move"]) if m.get("best_engine_move") else None
        except (KeyError, ValueError):
            continue
        if best is None:
            continue
        key = position_key(board.fen())
        if _find_card(s, user_id, "mistake", key, played.uci()) is not None:
            continue
        line = [best.uci()]
        s.add(
            _new_card(
                user_id,
                now,
                source="mistake",
                ref="local",
                position_key=key,
                fen=board.fen(),
                played_uci=played.uci(),
                mode="engine",
                line=line,
                user_moves=line_user_moves(board.fen(), line),
                meta={
                    "played_san": m["san_played"],
                    "label": m.get("label"),
                    "move_number": m.get("move_number"),
                    "best_san": m.get("best_engine_move"),
                },
            )
        )
        s.flush()
        created += 1
    s.commit()
    return {"state_keys": keys, "cards": created}


# --------------------------------------------------------------- fila -----

def _today_counts(s: Session, user_id: int, since: datetime) -> tuple[int, int]:
    """(cards novos vistos hoje, revisões feitas hoje), só da tela de revisão."""
    rows = s.execute(
        select(Review.was_new, func.count())
        .where(Review.user_id == user_id, Review.source == "review", Review.reviewed_at >= since)
        .group_by(Review.was_new)
    ).all()
    counts = {bool(w): n for w, n in rows}
    return counts.get(True, 0), counts.get(False, 0)


def queue(s: Session, user_id: int, now: datetime, tz) -> list[Card]:
    """Cards de hoje: revisões vencidas (até o limite) e depois os novos."""
    new_done, reviews_done = _today_counts(s, user_id, day_start(now, tz))
    base = select(Card).where(Card.user_id == user_id, Card.suspended.is_(False))
    due = s.scalars(
        base.where(Card.reps > 0, Card.due <= now)
        .order_by(Card.due)
        .limit(max(0, REVIEWS_PER_DAY - reviews_done))
    ).all()
    new = s.scalars(
        base.where(Card.reps == 0).order_by(Card.created_at, Card.id).limit(max(0, NEW_PER_DAY - new_done))
    ).all()
    return [*due, *new]


def stats(s: Session, user_id: int, now: datetime, tz) -> dict:
    since = day_start(now, tz)
    new_done, reviews_done = _today_counts(s, user_id, since)
    q = queue(s, user_id, now, tz)
    total = s.scalar(select(func.count()).select_from(Card).where(Card.user_id == user_id)) or 0
    suspended = s.scalar(
        select(func.count()).select_from(Card).where(Card.user_id == user_id, Card.suspended.is_(True))
    ) or 0
    month = now - timedelta(days=30)
    graded = s.execute(
        select(Review.rating).where(
            Review.user_id == user_id,
            Review.source == "review",
            Review.was_new.is_(False),
            Review.reviewed_at >= month,
        )
    ).scalars().all()
    retention = round(100 * sum(1 for r in graded if r > 1) / len(graded)) if graded else None
    next_due = s.scalar(
        select(func.min(Card.due)).where(Card.user_id == user_id, Card.suspended.is_(False), Card.due > now)
    )
    return {
        "due_reviews": sum(1 for c in q if c.reps > 0),
        "new_cards": sum(1 for c in q if c.reps == 0),
        "in_queue": len(q),
        "done_today": new_done + reviews_done,
        "total_cards": total,
        "suspended": suspended,
        "retention_30d": retention,
        "next_due": next_due.isoformat() if next_due else None,
        "limits": {"new_per_day": NEW_PER_DAY, "reviews_per_day": REVIEWS_PER_DAY},
    }


def public_card(card: Card, now: datetime, in_queue: bool = False) -> dict:
    """Card sem a solução (para o cliente)."""
    board = chess.Board(card.fen)
    meta = card.meta or {}
    return {
        "id": card.id,
        "source": card.source,
        "fen": card.fen,
        "user_color": "white" if board.turn == chess.WHITE else "black",
        "user_moves": card.user_moves,
        "mode": card.mode,
        "played_san": meta.get("played_san"),
        "label": meta.get("label"),
        "move_number": meta.get("move_number"),
        "themes": meta.get("themes"),
        "mate_in": meta.get("mate_in"),
        "goal": meta.get("goal"),
        "last_move": meta.get("last_move"),
        "puzzle_id": card.ref if card.source == "puzzle" else None,
        "tags": meta.get("tags"),
        "due": card.due.isoformat(),
        "due_now": is_due(card, now),
        "in_queue": in_queue,
        "is_new": card.reps == 0,
        "reps": card.reps,
        "lapses": card.lapses,
        "suspended": card.suspended,
    }


def reveal(card: Card) -> dict:
    """Solução e dados do lance original (para o Coach), após a revisão."""
    meta = card.meta or {}
    return {
        "solution_san": san_line(card.fen, card.line),
        "solution_uci": list(card.line),
        "played_san": meta.get("played_san"),
        "label": meta.get("label"),
        "eval_before": meta.get("eval_before"),
        "eval_after": meta.get("eval_after"),
        "best_san": meta.get("best_san"),
        "pv_san": meta.get("pv_san") or san_line(card.fen, card.line),
    }


# ----------------------------------------------------------- validação ----

@dataclass
class StepResult:
    correct: bool
    done: bool
    outcome: str | None  # pass | partial | fail (quando done)
    user_move: dict
    reply: dict | None
    solution: dict | None  # lance esperado (quando errou)
    board: chess.Board
    user_moves_made: int


def _replay(card: Card, moves: list[str]) -> chess.Board:
    board = chess.Board(card.fen)
    for uci in moves:
        try:
            mv = chess.Move.from_uci(uci)
        except ValueError as e:
            raise ValueError(f"Lance inválido: {uci}") from e
        if mv not in board.legal_moves:
            raise ValueError(f"Lance ilegal na sequência: {uci}")
        board.push(mv)
    return board


def _expected(card: Card, moves: list[str]) -> str | None:
    """Próximo lance da linha salva, se o jogo ainda está nela."""
    n = len(moves)
    if card.line[:n] == list(moves) and n < len(card.line):
        return card.line[n]
    return None


class _LazyAnalyzer:
    """Só abre o Stockfish se for preciso (lances da linha não precisam)."""

    def __init__(self, stack: ExitStack, depth: int) -> None:
        self.stack, self.depth, self._az = stack, depth, None

    def get(self) -> Analyzer:
        if self._az is None:
            self._az = self.stack.enter_context(Analyzer(depth=self.depth))
        return self._az


def _move_dict(board: chess.Board, mv: chess.Move) -> dict:
    return {"uci": mv.uci(), "san": board.san(mv)}


def judge_step(card: Card, moves: list[str], move: str, depth: int = REVIEW_DEPTH) -> StepResult:
    """Valida um lance do jogador na revisão e, se certo, devolve a resposta.

    `moves` é a sequência já jogada a partir de `card.fen` (lances do jogador
    e respostas), em UCI.
    """
    board = _replay(card, moves)
    user_color = chess.Board(card.fen).turn
    if board.turn != user_color:
        raise ValueError("Não é a sua vez.")
    try:
        mv = chess.Move.from_uci(move)
    except ValueError as e:
        raise ValueError(f"Lance inválido: {move}") from e
    if mv not in board.legal_moves:
        raise ValueError(f"Lance ilegal: {move}")

    step = len(moves) // 2
    expected = _expected(card, moves)
    user_move = _move_dict(board, mv)
    after = board.copy()
    after.push(mv)

    with ExitStack() as stack:
        az = _LazyAnalyzer(stack, depth)
        best_reply: chess.Move | None = None
        if mv.uci() == expected or after.is_checkmate():
            correct = True
        elif card.mode == "exact":
            correct = False
        else:
            ev_before = az.get().evaluate(board, multipv=1)
            ev_after = az.get().evaluate(after, multipv=1)
            is_best = ev_before.best_move == mv
            played_cp = ev_before.eval_cp if is_best else -ev_after.eval_cp
            delta = centipawns_to_win_pct(ev_before.eval_cp) - centipawns_to_win_pct(played_cp)
            correct = is_best or delta <= ACCEPT_MAX_DELTA_XP
            best_reply = ev_after.best_move
            if not correct and expected is None and ev_before.best_move is not None:
                expected = ev_before.best_move.uci()

        if not correct:
            if expected is None:
                expected = az.get().evaluate(board, multipv=1).best_move.uci()
            sol = chess.Move.from_uci(expected)
            return StepResult(
                correct=False,
                done=True,
                outcome="fail" if step == 0 else "partial",
                user_move=user_move,
                reply=None,
                solution=_move_dict(board, sol),
                board=board,
                user_moves_made=step + 1,
            )

        made = step + 1
        if after.is_game_over() or made >= card.user_moves:
            return StepResult(True, True, "pass", user_move, None, None, after, made)

        reply_uci = _expected(card, [*moves, mv.uci()])
        reply = chess.Move.from_uci(reply_uci) if reply_uci else None
        if reply is None or reply not in after.legal_moves:
            reply = best_reply or az.get().evaluate(after, multipv=1).best_move
        reply_d = _move_dict(after, reply)
        after.push(reply)
        if after.is_game_over():
            return StepResult(True, True, "pass", user_move, reply_d, None, after, made)
        return StepResult(True, False, None, user_move, reply_d, None, after, made)


def hint_move(card: Card, moves: list[str], depth: int = REVIEW_DEPTH) -> str:
    """Lance certo do passo atual (a linha salva ou o melhor lance da engine)."""
    board = _replay(card, moves)
    expected = _expected(card, moves)
    if expected:
        return expected
    with Analyzer(depth=depth) as az:
        best = az.evaluate(board, multipv=1).best_move
    if best is None:
        raise ValueError("Posição sem lances.")
    return best.uci()


def interval_text(due: datetime, now: datetime) -> str:
    secs = (due - now).total_seconds()
    if secs < 3600:
        return f"{max(1, round(secs / 60))} min"
    if secs < 86400:
        return f"{round(secs / 3600)} h"
    days = round(secs / 86400)
    return "1 dia" if days == 1 else f"{days} dias"


# ------------------------------------------------------------- taxonomia --

def needs_tags(card: Card) -> bool:
    tags = (card.meta or {}).get("tags")
    return not tags or tags.get("version", 0) < TAXONOMY_VERSION


def retag_cards(s: Session, user_id: int, depth: int = 12, limit: int = 50) -> dict:
    """Classifica (ou reclassifica) cards sem tags ou com versão antiga.

    Cards de erro precisam da engine (linha do melhor lance e refutação);
    cards de puzzle usam os temas do puzzle.
    """
    cards = [c for c in s.scalars(select(Card).where(Card.user_id == user_id)) if needs_tags(c)]
    todo, rest = cards[:limit], max(0, len(cards) - limit)
    done = 0
    with ExitStack() as stack:
        az = _LazyAnalyzer(stack, depth)
        for card in todo:
            meta = dict(card.meta or {})
            if card.source == "puzzle":
                puzzle = get_puzzle(card.ref or "")
                if puzzle is None:
                    continue
                meta["tags"] = puzzle_tags(puzzle).to_dict()
            else:
                board = chess.Board(card.fen)
                played = chess.Move.from_uci(card.played_uci)
                after = board.copy(stack=False)
                after.push(played)
                ev_before = az.get().evaluate(board, multipv=1)
                ev_after = az.get().evaluate(after, multipv=1)
                is_best = ev_before.best_move == played
                played_cp = ev_before.eval_cp if is_best else -ev_after.eval_cp
                meta.setdefault("eval_before", ev_before.eval_cp)
                meta.setdefault("eval_after", played_cp)
                best_line = az.get().extend_line(board, ev_before.pv[:8], LINE_PLIES)
                refutation = az.get().extend_line(after, ev_after.pv[:8], LINE_PLIES)
                meta["tags"] = classify_error(
                    card.fen,
                    card.played_uci,
                    [m.uci() for m in best_line],
                    [m.uci() for m in refutation],
                    ev_before.eval_cp,
                    played_cp,
                ).to_dict()
            card.meta = meta  # novo dict: o SQLAlchemy detecta a mudança
            done += 1
    s.commit()
    return {"retagged": done, "remaining": rest}


# Tema dos puzzles locais por motivo (recomendação de treino).
MOTIF_PUZZLE_THEMES: dict[str, list[str]] = {}
for _theme, _motif in PUZZLE_THEME_MOTIF.items():
    MOTIF_PUZZLE_THEMES.setdefault(_motif, []).append(_theme)
MOTIF_PUZZLE_THEMES.setdefault("hanging_piece", MOTIF_PUZZLE_THEMES.get("capture", []))

PHASE_IN = {"opening": "na abertura", "middlegame": "no meio-jogo", "endgame": "no final"}
# Manchete quando o erro não tem motivo tático (tipo posicional ou conversão).
KIND_HEADLINE = {
    "tactical_defensive": "permitiram uma tática",
    "tactical_offensive": "perderam uma tática",
    "conversion": "deixaram escapar uma vantagem",
    "calculation": "foram erros de cálculo em linhas longas",
    "positional": "são posicionais",
}
# Mínimo de erros para afirmar uma tendência.
MIN_ERRORS_FOR_HEADLINE = 5


def _rows(counter: dict[str, int], total: int, names: dict[str, str]) -> list[dict]:
    return [
        {"code": k, "label": names.get(k, k), "count": n, "pct": round(100 * n / total) if total else 0}
        for k, n in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


# Fração mínima de erros posicionais para recomendar os puzzles "sem tática".
POSITIONAL_SHARE_FOR_QUIET = 0.25
# Fração mínima de "permitiu uma tática" para recomendar o blunder check (CCAT).
DEFENSIVE_SHARE_FOR_CCAT = 0.30


def weaknesses(s: Session, user_id: int) -> dict:
    """Perfil de fraquezas a partir dos erros das partidas (cards de erro).

    Cada erro conta uma vez por ocorrência: o card mais as vezes em que o mesmo
    erro se repetiu em outra partida (revisões com `source="game"`).
    """
    cards = s.scalars(select(Card).where(Card.user_id == user_id, Card.source == "mistake")).all()
    repeats = dict(
        s.execute(
            select(Review.card_id, func.count())
            .where(Review.user_id == user_id, Review.source == "game")
            .group_by(Review.card_id)
        ).all()
    )
    kinds: dict[str, int] = {}
    phases: dict[str, int] = {}
    motifs: dict[str, int] = {}
    labels: dict[str, int] = {}
    combos: dict[tuple[str, str, str], int] = {}  # (rótulo, motivo ou tipo, fase)
    total = untagged = 0
    for c in cards:
        tags = (c.meta or {}).get("tags")
        if not tags or needs_tags(c):
            untagged += 1
            continue
        n = 1 + repeats.get(c.id, 0)
        total += n
        label = (c.meta or {}).get("label") or "Mistake"
        kinds[tags["kind"]] = kinds.get(tags["kind"], 0) + n
        phases[tags["phase"]] = phases.get(tags["phase"], 0) + n
        labels[label] = labels.get(label, 0) + n
        for m in tags.get("motifs", []):
            motifs[m] = motifs.get(m, 0) + n
        for key in tags.get("motifs") or [tags["kind"]]:
            for lab in (label, "*"):
                combo = (lab, key, tags["phase"])
                combos[combo] = combos.get(combo, 0) + n

    headline = None
    if total >= MIN_ERRORS_FOR_HEADLINE:
        blunders = labels.get("Blunder", 0)
        scope = "Blunder" if blunders >= MIN_ERRORS_FOR_HEADLINE else "*"
        base = blunders if scope == "Blunder" else total
        (lab, key, phase), n = max(
            ((k, v) for k, v in combos.items() if k[0] == scope), key=lambda kv: (kv[1], kv[0])
        )
        what = f"envolvem {MOTIF_PT[key].lower()}" if key in MOTIF_PT else KIND_HEADLINE[key]
        group = "das suas capivaradas" if scope == "Blunder" else "dos seus erros"
        headline = {
            "text": f"{round(100 * n / base)}% {group} {what} {PHASE_IN[phase]}.",
            "key": key,
            "phase": phase,
            "count": n,
            "of": base,
        }

    # Até 3 treinos, um por conjunto de temas (motivos que levam aos mesmos
    # puzzles, como peça pendurada e peça desprotegida, viram um treino só).
    recommendations: list[dict] = []
    for row in _rows(motifs, total, MOTIF_PT):
        themes = MOTIF_PUZZLE_THEMES.get(row["code"], [])
        same = next((r for r in recommendations if r["themes"] == themes), None) if themes else None
        if same is not None:
            same["label"] += f" / {row['label']}"
            continue
        if len(recommendations) == 3:
            break
        recommendations.append({
            "motif": row["code"],
            "label": row["label"],
            "themes": themes,
            "puzzles": sum(1 for p in load_puzzles() if set(p["themes"]) & set(themes)),
        })

    # Muitos erros posicionais (sem tática detectável): treinar o lance tranquilo.
    if total and kinds.get("positional", 0) >= POSITIONAL_SHARE_FOR_QUIET * total:
        recommendations.append({
            "motif": "positional",
            "label": "Lance tranquilo (sem tática)",
            "themes": [QUIET_THEME],
            "puzzles": sum(1 for p in load_puzzles() if QUIET_THEME in p["themes"]),
        })

    # Lição de cada recomendação e da manchete; `lessons` junta as recomendadas,
    # na ordem: manchete, treinos e o tipo de erro mais comum.
    for rec in recommendations:
        rec["lesson"] = lesson_for(rec["motif"])
    if headline:
        headline["lesson"] = lesson_for(headline["key"])
    by_kind = _rows(kinds, total, KIND_PT)
    rec_lessons: list[str] = []
    for lid in ([headline["lesson"]] if headline else []) + [r["lesson"] for r in recommendations] + [
        lesson_for(r["code"]) for r in by_kind[:1]
    ]:
        if lid and lid not in rec_lessons:
            rec_lessons.append(lid)

    return {
        "total_errors": total,
        "untagged": untagged,
        "enough_data": total >= MIN_ERRORS_FOR_HEADLINE,
        "headline": headline,
        "by_kind": by_kind,
        "by_phase": _rows(phases, total, PHASE_PT),
        "by_motif": _rows(motifs, total, MOTIF_PT),
        "by_label": _rows(labels, total, {}),
        "recommendations": recommendations,
        "ccat_blunder": bool(total) and kinds.get("tactical_defensive", 0) >= DEFENSIVE_SHARE_FOR_CCAT * total,
        "lessons": [{"id": lid, "title": LESSON_BY_ID[lid].title} for lid in rec_lessons],
        "endgame_drills": phases.get("endgame", 0) >= max(2, total // 4) if total else False,
    }
