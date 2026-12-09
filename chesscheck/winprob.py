"""Conversão de avaliações da engine em probabilidade de vitória (Win%).

Seção 4.1 da especificação:

    Win% = 1 / (1 + 10^(-eval/400))

Mates forçados recebem Win% = 1.0 (a favor) ou 0.0 (contra).
"""

from __future__ import annotations

import math

import chess.engine

# Valor em centipawns usado para representar mate. Mates mais curtos recebem
# valores maiores para preservar a ordenação entre lances (M1 > M5).
MATE_CP = 10_000


def centipawns_to_win_pct(eval_cp: float) -> float:
    """Converte centipawns (ponto de vista de quem joga) em Win% no intervalo [0, 1]."""
    if eval_cp >= MATE_CP - 1_000:
        return 1.0
    if eval_cp <= -(MATE_CP - 1_000):
        return 0.0
    return 1.0 / (1.0 + math.pow(10, -eval_cp / 400.0))


def score_to_cp(score: chess.engine.Score) -> float:
    """Converte um `chess.engine.Score` em centipawns, mapeando mate para ±MATE_CP."""
    if score.is_mate():
        mate = score.mate()
        assert mate is not None
        if mate == 0:
            # MateGiven (mate já aplicado) vs Mate(-0) (já levou mate).
            return float(MATE_CP) if score > chess.engine.Cp(0) else float(-MATE_CP)
        if mate > 0:
            return float(MATE_CP - mate)
        return float(-MATE_CP - mate)  # mate < 0: -MATE_CP + |mate|
    cp = score.score()
    assert cp is not None
    return float(cp)
