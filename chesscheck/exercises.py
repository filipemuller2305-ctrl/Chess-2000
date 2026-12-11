"""Exercícios: puzzles táticos (gerados e verificados pelo Stockfish) e drills
de finais jogados contra a engine em força máxima."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

import chess

from . import quiet

DATA_DIR = Path(__file__).resolve().parent / "data"


# --------------------------------------------------------------- puzzles ---

LOCAL_PATH = DATA_DIR / "puzzles.json"
# Gerado por scripts/import_lichess_puzzles.py (opcional).
LICHESS_PATH = DATA_DIR / "lichess_puzzles.json"
# Gerado por scripts/generate_quiet_puzzles.py (opcional): puzzles "sem tática".
QUIET_PATH = DATA_DIR / "quiet_puzzles.json"


# Rating estimado dos puzzles locais (sem rating próprio): o meio da trilha.
TRACK_MIDPOINT = {1: 900, 2: 1100, 3: 1300, 4: 1500, 5: 1700, 6: 1900}
# Incerteza do rating do puzzle (Glicko RD): o Lichess publica ≤ 80 nos
# puzzles importados; a estimativa por trilha é bem mais incerta.
LICHESS_PUZZLE_RD = 80.0
LOCAL_PUZZLE_RD = 150.0


def puzzle_rating(p: dict) -> float:
    return float(p.get("rating") or TRACK_MIDPOINT.get(p.get("track"), 1500))


def puzzle_rd(p: dict) -> float:
    if p.get("rating_rd"):
        return float(p["rating_rd"])
    return LICHESS_PUZZLE_RD if p.get("rating") else LOCAL_PUZZLE_RD


def is_quiet(p: dict) -> bool:
    return p.get("type") == quiet.TYPE


def _goal(p: dict) -> str:
    """mate | material (puzzles locais) | advantage | equality (Lichess)."""
    return p.get("goal") or ("mate" if p.get("mate_in") else "material")


@lru_cache(maxsize=1)
def load_puzzles() -> list[dict]:
    """Puzzles locais (gerados pelo Stockfish) + os do Lichess e os "sem
    tática", se os arquivos existirem."""
    puzzles: list[dict] = []
    if LOCAL_PATH.exists():
        puzzles += json.loads(LOCAL_PATH.read_text(encoding="utf-8"))
    for path in (LICHESS_PATH, QUIET_PATH):
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            puzzles += data["puzzles"] if isinstance(data, dict) else data
    seen: set[str] = set()
    out = []
    for p in puzzles:
        if p["id"] in seen:
            continue
        seen.add(p["id"])
        out.append({**p, "goal": _goal(p), "source": p.get("source", "local")})
    return out


@lru_cache(maxsize=1)
def _puzzle_index() -> dict[str, dict]:
    return {p["id"]: p for p in load_puzzles()}


def get_puzzle(puzzle_id: str) -> dict | None:
    return _puzzle_index().get(puzzle_id)


def reload_puzzles() -> None:
    """Esquece o cache (testes ou depois de importar puzzles novos)."""
    load_puzzles.cache_clear()
    _puzzle_index.cache_clear()


def public_puzzle(p: dict) -> dict:
    """Puzzle sem a solução (para não entregar a resposta ao cliente)."""
    board = chess.Board(p["fen"])
    return {
        "id": p["id"],
        "track": p["track"],
        "themes": p["themes"],
        "fen": p["fen"],
        "last_move": p.get("last_move"),
        "user_color": "white" if board.turn == chess.WHITE else "black",
        "user_moves": (len(p["solution"]) + 1) // 2,
        "mate_in": p.get("mate_in"),
        "goal": p.get("goal") or _goal(p),
        "rating": round(puzzle_rating(p)),
        "rating_estimated": not p.get("rating") or bool(p.get("rating_rd")),
        "type": p.get("type", "tactic"),
        "source": p.get("source", "local"),
    }


@dataclass
class PuzzleResult:
    correct: bool
    done: bool
    fen: str  # posição após o lance do usuário e a resposta do oponente
    reply: str | None  # resposta do oponente (UCI)
    next_step: int
    solution_move: str | None  # lance correto (apenas quando errou)
    feedback: dict | None = None  # puzzles "sem tática": explicação do lance

    def to_dict(self) -> dict:
        return asdict(self)


def check_puzzle_move(puzzle: dict, step: int, move_uci: str) -> PuzzleResult:
    """Confere o lance do usuário no passo `step` (índice par da solução).

    Aceita o lance da solução ou qualquer lance que dê xeque-mate. Nos puzzles
    "sem tática", aceita qualquer lance bom (avaliado na geração).
    """
    solution: list[str] = puzzle["solution"]
    if is_quiet(puzzle):
        return _check_quiet(puzzle, step, move_uci)
    if step < 0 or step >= len(solution) or step % 2:
        raise ValueError("Passo inválido para este exercício.")
    board = chess.Board(puzzle["fen"])
    for uci in solution[:step]:
        board.push(chess.Move.from_uci(uci))
    move = chess.Move.from_uci(move_uci)
    if move not in board.legal_moves:
        raise ValueError(f"Lance ilegal: {move_uci}")

    expected = solution[step]
    board.push(move)
    mates = board.is_checkmate()
    if move_uci != expected and not mates:
        board.pop()
        return PuzzleResult(False, False, board.fen(), None, step, expected)

    done = mates or step + 1 >= len(solution)
    reply = None
    if not done:
        reply = solution[step + 1]
        board.push(chess.Move.from_uci(reply))
        done = step + 2 >= len(solution)
    return PuzzleResult(True, done, board.fen(), reply, step + 2, None)


def _check_quiet(puzzle: dict, step: int, move_uci: str) -> PuzzleResult:
    if step != 0:
        raise ValueError("Passo inválido para este exercício.")
    board = chess.Board(puzzle["fen"])
    try:
        move = chess.Move.from_uci(move_uci)
    except ValueError as e:
        raise ValueError(f"Lance inválido: {move_uci}") from e
    if move not in board.legal_moves:
        raise ValueError(f"Lance ilegal: {move_uci}")
    fb = quiet.feedback(puzzle, move_uci)
    if fb["verdict"] != "good":
        return PuzzleResult(False, False, board.fen(), None, 0, puzzle["solution"][0], fb)
    board.push(move)
    return PuzzleResult(True, True, board.fen(), None, 2, None, fb)


# ----------------------------------------------------------------- drills ---
# Os finais ficam em `endgames.py` (currículo por unidades); os nomes abaixo
# continuam disponíveis aqui por compatibilidade.

from .endgames import (  # noqa: E402
    DRILLS,
    GOAL_TEXT,
    UNITS,
    Drill,
    DrillStatus,
    get_drill,
    judge_drill,
)

# Profundidade da avaliação feita após cada resposta da engine nos drills.
DRILL_EVAL_DEPTH = 14


def drill_eval(board: chess.Board, user: chess.Color) -> float | None:
    """Avaliação da posição (do ponto de vista do jogador) para o juiz do drill."""
    if board.is_game_over(claim_draw=True):
        return None
    from .engine import Analyzer

    with Analyzer(depth=DRILL_EVAL_DEPTH) as az:
        ev = az.evaluate(board, multipv=1)
    return ev.eval_cp if board.turn == user else -ev.eval_cp
