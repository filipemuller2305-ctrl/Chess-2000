"""Classificação de lances por perda de pontos esperados (ΔXP).

Implementa a Seção 4.2/4.3 da especificação. Todas as avaliações são
expressas do ponto de vista de QUEM JOGOU o lance (não das Brancas): sem
isso, um lance das Pretas seria classificado com o sinal invertido.

Ajustes em relação ao pseudocódigo da especificação (ver README):

* `Best` exige que o lance jogado seja o primeiro lance da engine (ou
  ΔXP == 0), conforme a tabela 4.3.
* `Great Move` e `Miss` são de fato emitidos (o código de referência nunca
  os produzia). `Great` exige que a 2ª melhor alternativa seja ≥ 0.10 Win%
  pior; `Miss` exige uma oportunidade perdida (erro do oponente no lance
  anterior ou mate disponível) e 0.15 < ΔXP ≤ 0.30.
* Pequenas melhorias aparentes (ruído de profundidade) são truncadas em 0.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import chess

from .winprob import MATE_CP, centipawns_to_win_pct

# Limiares de ΔXP (fração de Win%, não porcentagem).
BRILLIANT_MAX = 0.01
GREAT_MAX = 0.02
EXCELLENT_MAX = 0.02
GOOD_MAX = 0.05
INACCURACY_MAX = 0.10
MISTAKE_MAX = 0.20
MISS_MIN = 0.15
MISS_MAX = 0.30
# Diferença mínima entre o melhor e o 2º melhor lance para "lance único".
ONLY_MOVE_GAP = 0.10
# Sacrifício: perda líquida de material mínima (1 ponto = peão). 2 = qualidade.
SACRIFICE_MIN_LOSS = 2

SYMBOLS = {
    "Brilliant": "!!",
    "Great": "!",
    "Best": "☆",
    "Excellent": "👍",
    "Good": "✓",
    "Book": "📖",
    "Inaccuracy": "?!",
    "Mistake": "?",
    "Miss": "✖",
    "Blunder": "??",
}

PIECE_VALUES = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
    chess.KING: 0,
}


@dataclass
class Classification:
    label: str
    symbol: str
    delta_xp: float
    win_pct_best: float
    win_pct_played: float

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# Detecção de sacrifício (Static Exchange Evaluation)
# ---------------------------------------------------------------------------

def _piece_value(board: chess.Board, square: chess.Square) -> int:
    piece = board.piece_at(square)
    return PIECE_VALUES[piece.piece_type] if piece else 0


def static_exchange(board: chess.Board, square: chess.Square) -> int:
    """Ganho material máximo do lado a jogar ao iniciar trocas em `square`.

    Usa apenas lances legais (respeita cravadas e raios-X) e sempre captura
    com a peça de menor valor. O resultado é ≥ 0: o lado pode não capturar.
    """
    captures = [
        m for m in board.legal_moves if m.to_square == square and board.is_capture(m)
    ]
    if not captures:
        return 0
    move = min(captures, key=lambda m: _piece_value(board, m.from_square))
    gained = _piece_value(board, square)
    if move.promotion:
        gained += PIECE_VALUES[move.promotion] - 1
    board.push(move)
    try:
        reply = static_exchange(board, square)
    finally:
        board.pop()
    return max(0, gained - reply)


def is_sacrifice(board_before: chess.Board, move: chess.Move) -> bool:
    """True se o lance entrega material limpo (≥ qualidade) ao oponente.

    Considera a peça movida e qualquer peça (não-peão) do jogador que fique
    capturável com ganho para o oponente após o lance.
    """
    mover = board_before.turn
    captured = 0
    if board_before.is_en_passant(move):
        captured = 1
    elif board_before.is_capture(move):
        captured = _piece_value(board_before, move.to_square)

    board = board_before.copy(stack=False)
    board.push(move)
    if board.is_checkmate():
        return False

    net_loss = _worst_loss(board, mover, include_pawn_at=move.to_square) - captured

    # Material que já estava pendurado antes do lance não conta como
    # sacrifício: compara com a mesma medida na posição anterior (lance nulo).
    baseline = 0
    if not board_before.is_check():
        before = board_before.copy(stack=False)
        before.push(chess.Move.null())
        baseline = _worst_loss(before, mover)

    return net_loss >= SACRIFICE_MIN_LOSS and net_loss - baseline >= SACRIFICE_MIN_LOSS


def _worst_loss(
    board: chess.Board, owner: chess.Color, include_pawn_at: chess.Square | None = None
) -> int:
    """Maior ganho do lado a jogar capturando alguma peça de `owner`."""
    worst = 0
    for square, piece in board.piece_map().items():
        if piece.color != owner or piece.piece_type == chess.KING:
            continue
        if piece.piece_type == chess.PAWN and square != include_pawn_at:
            continue
        worst = max(worst, static_exchange(board, square))
    return worst


# ---------------------------------------------------------------------------
# Classificação
# ---------------------------------------------------------------------------

def classify_move(
    eval_best_cp: float,
    eval_played_cp: float,
    *,
    is_best_move: bool = False,
    is_sacrifice: bool = False,
    is_book: bool = False,
    eval_second_best_cp: float | None = None,
    opponent_last_delta_xp: float | None = None,
) -> Classification:
    """Classifica um lance.

    Args:
        eval_best_cp: avaliação após o melhor lance da engine (POV de quem jogou).
        eval_played_cp: avaliação após o lance jogado (POV de quem jogou).
        is_best_move: o lance jogado é o 1º lance da engine.
        is_sacrifice: o lance entrega material limpo (ver `is_sacrifice`).
        is_book: o lance está no livro de aberturas.
        eval_second_best_cp: avaliação do 2º melhor lance (MultiPV 2), se houver.
        opponent_last_delta_xp: ΔXP do lance anterior do oponente, para `Miss`.
    """
    win_best = centipawns_to_win_pct(eval_best_cp)
    win_played = centipawns_to_win_pct(eval_played_cp)
    if is_best_move:
        win_played = max(win_played, win_best)
    delta = round(max(0.0, win_best - win_played), 4)

    def result(label: str) -> Classification:
        return Classification(
            label=label,
            symbol=SYMBOLS[label],
            delta_xp=delta,
            win_pct_best=round(win_best * 100, 2),
            win_pct_played=round(win_played * 100, 2),
        )

    if is_book:
        return result("Book")

    if is_sacrifice and delta <= BRILLIANT_MAX and win_played >= 0.5:
        return result("Brilliant")

    if eval_second_best_cp is not None and delta <= GREAT_MAX:
        win_second = centipawns_to_win_pct(eval_second_best_cp)
        if win_best - win_second >= ONLY_MOVE_GAP:
            return result("Great")

    # Permitir um mate forçado que o melhor lance evitava é sempre Blunder,
    # mesmo quando a posição já estava perdida (Win% quase 0 nos dois casos).
    mate_threshold = -(MATE_CP - 1_000)
    if eval_played_cp <= mate_threshold < eval_best_cp:
        return result("Blunder")

    if is_best_move or delta == 0.0:
        return result("Best")
    if delta <= EXCELLENT_MAX:
        return result("Excellent")
    if delta <= GOOD_MAX:
        return result("Good")
    if delta <= INACCURACY_MAX:
        return result("Inaccuracy")

    missed_opportunity = (
        opponent_last_delta_xp is not None and opponent_last_delta_xp > INACCURACY_MAX
    ) or (eval_best_cp >= MATE_CP - 1_000 and eval_played_cp < MATE_CP - 1_000)
    if missed_opportunity and MISS_MIN < delta <= MISS_MAX:
        return result("Miss")

    if delta <= MISTAKE_MAX:
        return result("Mistake")
    return result("Blunder")
