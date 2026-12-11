"""Taxonomia de erros: fase, tipo e motivos táticos de um lance ruim.

Tudo aqui é calculado sem engine, a partir de dados que a análise já tem:
a posição, o lance jogado, a linha da engine (o que deveria ter sido jogado) e
a refutação (a melhor resposta do adversário depois do erro).

Os códigos (`phase`, `kind`, `motifs`) são estáveis: ficam gravados nos cards.
Os rótulos em português ficam em `*_PT` e podem mudar sem quebrar nada.
Mudou alguma regra? Aumente `TAXONOMY_VERSION`: cards com versão antiga podem
ser reclassificados (`review.retag_cards`).

Tipos (`kind`), em ordem de prioridade:

* `tactical_defensive`: o lance permitiu uma tática do adversário (mate,
  peça pendurada ou perda de material forçada).
* `tactical_offensive`: o jogador perdeu uma tática (mate ou ganho de material).
* `conversion`: a posição estava ganha (Win% ≥ 80) e deixou de estar (< 75),
  sem tática curta envolvida.
* `calculation`: perdeu 2 peões ou mais de avaliação sem tática em 6 meios-lances:
  a consequência aparece numa linha mais longa.
* `positional`: nenhum dos anteriores (perda pequena, sem tática).

Fases (inspiradas no divisor de fases do Lichess):

* `endgame`: no máximo 6 peças (cavalos, bispos, torres e damas, somando os lados).
* `opening`: mais de 10 peças, as duas primeiras fileiras ainda cheias (≥ 4 peças
  na fileira de trás de cada lado) e até o lance 15.
* `middlegame`: o resto.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, field

import chess

from .classifier import PIECE_VALUES, static_exchange
from .coach_offline import describe_move, hanging_after
from .winprob import MATE_CP, centipawns_to_win_pct

TAXONOMY_VERSION = 1

# Ganho/perda de material (em peões) que caracteriza uma tática.
MATERIAL_SWING = 2
# Quantos meios-lances da linha são examinados.
LINE_PLIES = 6
# "Estava ganho": Win% ≥ 80 (~+2,5). "Deixou de estar": Win% < 75 (~+1,9).
WINNING_PCT = 0.80
NOT_WINNING_PCT = 0.75
# Perda de avaliação (centipawns, limitada a ±1000) que, sem tática curta,
# caracteriza erro de cálculo em vez de erro posicional.
CALCULATION_LOSS_CP = 200
CP_CAP = 1000
MATE_LIMIT = MATE_CP - 1_000

PHASES = ("opening", "middlegame", "endgame")
KINDS = ("tactical_defensive", "tactical_offensive", "conversion", "calculation", "positional")
MOTIFS = ("mate", "hanging_piece", "fork", "discovered_attack", "promotion", "capture", "material")

PHASE_PT = {"opening": "Abertura", "middlegame": "Meio-jogo", "endgame": "Final"}
KIND_PT = {
    "tactical_defensive": "Permitiu uma tática",
    "tactical_offensive": "Perdeu uma tática",
    "conversion": "Deixou escapar a vantagem",
    "calculation": "Erro de cálculo (linha longa)",
    "positional": "Posicional",
}
MOTIF_PT = {
    "mate": "Mate",
    "hanging_piece": "Peça pendurada",
    "fork": "Garfo / duplo ataque",
    "discovered_attack": "Ataque descoberto",
    "promotion": "Promoção",
    "capture": "Peça desprotegida",
    "material": "Combinação de material",
}

# Conceito do Coach offline -> código de motivo.
_CONCEPT_MOTIF = {
    "Xeque-mate": "mate",
    "Garfo de cavalo": "fork",
    "Duplo ataque": "fork",
    "Ataque descoberto": "discovered_attack",
    "Promoção": "promotion",
    "Captura de peça desprotegida": "capture",
}

# Temas dos puzzles locais -> código de motivo (para cards de puzzle).
PUZZLE_THEME_MOTIF = {
    "Mate em 1": "mate",
    "Mate em 2": "mate",
    "Mate em 3": "mate",
    "Mate em 4": "mate",
    "Mate no corredor": "mate",
    "Peça pendurada": "capture",
    "Garfo (duplo ataque)": "fork",
    "Promoção": "promotion",
    "Combinação": "material",
    "Sacrifício": "material",
    # Temas dos puzzles do Lichess (chesscheck/lichess.py).
    "Mate em 5": "mate",
    "Mate abafado": "mate",
    "Mate de Anastácia": "mate",
    "Mate árabe": "mate",
    "Mate de Boden": "mate",
    "Mate dos dois bispos": "mate",
    "Mate da cauda de andorinha": "mate",
    "Mate do gancho": "mate",
    "Ataque descoberto": "discovered_attack",
    "Xeque duplo": "discovered_attack",
    "Subpromoção": "promotion",
    "Peão avançado": "promotion",
    "Cravada": "material",
    "Espeto": "material",
    "Raio X": "material",
    "Desvio": "material",
    "Atração": "material",
    "Liberação de casa": "material",
    "Interferência": "material",
    "Lance intermediário": "material",
    "Eliminação do defensor": "material",
    "Peça presa": "material",
}


@dataclass
class ErrorTags:
    phase: str
    kind: str
    motifs: list[str] = field(default_factory=list)
    was_winning: bool = False
    version: int = TAXONOMY_VERSION

    def to_dict(self) -> dict:
        return asdict(self)


# ------------------------------------------------------------------ fase --

def _pieces(board: chess.Board) -> int:
    return sum(
        len(board.pieces(pt, c))
        for pt in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
        for c in (chess.WHITE, chess.BLACK)
    )


def _back_rank_count(board: chess.Board, color: chess.Color) -> int:
    rank = 0 if color == chess.WHITE else 7
    return sum(
        1 for f in range(8)
        if (p := board.piece_at(chess.square(f, rank))) is not None and p.color == color
    )


def game_phase(board: chess.Board) -> str:
    n = _pieces(board)
    if n <= 6:
        return "endgame"
    if (
        n > 10
        and board.fullmove_number <= 15
        and _back_rank_count(board, chess.WHITE) >= 4
        and _back_rank_count(board, chess.BLACK) >= 4
    ):
        return "opening"
    return "middlegame"


# -------------------------------------------------------------- material --

def material_balance(board: chess.Board, color: chess.Color) -> int:
    """Material de `color` menos o do adversário (peões)."""
    total = 0
    for p in board.piece_map().values():
        v = PIECE_VALUES[p.piece_type]
        total += v if p.color == color else -v
    return total


def line_outcome(board: chess.Board, line: Sequence[chess.Move], color: chess.Color,
                 plies: int = LINE_PLIES) -> tuple[int, bool]:
    """(variação de material para `color`, mate contra o adversário de `color`?)

    Segue a linha por até `plies` meios-lances. Se a linha para logo após uma
    captura, considera a recaptura pela troca estática.
    """
    b = board.copy(stack=True)
    start = material_balance(b, color)
    last_capture = False
    for mv in line[:plies]:
        if mv not in b.legal_moves:
            break
        last_capture = b.is_capture(mv)
        b.push(mv)
        if b.is_checkmate():
            return material_balance(b, color) - start, b.turn != color
    delta = material_balance(b, color) - start
    if last_capture and b.move_stack:
        # A linha parou no meio de uma troca: o lado a jogar ainda recaptura.
        regain = static_exchange(b, b.peek().to_square)
        delta += regain if b.turn == color else -regain
    return delta, False


# ---------------------------------------------------------- classificação --

def _motif_of(board: chess.Board, mv: chess.Move | None) -> str | None:
    if mv is None or mv not in board.legal_moves:
        return None
    m = describe_move(board, mv, b=1)
    return _CONCEPT_MOTIF.get(m.concept) if m else None


def _parse(board: chess.Board, ucis: Sequence[str]) -> list[chess.Move]:
    b = board.copy(stack=False)
    out = []
    for u in ucis:
        try:
            mv = chess.Move.from_uci(u)
        except ValueError:
            break
        if mv not in b.legal_moves:
            break
        out.append(mv)
        b.push(mv)
    return out


def classify_error(
    fen_before: str,
    played_uci: str,
    best_pv_uci: Sequence[str],
    refutation_uci: Sequence[str],
    eval_best_cp: float,
    eval_played_cp: float,
) -> ErrorTags:
    """Classifica um lance ruim.

    * `best_pv_uci`: linha da engine a partir de `fen_before` (começa no melhor lance).
    * `refutation_uci`: linha da engine depois do lance jogado (começa na resposta).
    * avaliações do ponto de vista de quem jogou.
    """
    board = chess.Board(fen_before)
    mover = board.turn
    played = chess.Move.from_uci(played_uci)
    after = board.copy(stack=False)
    after.push(played)

    best_line = _parse(board, best_pv_uci)
    refutation = _parse(after, refutation_uci)

    # Resultado das duas linhas, ambas a partir de `fen_before`, para quem jogou.
    best_delta, best_mates = line_outcome(board, best_line, mover)
    played_delta, _ = line_outcome(board, [played, *refutation], mover)
    _, opp_mates = line_outcome(after, refutation, not mover)

    allowed_mate = eval_played_cp <= -MATE_LIMIT and eval_best_cp > -MATE_LIMIT
    missed_mate = eval_best_cp >= MATE_LIMIT and eval_played_cp < MATE_LIMIT
    hung = hanging_after(after, mover)

    motifs: list[str] = []
    kind = "positional"

    # Diferença de material entre a linha jogada e a melhor: é o que define tática.
    # Quem "pagou" a diferença decide a direção: se o lance jogado perdeu
    # material, o adversário tinha uma tática; senão, o jogador perdeu a dele.
    lost_material = played_delta <= best_delta - MATERIAL_SWING
    if allowed_mate or opp_mates or (lost_material and played_delta < 0):
        kind = "tactical_defensive"
        if allowed_mate or opp_mates:
            motifs.append("mate")
        if hung is not None and lost_material:
            motifs.append("hanging_piece")
        m = _motif_of(after, refutation[0] if refutation else None)
        if m and m not in ("capture", "mate"):
            motifs.append(m)
    elif missed_mate or best_mates or lost_material:
        kind = "tactical_offensive"
        if missed_mate or best_mates:
            motifs.append("mate")
        m = _motif_of(board, best_line[0] if best_line else None)
        if m and m != "mate":
            motifs.append(m)

    if kind.startswith("tactical") and not motifs:
        motifs.append("material")

    win_best = centipawns_to_win_pct(eval_best_cp)
    win_played = centipawns_to_win_pct(eval_played_cp)
    was_winning = win_best >= WINNING_PCT
    cp_loss = max(-CP_CAP, min(CP_CAP, eval_best_cp)) - max(-CP_CAP, min(CP_CAP, eval_played_cp))
    if kind == "positional" and was_winning and win_played < NOT_WINNING_PCT:
        kind = "conversion"
    elif kind == "positional" and cp_loss >= CALCULATION_LOSS_CP:
        kind = "calculation"

    return ErrorTags(
        phase=game_phase(board),
        kind=kind,
        motifs=list(dict.fromkeys(motifs)),
        was_winning=was_winning,
    )


def puzzle_tags(puzzle: dict) -> ErrorTags:
    """Tags de um card de puzzle (o jogador perdeu a tática do puzzle)."""
    board = chess.Board(puzzle["fen"])
    if puzzle.get("type") == "quiet":
        # Sem tática: o erro é posicional (em geral, forçar um lance que perde).
        return ErrorTags(phase=game_phase(board), kind="positional", motifs=[])
    motifs = [PUZZLE_THEME_MOTIF[t] for t in puzzle.get("themes", []) if t in PUZZLE_THEME_MOTIF]
    return ErrorTags(
        phase=game_phase(board),
        kind="tactical_offensive",
        motifs=list(dict.fromkeys(motifs)) or ["material"],
    )
