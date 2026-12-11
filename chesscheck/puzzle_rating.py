"""Rating tático do jogador (Glicko-2) e seleção de puzzles pelo rating.

* Só a PRIMEIRA tentativa de cada puzzle conta, como no Lichess.
* Vitória: resolveu sem errar e sem dica. Derrota: errou um lance ou pediu
  dica. Quem decide é o servidor (`/api/exercises/puzzle/...`), não o cliente.
* O rating do puzzle é fixo: o do Lichess, ou o meio da trilha nos locais.
* O rating inicial do jogador é o Elo que ele informou (desvio 250).
* Cada dia sem jogar aumenta o desvio (período do Glicko-2 = 1 dia).
"""

from __future__ import annotations

import random
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import glicko
from .db import PlayerRating, PuzzleAttempt, get_state, utcnow
from .exercises import load_puzzles, public_puzzle, puzzle_rating, puzzle_rd

KIND = "puzzle"
INITIAL_RD = 250.0
DEFAULT_START = 1200.0
# Acima deste desvio o rating é "provisório" (o Lichess usa 110).
PROVISIONAL_RD = 110.0
# Janelas de busca em torno do rating, ampliadas se faltar puzzle.
WINDOWS = (100, 200, 400, 800, 10_000)


def _days(since: datetime, now: datetime) -> float:
    return max(0.0, (now - since).total_seconds() / 86400)


def _row(s: Session, user_id: int, now: datetime) -> PlayerRating:
    row = s.get(PlayerRating, (user_id, KIND))
    if row is None:
        declared = get_state(s, user_id).get("rating")
        try:
            start = float(declared) if declared is not None else DEFAULT_START
        except (TypeError, ValueError):
            start = DEFAULT_START
        row = PlayerRating(
            user_id=user_id, kind=KIND, rating=start, rd=INITIAL_RD, vol=glicko.DEFAULT_VOL, games=0, updated_at=now
        )
        s.add(row)
        s.flush()
    return row


def _current(row: PlayerRating, now: datetime) -> glicko.Rating:
    """Rating com o desvio já aumentado pelos dias sem jogar."""
    base = glicko.Rating(row.rating, row.rd, row.vol)
    return glicko.inflate(base, _days(row.updated_at, now)) if row.games else base


def summary(row: PlayerRating, now: datetime) -> dict:
    r = _current(row, now)
    return {
        "rating": round(r.rating),
        "rd": round(r.rd),
        "games": row.games,
        "provisional": r.rd > PROVISIONAL_RD,
    }


def get_rating(s: Session, user_id: int, now: datetime | None = None) -> dict:
    now = now or utcnow()
    row = _row(s, user_id, now)
    s.commit()
    return summary(row, now)


def attempted_ids(s: Session, user_id: int) -> set[str]:
    return set(s.scalars(select(PuzzleAttempt.puzzle_id).where(PuzzleAttempt.user_id == user_id)))


def record_attempt(
    s: Session, user_id: int, puzzle: dict, win: bool, reason: str, now: datetime | None = None
) -> dict | None:
    """Registra a 1ª tentativa e atualiza o rating. None se já havia tentativa."""
    now = now or utcnow()
    exists = s.scalar(
        select(func.count()).select_from(PuzzleAttempt).where(
            PuzzleAttempt.user_id == user_id, PuzzleAttempt.puzzle_id == puzzle["id"]
        )
    )
    if exists:
        return None
    row = _row(s, user_id, now)
    before = _current(row, now)
    opponent = glicko.Rating(puzzle_rating(puzzle), puzzle_rd(puzzle))
    after = glicko.update(before, [glicko.Result(opponent, 1.0 if win else 0.0)])
    row.rating, row.rd, row.vol = after.rating, after.rd, after.vol
    row.games += 1
    row.updated_at = now
    s.add(PuzzleAttempt(
        user_id=user_id,
        puzzle_id=puzzle["id"],
        attempted_at=now,
        win=win,
        reason=reason,
        puzzle_rating=opponent.rating,
        rating_before=before.rating,
        rating_after=after.rating,
        rd_after=after.rd,
    ))
    s.commit()
    return {
        "before": round(before.rating),
        "after": round(after.rating),
        "delta": round(after.rating) - round(before.rating),
        "win": win,
        **summary(row, now),
    }


def suggested(
    s: Session, user_id: int, limit: int = 20, themes: list[str] | None = None, now: datetime | None = None
) -> dict:
    """Puzzles ainda não tentados, perto do rating do jogador.

    Busca na janela ±100 e amplia (±200, ±400...) até ter `limit` puzzles.
    A ordem é sorteada, mas fixa até a próxima tentativa (semente = user +
    número de tentativas), para a lista não mudar a cada recarga.
    """
    now = now or utcnow()
    row = _row(s, user_id, now)
    s.commit()
    target = row.rating
    done = attempted_ids(s, user_id)
    wanted = set(themes or [])
    pool = [
        p for p in load_puzzles()
        if p["id"] not in done and (not wanted or wanted & set(p["themes"]))
    ]
    chosen: list[dict] = []
    for w in WINDOWS:
        chosen = [p for p in pool if abs(puzzle_rating(p) - target) <= w]
        if len(chosen) >= limit:
            break
    rng = random.Random(f"{user_id}:{row.games}")
    chosen = sorted(chosen, key=lambda p: p["id"])
    rng.shuffle(chosen)
    picked = sorted(chosen[:limit], key=lambda p: puzzle_rating(p))
    return {
        "rating": summary(row, now),
        "available": len(pool),
        "puzzles": [public_puzzle(p) for p in picked],
    }


def history(s: Session, user_id: int, limit: int = 30) -> list[dict]:
    rows = s.scalars(
        select(PuzzleAttempt)
        .where(PuzzleAttempt.user_id == user_id)
        .order_by(PuzzleAttempt.attempted_at.desc(), PuzzleAttempt.id.desc())
        .limit(limit)
    ).all()
    return [
        {
            "puzzle_id": r.puzzle_id,
            "at": r.attempted_at.isoformat(),
            "win": r.win,
            "reason": r.reason,
            "rating_after": round(r.rating_after),
            "puzzle_rating": round(r.puzzle_rating),
        }
        for r in rows
    ]
