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

@dataclass(frozen=True)
class Drill:
    id: str
    track: int
    title: str
    fen: str
    goal: str  # "mate" | "promote" | "draw" | "win"
    max_moves: int
    hint: str

    def to_dict(self) -> dict:
        d = asdict(self)
        board = chess.Board(self.fen)
        d["user_color"] = "white" if board.turn == chess.WHITE else "black"
        d["goal_text"] = GOAL_TEXT[self.goal].format(n=self.max_moves)
        return d


GOAL_TEXT = {
    "mate": "Dê xeque-mate em até {n} lances.",
    "promote": "Promova um peão (e mantenha a nova dama) em até {n} lances.",
    "draw": "Segure o empate por {n} lances.",
    "win": "Ganhe todo o material do adversário ou dê mate em até {n} lances.",
}

DRILLS: list[Drill] = [
    Drill("D01", 1, "Mate de Dama e Rei contra Rei", "8/8/8/4k3/8/8/8/3QK3 w - - 0 1",
          "mate", 15, "Use a dama para encurralar o rei (em 'caixa') e traga o seu rei para ajudar. Cuidado com o afogamento!"),
    Drill("D02", 1, "Mate de Torre e Rei contra Rei", "8/8/8/4k3/8/8/8/R3K3 w - - 0 1",
          "mate", 30, "Corte o rei com a torre, aproxime o seu rei em oposição e empurre-o até a borda."),
    Drill("D03", 1, "Regra do quadrado (defesa)", "7K/8/8/8/P7/4k3/8/8 b - - 0 1",
          "draw", 10, "Entre no quadrado do peão (a4–d4–d8–a8) e alcance-o antes da promoção."),
    Drill("D04", 2, "Oposição: Rei e Peão contra Rei (vencer)", "8/8/8/3k4/8/8/3PK3/8 w - - 0 1",
          "promote", 25, "Ganhe a oposição e coloque o seu rei à frente do peão antes de avançá-lo."),
    Drill("D05", 2, "Oposição: Rei contra Rei e Peão (empatar)", "8/8/4k3/8/4PK2/8/8/8 b - - 0 1",
          "draw", 25, "Fique na frente do peão e responda tomando a oposição quando o rei branco se aproximar."),
    Drill("D06", 3, "Torre e peão contra torre: rei cortado", "8/8/k7/8/8/8/r3PK2/1R6 w - - 0 1",
          "promote", 40, "A torre na coluna b corta o rei preto: avance com o rei à frente do peão e use a torre para bloquear os xeques."),
    Drill("D07", 4, "Posição de Lucena", "1K1k4/1P6/8/8/8/8/r7/2R5 w - - 0 1",
          "promote", 30, "Construa a 'ponte': torre na 4ª fileira para bloquear os xeques laterais."),
    Drill("D08", 4, "Posição de Philidor", "4k3/7R/r7/4PK2/8/8/8/8 b - - 0 1",
          "draw", 30, "Torre na sua 3ª fileira; quando o peão avançar, passe a dar xeques por trás."),
    Drill("D09", 5, "Regra de Tarrasch: torre atrás do peão passado", "r7/8/7k/8/P7/8/2K5/R7 w - - 0 1",
          "promote", 40, "A torre fica atrás do peão passado: ele ganha força a cada avanço."),
    Drill("D10", 6, "Dama contra Torre", "3k4/8/8/8/8/8/2r5/4K2Q w - - 0 1",
          "win", 50, "Evite garfos da torre; use xeques e zugzwang para separar torre e rei."),
]


def get_drill(drill_id: str) -> Drill | None:
    return next((d for d in DRILLS if d.id == drill_id), None)


def _queens(board: chess.Board, color: chess.Color) -> int:
    return len(board.pieces(chess.QUEEN, color))


@dataclass
class DrillStatus:
    state: str  # "playing" | "success" | "failed"
    message: str
    user_moves: int


def judge_drill(drill: Drill, board: chess.Board, user_moves: int) -> DrillStatus:
    """Avalia se o objetivo do drill foi cumprido (após a resposta da engine)."""
    start = chess.Board(drill.fen)
    user = start.turn
    opp = not user
    outcome = board.outcome(claim_draw=True)

    def st(state: str, msg: str) -> DrillStatus:
        return DrillStatus(state, msg, user_moves)

    if outcome and outcome.winner == opp:
        return st("failed", "Você levou mate.")

    if drill.goal == "draw":
        if _queens(board, opp) > _queens(start, opp):
            return st("failed", "O adversário promoveu o peão.")
        if outcome and outcome.winner is None:
            return st("success", "Empate garantido!")
        if user_moves >= drill.max_moves:
            return st("success", f"Você segurou {drill.max_moves} lances.")
        return st("playing", "")

    if outcome and outcome.winner == user:
        return st("success", "Xeque-mate!")
    if outcome:
        return st("failed", "A partida terminou empatada.")

    if drill.goal == "promote" and _queens(board, user) > _queens(start, user):
        return st("success", "Peão promovido e dama mantida!")
    opp_material = any(
        p.color == opp and p.piece_type != chess.KING for p in board.piece_map().values()
    )
    if drill.goal == "win" and not opp_material:
        return st("success", "O adversário ficou só com o rei!")
    if drill.goal == "promote" and not board.pieces(chess.PAWN, user):
        return st("failed", "Você perdeu o peão.")
    if user_moves >= drill.max_moves:
        return st("failed", f"Limite de {drill.max_moves} lances atingido.")
    return st("playing", "")
