"""Adversário IA com força ajustável e estado de partida para o modo "Jogar".

Força do adversário:
* rating >= 1350: `UCI_LimitStrength` + `UCI_Elo` do próprio Stockfish
  (o Stockfish 16 não aceita UCI_Elo abaixo de 1320);
* rating < 1350: o Stockfish calcula os 5 melhores lances (MultiPV) e o
  adversário sorteia um deles com pesos que favorecem lances melhores. Quanto
  menor o rating, maior a "temperatura" e mais erros humanos ele comete.
"""

from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass

import chess
import chess.engine

from .engine import find_stockfish
from .winprob import score_to_cp

LIMIT_STRENGTH_MIN = 1350
FULL_STRENGTH = 3200  # "rating" que significa força máxima (drills de finais)


@dataclass
class GameState:
    fen: str
    turn: str  # "white" | "black"
    legal_moves: list[str]  # UCI
    is_check: bool
    is_over: bool
    result: str | None  # "1-0" | "0-1" | "1/2-1/2"
    reason: str | None  # checkmate, stalemate, ...

    def to_dict(self) -> dict:
        return asdict(self)


def game_state(board: chess.Board) -> GameState:
    outcome = board.outcome(claim_draw=True)
    reason = None
    if outcome is not None:
        reason = outcome.termination.name.lower()
    return GameState(
        fen=board.fen(),
        turn="white" if board.turn == chess.WHITE else "black",
        legal_moves=[m.uci() for m in board.legal_moves],
        is_check=board.is_check(),
        is_over=outcome is not None,
        result=outcome.result() if outcome else None,
        reason=reason,
    )


def board_from(fen: str, moves: list[str] | None = None) -> chess.Board:
    """Reconstrói o tabuleiro a partir do FEN inicial e dos lances (UCI).

    Usar a lista de lances (em vez de só o FEN atual) preserva o histórico
    para regras de repetição.
    """
    board = chess.Board(fen)
    for uci in moves or []:
        mv = chess.Move.from_uci(uci)
        if mv not in board.legal_moves:
            raise ValueError(f"Lance ilegal no histórico: {uci}")
        board.push(mv)
    return board


def temperature_for(rating: int) -> float:
    """Temperatura (em centipawns) da escolha aleatória para ratings baixos."""
    return 30.0 + max(0, LIMIT_STRENGTH_MIN - rating) * 0.4


def choose_weighted(
    candidates: list[tuple[chess.Move, float]], temperature: float, rng: random.Random
) -> chess.Move:
    """Sorteia um lance com pesos exp(-(melhor - eval) / T)."""
    best = max(cp for _, cp in candidates)
    weights = [math.exp(-(best - cp) / temperature) for _, cp in candidates]
    return rng.choices([m for m, _ in candidates], weights=weights, k=1)[0]


def engine_move(
    board: chess.Board,
    rating: int,
    engine_path: str | None = None,
    think_time: float = 0.3,
    rng: random.Random | None = None,
) -> chess.Move:
    """Escolhe o lance do adversário IA para a força `rating`."""
    rng = rng or random.Random()
    path = engine_path or find_stockfish()
    with chess.engine.SimpleEngine.popen_uci(path) as engine:
        if rating >= FULL_STRENGTH:
            return engine.play(board, chess.engine.Limit(time=think_time)).move
        if rating >= LIMIT_STRENGTH_MIN:
            engine.configure({"UCI_LimitStrength": True, "UCI_Elo": min(rating, 3190)})
            return engine.play(board, chess.engine.Limit(time=think_time)).move

        depth = 6 if rating < 1000 else 9
        infos = engine.analyse(board, chess.engine.Limit(depth=depth), multipv=5)
        candidates = [
            (info["pv"][0], score_to_cp(info["score"].pov(board.turn)))
            for info in infos
            if info.get("pv")
        ]
        if not candidates:
            return next(iter(board.legal_moves))
        # Nunca deixe passar um mate em 1 disponível: até iniciantes o veem.
        for mv, _ in candidates:
            board.push(mv)
            mate = board.is_checkmate()
            board.pop()
            if mate:
                return mv
        return choose_weighted(candidates, temperature_for(rating), rng)
