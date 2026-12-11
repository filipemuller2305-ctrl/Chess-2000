"""Análise completa de partidas (fluxo da Seção 1, etapas 1 a 4)."""

from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

import chess
import chess.pgn

from .classifier import GOOD_MAX, Classification, classify_move, is_sacrifice
from .engine import Analyzer, PositionEval
from .openings import book_match
from .taxonomy import LINE_PLIES, classify_error

# Rótulos que recebem a taxonomia de erro.
TAGGED_LABELS = {"Mistake", "Blunder", "Miss"}

# Limite usado no cálculo de CPL para que mates não distorçam a média.
CPL_CAP = 1000


@dataclass
class MoveAnalysis:
    ply: int
    move_number: int
    color: str  # "white" | "black"
    san: str
    uci: str
    fen_before: str
    fen_after: str
    eval_before: float  # POV de quem jogou
    eval_after: float  # POV de quem jogou
    eval_white_after: float  # POV das Brancas (para a barra de avaliação)
    best_engine_move: str | None  # SAN
    pv_line: list[str]  # SAN, a partir de fen_before
    cp_loss: float
    classification: Classification
    opening: str | None = None
    # Dados usados pela revisão espaçada (cards de erro).
    best_engine_uci: str | None = None
    pv_uci: list[str] = field(default_factory=list)
    eval_second_best: float | None = None  # POV de quem jogou
    refutation_uci: list[str] = field(default_factory=list)  # linha após o lance
    # Taxonomia do erro (Mistake, Blunder e Miss): ver chesscheck/taxonomy.py.
    tags: dict | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["classification"] = self.classification.to_dict()
        return d


@dataclass
class SideSummary:
    moves: int = 0
    acpl: float = 0.0
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def blunders(self) -> int:
        return self.counts.get("Blunder", 0)


@dataclass
class GameAnalysis:
    headers: dict[str, str]
    moves: list[MoveAnalysis]
    white: SideSummary
    black: SideSummary
    turning_point_ply: int | None

    def to_dict(self) -> dict:
        return {
            "headers": self.headers,
            "moves": [m.to_dict() for m in self.moves],
            "summary": {
                "white": {**asdict(self.white), "blunders": self.white.blunders},
                "black": {**asdict(self.black), "blunders": self.black.blunders},
            },
            "turning_point_ply": self.turning_point_ply,
        }


def _clamp(cp: float) -> float:
    return max(-CPL_CAP, min(CPL_CAP, cp))


def _san_line(board: chess.Board, moves: list[chess.Move], limit: int = 8) -> list[str]:
    b = board.copy(stack=False)
    out: list[str] = []
    for mv in moves[:limit]:
        if mv not in b.legal_moves:
            break
        out.append(b.san(mv))
        b.push(mv)
    return out


def parse_pgn(pgn_text: str) -> chess.pgn.Game:
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    if game is None:
        raise ValueError("PGN inválido ou vazio.")
    if game.errors:
        raise ValueError(f"PGN inválido: {game.errors[0]}")
    return game


def analyze_game(
    pgn_text: str,
    analyzer: Analyzer,
    progress: Callable[[int, int], None] | None = None,
) -> GameAnalysis:
    """Analisa todos os lances de uma partida em PGN.

    Cada posição é avaliada uma única vez (MultiPV 2). A avaliação do lance
    jogado é o negativo da avaliação da posição seguinte (POV do oponente).
    """
    game = parse_pgn(pgn_text)
    board = game.board()
    mainline = list(game.mainline_moves())

    boards = [board.copy(stack=False)]
    for mv in mainline:
        board.push(mv)
        boards.append(board.copy(stack=False))

    evals: list[PositionEval] = []
    for i, b in enumerate(boards):
        evals.append(analyzer.evaluate(b))
        if progress:
            progress(i + 1, len(boards))

    results: list[MoveAnalysis] = []
    sides = {chess.WHITE: SideSummary(), chess.BLACK: SideSummary()}
    loss_totals = {chess.WHITE: 0.0, chess.BLACK: 0.0}
    san_history: list[str] = []
    in_book = True
    prev_delta: float | None = None

    for i, mv in enumerate(mainline):
        before, after = boards[i], boards[i + 1]
        ev_before, ev_after = evals[i], evals[i + 1]
        mover = before.turn
        san = before.san(mv)
        san_history.append(san)

        best_cp = ev_before.eval_cp
        played_cp = -ev_after.eval_cp
        is_best = ev_before.best_move == mv
        if is_best:
            played_cp = best_cp

        opening = None
        if in_book:
            match = book_match(san_history)
            if match:
                opening = f"{match[0]} {match[1]}"
            else:
                in_book = False

        second_cp = ev_before.second_best_cp
        if second_cp is not None and ev_before.second_best_move == mv:
            second_cp = None  # o lance jogado é o 2º; "lance único" não se aplica

        cls = classify_move(
            best_cp,
            played_cp,
            is_best_move=is_best,
            is_sacrifice=is_sacrifice(before, mv),
            eval_second_best_cp=second_cp,
            opponent_last_delta_xp=prev_delta,
        )
        # O ECO completo tem aberturas ruins (1.e4 e5 2.Qh5): "Teoria" só se o
        # lance não perder mais que um lance "Bom".
        if opening is not None and cls.delta_xp <= GOOD_MAX:
            cls = classify_move(best_cp, played_cp, is_best_move=is_best, is_book=True)
        prev_delta = cls.delta_xp

        cp_loss = max(0.0, _clamp(best_cp) - _clamp(played_cp))
        side = sides[mover]
        side.moves += 1
        side.counts[cls.label] = side.counts.get(cls.label, 0) + 1
        loss_totals[mover] += cp_loss

        pv_uci = [m.uci() for m in ev_before.pv[:8]]
        refutation_uci = [m.uci() for m in ev_after.pv[:8]]
        tags = None
        if cls.label in TAGGED_LABELS:
            # Linhas truncadas escondem a tática: completa antes de classificar.
            pv_uci = [m.uci() for m in analyzer.extend_line(before, ev_before.pv[:8], LINE_PLIES)]
            refutation_uci = [m.uci() for m in analyzer.extend_line(after, ev_after.pv[:8], LINE_PLIES)]
            tags = classify_error(
                before.fen(), mv.uci(), pv_uci, refutation_uci, best_cp, played_cp
            ).to_dict()

        results.append(
            MoveAnalysis(
                ply=i + 1,
                move_number=before.fullmove_number,
                color="white" if mover == chess.WHITE else "black",
                san=san,
                uci=mv.uci(),
                fen_before=before.fen(),
                fen_after=after.fen(),
                eval_before=best_cp,
                eval_after=played_cp,
                eval_white_after=played_cp if mover == chess.WHITE else -played_cp,
                best_engine_move=before.san(ev_before.best_move)
                if ev_before.best_move
                else None,
                pv_line=_san_line(before, ev_before.pv),
                cp_loss=round(cp_loss, 1),
                classification=cls,
                opening=opening,
                best_engine_uci=ev_before.best_move.uci() if ev_before.best_move else None,
                pv_uci=pv_uci,
                eval_second_best=ev_before.second_best_cp,
                refutation_uci=refutation_uci,
                tags=tags,
            )
        )

    for color, side in sides.items():
        side.acpl = round(loss_totals[color] / side.moves, 1) if side.moves else 0.0

    turning = max(results, key=lambda m: m.classification.delta_xp, default=None)
    turning_ply = (
        turning.ply if turning and turning.classification.delta_xp > 0.10 else None
    )

    return GameAnalysis(
        headers=dict(game.headers),
        moves=results,
        white=sides[chess.WHITE],
        black=sides[chess.BLACK],
        turning_point_ply=turning_ply,
    )
