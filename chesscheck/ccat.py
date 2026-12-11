"""Modos de treino do protocolo CCAT (Seção 3 da especificação).

O protocolo pede, antes de cada lance, uma checagem defensiva (o que o
adversário ameaça? o lance deixa algo desprotegido?) e uma ofensiva (xeques,
capturas, ataques, ameaças). Os puzzles treinam a parte ofensiva; estes dois
modos treinam a defensiva:

* **Ameaças** (`threats`): numa posição de partida, o jogador marca as suas
  peças que o adversário ganharia se fosse a vez dele, e diz se há ameaça de
  mate. A resposta certa é calculada por código, sem engine: lance nulo,
  troca estática (SEE) em cada peça e procura de mate em 1. Peões ficam de
  fora, para o exercício tratar do que decide partidas.
* **Blunder check** (`blunder`): um lance candidato é mostrado e o jogador diz
  se ele é seguro. Se não for, tem de achar a refutação. Os itens vêm de
  `data/blunder_checks.json` (`scripts/generate_blunder_checks.py`), já
  conferidos pelo Stockfish.

Cada resposta fica em `CcatAttempt`; só a primeira resposta a cada item conta.
"""

from __future__ import annotations

import json
import random
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import chess
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .classifier import PIECE_VALUES, static_exchange
from .db import CcatAttempt, utcnow
from .exercises import get_puzzle, load_puzzles

BLUNDER_PATH = Path(__file__).resolve().parent / "data" / "blunder_checks.json"
MODES = ("threats", "blunder")
PIECE_PT = {
    chess.PAWN: "peão", chess.KNIGHT: "cavalo", chess.BISHOP: "bispo",
    chess.ROOK: "torre", chess.QUEEN: "dama", chess.KING: "rei",
}
# Distribuição das posições do modo Ameaças: nenhuma, uma, várias (ou mate).
THREAT_MIX = ((0, 0.3), (1, 0.4), (2, 0.3))
# Janelas em torno do rating tático para escolher itens do blunder check.
WINDOWS = (150, 300, 600, 10_000)
RECENT = 20


class CcatError(ValueError):
    pass


# ------------------------------------------------------------- ameaças ----

def threats(board: chess.Board) -> dict:
    """O que o adversário ganharia se fosse a vez dele.

    `pieces`: peças do lado a jogar (sem peões e rei) que o adversário captura
    com ganho pela troca estática; `mates`: lances do adversário que dariam mate.
    """
    if board.is_check():
        raise CcatError("Posição com o rei em xeque: a ameaça já aconteceu.")
    me = board.turn
    after = board.copy(stack=False)
    after.push(chess.Move.null())
    pieces = []
    for sq, pc in sorted(board.piece_map().items()):
        if pc.color != me or pc.piece_type in (chess.PAWN, chess.KING):
            continue
        gain = static_exchange(after, sq)
        if gain <= 0:
            continue
        attackers = [m for m in after.legal_moves if m.to_square == sq and after.is_capture(m)]
        pieces.append({
            "square": chess.square_name(sq),
            "piece": PIECE_PT[pc.piece_type],
            "value": PIECE_VALUES[pc.piece_type],
            "gain": gain,
            "attackers": [after.san(m) for m in attackers],
        })
    mates = []
    for m in list(after.legal_moves):
        san = after.san(m)
        after.push(m)
        if after.is_checkmate():
            mates.append(san)
        after.pop()
    return {"pieces": pieces, "mates": mates}


def _threat_category(t: dict) -> int:
    n = len(t["pieces"]) + (1 if t["mates"] else 0)
    return 0 if n == 0 else 1 if n == 1 and not t["mates"] else 2


def pick_threat_position(user_id: int, n: int) -> dict:
    """Posição de partida (dos puzzles) para o modo Ameaças, sem o rei em xeque.

    O tipo (nenhuma, uma ou várias ameaças) é sorteado, para a resposta não
    seguir um padrão. Semente = usuário + número de respostas.
    """
    rng = random.Random(f"{user_id}:threats:{n}")
    want = rng.choices([c for c, _ in THREAT_MIX], weights=[w for _, w in THREAT_MIX])[0]
    pool = load_puzzles()
    fallback = None
    for _ in range(600):
        p = rng.choice(pool)
        board = chess.Board(p["fen"])
        if board.is_check() or board.is_game_over():
            continue
        if fallback is None:
            fallback = p
        if _threat_category(threats(board)) == want:
            return _threat_public(p)
    if fallback is None:
        raise CcatError("Nenhuma posição disponível.")
    return _threat_public(fallback)


def _threat_public(p: dict) -> dict:
    board = chess.Board(p["fen"])
    return {
        "ref": p["id"],
        "fen": p["fen"],
        "last_move": p.get("last_move"),
        "user_color": "white" if board.turn == chess.WHITE else "black",
    }


def check_threats(s: Session, user_id: int, ref: str, marked: list[str], mate: bool,
                  now: datetime | None = None) -> dict:
    p = get_puzzle(ref)
    if p is None:
        raise CcatError("Posição não encontrada.")
    board = chess.Board(p["fen"])
    truth = threats(board)
    try:
        marked_set = {chess.square_name(chess.parse_square(sq)) for sq in marked}
    except ValueError as e:
        raise CcatError(f"Casa inválida: {e}") from e
    real = {x["square"] for x in truth["pieces"]}
    missed = sorted(real - marked_set)
    extra = sorted(marked_set - real)
    mate_ok = bool(mate) == bool(truth["mates"])
    correct = not missed and not extra and mate_ok
    recorded = _record(s, user_id, "threats", ref, correct,
                       {"missed": missed, "extra": extra, "mate_ok": mate_ok, "threats": len(real)}, now)
    return {
        "correct": correct,
        "missed": missed,
        "extra": extra,
        "mate_ok": mate_ok,
        "threats": truth,
        "recorded": recorded,
    }


# ------------------------------------------------------- blunder check ----

@lru_cache(maxsize=1)
def blunder_items() -> tuple[dict, ...]:
    if not BLUNDER_PATH.exists():
        return ()
    return tuple(json.loads(BLUNDER_PATH.read_text(encoding="utf-8"))["items"])


def reload_blunder_items() -> None:
    blunder_items.cache_clear()


def get_blunder_item(item_id: str) -> dict | None:
    return next((it for it in blunder_items() if it["id"] == item_id), None)


def _blunder_public(it: dict) -> dict:
    board = chess.Board(it["fen"])
    return {
        "id": it["id"],
        "fen": it["fen"],
        "move": it["move"],
        "san": it["san"],
        "rating": it["rating"],
        "user_color": "white" if board.turn == chess.WHITE else "black",
    }


def pick_blunder(s: Session, user_id: int, rating: float, now_n: int | None = None) -> dict | None:
    """Item ainda não respondido perto do rating tático (janela crescente).

    Seguro ou inseguro é sorteado (50%), com semente fixa até a próxima resposta.
    """
    done = _answered(s, user_id, "blunder")
    n = len(done) if now_n is None else now_n
    rng = random.Random(f"{user_id}:blunder:{n}")
    want_safe = rng.random() < 0.5
    pool = [it for it in blunder_items() if it["id"] not in done]
    if not pool:
        return None
    for safe in (want_safe, not want_safe):
        side = [it for it in pool if it["safe"] == safe]
        for w in WINDOWS:
            near = [it for it in side if abs(it["rating"] - rating) <= w]
            if near:
                near.sort(key=lambda it: it["id"])
                return _blunder_public(rng.choice(near))
    return None


def _apply(it: dict) -> chess.Board:
    board = chess.Board(it["fen"])
    board.push(chess.Move.from_uci(it["move"]))
    return board


def _verdict(it: dict) -> dict:
    """O que revelar depois da resposta: avaliação e a melhor linha."""
    return {
        "safe": it["safe"],
        "eval_before": it["eval_before"],
        "eval_after": it["eval_after"],
        "refutation_san": it.get("refutation_san"),
        "line_san": it.get("line_san", []),
    }


def answer_blunder(s: Session, user_id: int, item_id: str, safe: bool, now: datetime | None = None) -> dict:
    """1ª etapa: o jogador diz se o candidato é seguro.

    Acertar que é inseguro abre a 2ª etapa (achar a refutação): a resposta
    traz a posição depois do candidato, sem a refutação.
    """
    it = get_blunder_item(item_id)
    if it is None:
        raise CcatError("Item não encontrado.")
    correct = bool(safe) == it["safe"]
    refute = correct and not it["safe"]
    detail = {"answer": "safe" if safe else "unsafe", "truth": "safe" if it["safe"] else "unsafe"}
    recorded = _record(s, user_id, "blunder", item_id, correct, detail, now)
    out = {"correct": correct, "recorded": recorded, "refute": refute}
    if refute:
        board = _apply(it)
        out.update(fen=board.fen(), legal_moves=[m.uci() for m in board.legal_moves], is_check=board.is_check())
    else:
        out["verdict"] = _verdict(it)
    return out


def refute_blunder(s: Session, user_id: int, item_id: str, move: str, now: datetime | None = None) -> dict:
    """2ª etapa: o lance do adversário que castiga o candidato."""
    it = get_blunder_item(item_id)
    if it is None:
        raise CcatError("Item não encontrado.")
    if it["safe"]:
        raise CcatError("Este lance é seguro: não há refutação.")
    board = _apply(it)
    try:
        mv = chess.Move.from_uci(move)
    except ValueError as e:
        raise CcatError(f"Lance inválido: {move}") from e
    if mv not in board.legal_moves:
        raise CcatError(f"Lance ilegal: {move}")
    san = board.san(mv)
    board.push(mv)
    found = move in it["refutations"] or board.is_checkmate()
    row = s.scalar(select(CcatAttempt).where(
        CcatAttempt.user_id == user_id, CcatAttempt.mode == "blunder", CcatAttempt.ref == item_id))
    if row is not None and "refuted" not in (row.detail or {}):
        row.detail = {**(row.detail or {}), "refuted": found, "refutation_played": san}
        s.commit()
    return {"found": found, "played_san": san, "verdict": _verdict(it)}


# ------------------------------------------------------ registro/stats ----

def _answered(s: Session, user_id: int, mode: str) -> set[str]:
    return set(s.scalars(select(CcatAttempt.ref).where(CcatAttempt.user_id == user_id, CcatAttempt.mode == mode)))


def _record(s: Session, user_id: int, mode: str, ref: str, correct: bool, detail: dict,
            now: datetime | None) -> bool:
    """Grava a primeira resposta ao item. False se ele já tinha resposta."""
    exists = s.scalar(select(func.count()).select_from(CcatAttempt).where(
        CcatAttempt.user_id == user_id, CcatAttempt.mode == mode, CcatAttempt.ref == ref))
    if exists:
        return False
    s.add(CcatAttempt(user_id=user_id, mode=mode, ref=ref, correct=correct, detail=detail, at=now or utcnow()))
    s.commit()
    return True


def stats(s: Session, user_id: int) -> dict:
    out = {}
    for mode in MODES:
        rows = s.scalars(
            select(CcatAttempt).where(CcatAttempt.user_id == user_id, CcatAttempt.mode == mode)
            .order_by(CcatAttempt.at.desc(), CcatAttempt.id.desc())
        ).all()
        recent = rows[:RECENT]
        m = {
            "answered": len(rows),
            "correct": sum(r.correct for r in rows),
            "recent_accuracy": round(100 * sum(r.correct for r in recent) / len(recent)) if recent else None,
            "recent": [{"ref": r.ref, "correct": r.correct, "at": r.at.isoformat(), **(r.detail or {})} for r in rows[:10]],
        }
        if mode == "blunder":
            # Os dois erros possíveis: deixar passar o lance ruim e o alarme falso.
            m["missed"] = sum(1 for r in rows if (r.detail or {}).get("truth") == "unsafe" and not r.correct)
            m["false_alarms"] = sum(1 for r in rows if (r.detail or {}).get("truth") == "safe" and not r.correct)
            refuted = [r for r in rows if "refuted" in (r.detail or {})]
            m["refutations_found"] = sum(1 for r in refuted if r.detail["refuted"])
            m["refutations_tried"] = len(refuted)
            m["available"] = len(blunder_items())
        out[mode] = m
    return out


def answered_count(s: Session, user_id: int, mode: str) -> int:
    return len(_answered(s, user_id, mode))
