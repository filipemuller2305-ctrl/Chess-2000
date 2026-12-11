"""Puzzles "sem tática": achar um bom lance tranquilo numa posição sem combinação.

Treina o contrário dos puzzles táticos: resistir ao lance forçante (captura,
xeque) que parece ativo mas perde. Cada puzzle vem de uma partida real da base
do Lichess, na posição ANTES do erro que armou um puzzle tático: o lance da
partida é a armadilha que um humano de fato caiu.

Uma posição vira puzzle se, pela avaliação do Stockfish:

* o lado a jogar não está em xeque e a posição está equilibrada
  (|avaliação| ≤ `MAX_ABS_EVAL_CP`);
* o melhor lance é tranquilo (sem captura, xeque ou promoção) e a linha
  principal não muda o material em `QUIET_PLIES` meios-lances: não há tática;
* os lances bons (perda ≤ `GOOD_MAX_DROP` pontos de % de vitória) são no
  máximo `MAX_GOOD_FRACTION` dos lances legais (não serve qualquer lance) e
  nenhum deles é promoção;
* o lance da partida perde ≥ `TRAP_MIN_DROP` pontos;
* existe ao menos um lance forçante que perde ≥ `TRAP_MIN_DROP` pontos.

Todos os lances legais são avaliados na geração (`drops`), então conferir a
resposta não precisa da engine.
"""

from __future__ import annotations

from collections.abc import Callable

import chess

from .winprob import centipawns_to_win_pct
from .taxonomy import line_outcome

THEME = "Sem tática"
GOAL = "quiet"
TYPE = "quiet"

GOOD_MAX_DROP = 5.0  # mesmo limite da revisão (ACCEPT_MAX_DELTA_XP = 0,05)
TRAP_MIN_DROP = 15.0
IMPRECISE_MAX_DROP = TRAP_MIN_DROP  # entre bom e armadilha: "impreciso"
MAX_ABS_EVAL_CP = 250
MAX_GOOD_FRACTION = 0.5
MIN_LEGAL_MOVES = 8
QUIET_PLIES = 6
REFUTATION_PLIES = 4
# Incerteza do rating estimado (o rating vem do puzzle tático de origem).
RATING_RD = 150.0


def is_forcing(board: chess.Board, mv: chess.Move) -> bool:
    return board.is_capture(mv) or board.gives_check(mv) or mv.promotion is not None


def win(cp: float) -> float:
    """% de vitória (0–100) para quem tem a avaliação `cp`."""
    return centipawns_to_win_pct(cp) * 100


# Avalia a posição depois de cada lance: devolve (cp do ponto de vista de quem
# jogou o lance, linha a partir do lance em UCI).
MoveEvaluator = Callable[[chess.Board, chess.Move], tuple[float, list[str]]]


def build(
    puzzle_id: str,
    fen: str,
    game_move: str,
    best_pv: list[str],
    scores: dict[str, tuple[float, list[str]]],
    rating: int,
    track: int,
    url: str = "",
) -> dict | None:
    """Monta o puzzle a partir das avaliações, ou None se a posição não serve.

    `scores[uci] = (cp, linha)`: avaliação depois do lance, do ponto de vista
    de quem joga, e a linha que começa nesse lance. `best_pv` é a linha
    principal da posição (para checar que não há tática).
    """
    board = chess.Board(fen)
    color = board.turn
    legal = {m.uci(): m for m in board.legal_moves}
    if board.is_check() or len(legal) < MIN_LEGAL_MOVES or set(scores) != set(legal):
        return None
    if game_move not in legal:
        return None
    best_uci = max(scores, key=lambda u: (scores[u][0], u == (best_pv[:1] or [""])[0]))
    best_cp = scores[best_uci][0]
    if abs(best_cp) > MAX_ABS_EVAL_CP:
        return None
    best = legal[best_uci]
    if is_forcing(board, best):
        return None
    pv = [chess.Move.from_uci(u) for u in (best_pv if best_pv[:1] == [best_uci] else scores[best_uci][1])]
    delta, mate = line_outcome(board, pv, color, plies=QUIET_PLIES)
    if delta != 0 or mate:
        return None

    drops = {u: round(max(0.0, win(best_cp) - win(cp)), 1) for u, (cp, _) in scores.items()}
    good = sorted((u for u, d in drops.items() if d <= GOOD_MAX_DROP), key=lambda u: (drops[u], u))
    if len(good) > MAX_GOOD_FRACTION * len(legal):
        return None
    if any(legal[u].promotion for u in good):
        return None  # promover é o assunto da posição: não é "sem tática"
    if drops[game_move] < TRAP_MIN_DROP:
        return None
    traps = [u for u, d in drops.items() if d >= TRAP_MIN_DROP and is_forcing(board, legal[u])]
    if not traps:
        return None

    refutations = {
        u: line[:REFUTATION_PLIES] for u, (_, line) in scores.items() if drops[u] > GOOD_MAX_DROP and line
    }
    return {
        "id": "Q" + puzzle_id,
        "type": TYPE,
        "fen": fen,
        "last_move": None,
        "solution": [best_uci],
        "good": good,
        "drops": dict(sorted(drops.items())),
        "refutations": dict(sorted(refutations.items())),
        "game_move": game_move,
        "traps": sorted(traps, key=lambda u: (-drops[u], u)),
        "eval_cp": round(best_cp),
        "mate_in": None,
        "goal": GOAL,
        "themes": [THEME],
        "rating": rating,
        "rating_rd": RATING_RD,
        "track": track,
        "source": "lichess",
        "url": url,
    }


def analyze(
    evaluate_root: Callable[[chess.Board], tuple[float, list[str]]],
    evaluate_move: MoveEvaluator,
    puzzle_id: str,
    fen: str,
    game_move: str,
    rating: int,
    track: int,
    url: str = "",
    deep: MoveEvaluator | None = None,
) -> dict | None:
    """Avalia a posição com a engine (filtros baratos antes) e monta o puzzle.

    Com `deep`, os lances que decidem o puzzle (os bons, os imprecisos e o da
    partida) são reavaliados com mais profundidade antes da decisão final.
    """
    board = chess.Board(fen)
    if board.is_check() or board.legal_moves.count() < MIN_LEGAL_MOVES:
        return None
    try:
        gm = chess.Move.from_uci(game_move)
    except ValueError:
        return None
    if gm not in board.legal_moves:
        return None
    root_cp, root_pv = evaluate_root(board)
    if abs(root_cp) > MAX_ABS_EVAL_CP or not root_pv:
        return None
    if is_forcing(board, chess.Move.from_uci(root_pv[0])):
        return None
    gm_cp, gm_line = evaluate_move(board, gm)
    if win(root_cp) - win(gm_cp) < TRAP_MIN_DROP:
        return None
    scores = {game_move: (gm_cp, gm_line)}
    for mv in board.legal_moves:
        if mv != gm:
            scores[mv.uci()] = evaluate_move(board, mv)
    p = build(puzzle_id, fen, game_move, root_pv, scores, rating, track, url)
    if p is None or deep is None:
        return p
    recheck = {u for u, d in p["drops"].items() if d < TRAP_MIN_DROP} | {game_move}
    for u in recheck:
        scores[u] = deep(board, chess.Move.from_uci(u))
    return build(puzzle_id, fen, game_move, root_pv, scores, rating, track, url)


# ---------------------------------------------------------------- resposta --

def _san_line(board: chess.Board, ucis: list[str]) -> list[str]:
    b = board.copy(stack=False)
    out = []
    for u in ucis:
        mv = chess.Move.from_uci(u)
        if mv not in b.legal_moves:
            break
        out.append(b.san(mv))
        b.push(mv)
    return out


def verdict(drop: float) -> str:
    if drop <= GOOD_MAX_DROP:
        return "good"
    return "imprecise" if drop < IMPRECISE_MAX_DROP else "bad"


def feedback(puzzle: dict, move_uci: str) -> dict:
    """Explicação do lance. Só revela os lances bons quando o jogador acertou."""
    board = chess.Board(puzzle["fen"])
    mv = chess.Move.from_uci(move_uci)
    drop = puzzle["drops"].get(move_uci, 100.0)
    out = {
        "verdict": verdict(drop),
        "drop": drop,
        "san": board.san(mv),
        "forcing": is_forcing(board, mv),
        "line_san": _san_line(board, puzzle.get("refutations", {}).get(move_uci, [])),
    }
    if out["verdict"] == "good":
        best = puzzle["solution"][0]
        gm = puzzle["game_move"]
        out["best_san"] = board.san(chess.Move.from_uci(best))
        out["good_san"] = [board.san(chess.Move.from_uci(u)) for u in puzzle["good"] if u != move_uci][:4]
        out["game_san"] = board.san(chess.Move.from_uci(gm))
        out["game_drop"] = puzzle["drops"][gm]
        out["game_line_san"] = _san_line(board, puzzle.get("refutations", {}).get(gm, []))
    return out
