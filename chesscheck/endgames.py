"""Finais como currículo: unidades temáticas com etapas em ordem.

Cada unidade ensina um tema em até três etapas:

* **chave** (`key`): a posição teórica que precisa ser conhecida;
* **variação** (`variation`): o mesmo tema com outra peça, ala ou lado;
* **aplicação** (`application`): o tema dentro de uma posição mais "de partida".

Dentro da unidade, cada etapa é liberada quando a anterior é concluída (no
front). Todos os drills são jogados contra o Stockfish em força máxima, e
`scripts/verify_drills.py` confere cada posição jogando com o Stockfish dos
dois lados: o objetivo tem de ser alcançável dentro do limite de lances.

O resultado é julgado depois da resposta da engine. Com a avaliação da engine
(`eval_cp`, do ponto de vista do jogador), o drill também termina cedo quando a
vitória escapa (avaliação ≤ `fail_cp`) ou quando a defesa cai (avaliação
≤ -`lose_cp`), em vez de esperar o limite de lances.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import chess

from .taxonomy import material_balance

STAGES = ("key", "variation", "application")
STAGE_PT = {"key": "Posição-chave", "variation": "Variação", "application": "Aplicação"}

# Avaliação (do ponto de vista do jogador) que encerra o drill antes do limite.
DEFAULT_FAIL_CP = 100  # objetivos de vitória: abaixo disso, a vitória escapou
DEFAULT_LOSE_CP = 300  # objetivo de empate: abaixo de -300, a defesa caiu
# Vitória clara: sem o peão, o drill de promoção continua se a engine ainda vê
# vitória (ex.: trocou a dama nova e vai ficar com torre contra rei).
WON_CP = 500


@dataclass(frozen=True)
class Drill:
    id: str
    track: int
    title: str
    fen: str
    goal: str  # "mate" | "promote" | "draw" | "win" | "gain"
    max_moves: int
    hint: str
    unit: str = ""
    stage: str = "key"
    gain: int = 1  # objetivo "gain": peões de material a ganhar
    fail_cp: int = DEFAULT_FAIL_CP
    lose_cp: int = DEFAULT_LOSE_CP

    def to_dict(self) -> dict:
        d = asdict(self)
        board = chess.Board(self.fen)
        d["user_color"] = "white" if board.turn == chess.WHITE else "black"
        d["goal_text"] = GOAL_TEXT[self.goal].format(n=self.max_moves, gain=self.gain)
        d["stage_text"] = STAGE_PT[self.stage]
        return d


GOAL_TEXT = {
    "mate": "Dê xeque-mate em até {n} lances.",
    "promote": "Promova um peão (e mantenha a nova dama) em até {n} lances.",
    "draw": "Segure o empate por {n} lances.",
    "win": "Ganhe todo o material do adversário ou dê mate em até {n} lances.",
    "gain": "Ganhe material (+{gain}) sem deixar escapar a vantagem, em até {n} lances.",
}


@dataclass(frozen=True)
class Unit:
    id: str
    title: str
    tracks: tuple[int, int]
    lesson: str  # a ideia central, mostrada antes da primeira etapa


UNITS: list[Unit] = [
    Unit("mates", "Mates básicos", (1, 1),
         "Encurrale o rei inimigo na borda e só então dê o mate. Com duas torres, uma corta e a outra "
         "dá xeque (a escada). Com dama ou torre sozinha, o seu rei precisa ajudar. Cuidado com o afogamento."),
    Unit("pawns", "Rei e peão", (1, 2),
         "Nos finais de peões, o rei é uma peça de ataque. Conte o quadrado do peão, dispute a oposição e "
         "lembre: rei na 6ª fileira à frente do peão vence sempre; peão de torre empata se o rei defensor "
         "chega ao canto."),
    Unit("rook", "Torre e peão contra torre", (3, 5),
         "Os três pilares: cortar o rei inimigo, construir a ponte (Lucena) para vencer e defender pela "
         "3ª fileira (Philidor). A torre fica atrás do peão passado, o seu e o do adversário."),
    Unit("minor", "Bispos e cavalos", (4, 6),
         "Bispo da cor errada com peão de torre não vence se o rei defensor chega ao canto. Com bispos de "
         "cores opostas, bloqueie nas casas do seu bispo. Contra um bispo mau (peões na cor dele), o "
         "bispo bom ou o cavalo atacam os peões fixos e o rei invade."),
    Unit("queen", "Finais de dama", (5, 6),
         "Dama contra peão na 7ª: aproxime-se com xeques até forçar o rei à frente do peão e ganhe tempo "
         "para o seu rei. Peão de bispo ou de torre na 7ª empata pelo afogamento. Contra torre, use "
         "zugzwang e garfos de dama."),
]

DRILLS: list[Drill] = [
    # ------------------------------------------------------------- mates ---
    Drill("D11", 1, "Mate com duas torres (escada)", "8/8/8/4k3/8/8/8/R3K2R w - - 0 1",
          "mate", 12, "Uma torre corta uma fileira, a outra dá xeque na seguinte. Repita até a borda.",
          unit="mates", stage="key"),
    Drill("D01", 1, "Mate de Dama e Rei contra Rei", "8/8/8/4k3/8/8/8/3QK3 w - - 0 1",
          "mate", 15, "Use a dama para encurralar o rei (em 'caixa') e traga o seu rei para ajudar. Cuidado com o afogamento!",
          unit="mates", stage="variation"),
    Drill("D02", 1, "Mate de Torre e Rei contra Rei", "8/8/8/4k3/8/8/8/R3K3 w - - 0 1",
          "mate", 30, "Corte o rei com a torre, aproxime o seu rei em oposição e empurre-o até a borda.",
          unit="mates", stage="application"),
    # ------------------------------------------------------- rei e peão ---
    Drill("D03", 1, "Regra do quadrado (defesa)", "7K/8/8/8/P7/4k3/8/8 b - - 0 1",
          "draw", 10, "Entre no quadrado do peão (a4–d4–d8–a8) e alcance-o antes da promoção.",
          unit="pawns", stage="key"),
    Drill("D04", 2, "Oposição: Rei e Peão contra Rei (vencer)", "8/8/8/3k4/8/8/3PK3/8 w - - 0 1",
          "promote", 25, "Ganhe a oposição e coloque o seu rei à frente do peão antes de avançá-lo.",
          unit="pawns", stage="key"),
    Drill("D05", 2, "Oposição: Rei contra Rei e Peão (empatar)", "8/8/4k3/8/4PK2/8/8/8 b - - 0 1",
          "draw", 25, "Fique na frente do peão e responda tomando a oposição quando o rei branco se aproximar.",
          unit="pawns", stage="variation"),
    Drill("D12", 2, "Rei na 6ª fileira vence sempre", "4k3/8/4K3/8/4P3/8/8/8 w - - 0 1",
          "promote", 20, "Com o rei na 6ª à frente do peão, a oposição não importa: avance o rei pelo lado e depois o peão.",
          unit="pawns", stage="variation"),
    Drill("D13", 2, "Peão de torre: corra para o canto", "8/8/5k2/8/P7/1K6/8/8 b - - 0 1",
          "draw", 20, "Leve o rei para c7/b8. Peão de torre com o rei defensor no canto é empate.",
          unit="pawns", stage="variation"),
    Drill("D14", 2, "Peão passado afastado", "8/5p2/3k4/8/1P6/8/5PK1/8 w - - 0 1",
          "promote", 40, "Avance o peão da ala da dama para desviar o rei preto e depois coma os peões do outro lado.",
          unit="pawns", stage="application"),
    # --------------------------------------------------- torre e peão ---
    Drill("D06", 3, "Torre e peão contra torre: rei cortado", "8/8/k7/8/8/8/r3PK2/1R6 w - - 0 1",
          "promote", 40, "A torre na coluna b corta o rei preto: avance com o rei à frente do peão e use a torre para bloquear os xeques.",
          unit="rook", stage="key"),
    Drill("D07", 4, "Posição de Lucena", "1K1k4/1P6/8/8/8/8/r7/2R5 w - - 0 1",
          "promote", 30, "Construa a 'ponte': torre na 4ª fileira para bloquear os xeques laterais.",
          unit="rook", stage="key"),
    Drill("D08", 4, "Posição de Philidor", "4k3/7R/r7/4PK2/8/8/8/8 b - - 0 1",
          "draw", 30, "Torre na sua 3ª fileira; quando o peão avançar, passe a dar xeques por trás.",
          unit="rook", stage="key"),
    Drill("D15", 4, "Lucena com peão do bispo", "2K5/2P1k3/8/8/8/8/1r6/3R4 w - - 0 1",
          "promote", 30, "Primeiro afaste o rei preto com um xeque, depois saia com o rei e faça a ponte na 4ª fileira.",
          unit="rook", stage="variation"),
    Drill("D16", 4, "Peão de torre: o rei na frente empata", "k7/8/8/P7/8/1K6/1R6/6r1 b - - 0 1",
          "draw", 30, "Seu rei bloqueia o peão de torre. Mantenha a torre ativa, dando xeques de longe.",
          unit="rook", stage="variation"),
    Drill("D09", 5, "Regra de Tarrasch: torre atrás do peão passado", "r7/8/7k/8/P7/8/2K5/R7 w - - 0 1",
          "promote", 40, "A torre fica atrás do peão passado: ele ganha força a cada avanço.",
          unit="rook", stage="application"),
    # ------------------------------------------------ bispos e cavalos ---
    Drill("D17", 4, "Bispo da cor errada: fortaleza no canto", "8/1k6/8/P7/8/2B5/8/4K3 b - - 0 1",
          "draw", 25, "O bispo não controla a8. Leve o rei ao canto e não saia de lá.",
          unit="minor", stage="key"),
    Drill("D18", 5, "Bispos de cores opostas: bloqueio", "8/2b5/4k3/4P3/3P1K2/3B4/8/8 b - - 0 1",
          "draw", 30, "Bloqueie com o rei nas casas claras e use o bispo nas escuras: os peões não passam.",
          unit="minor", stage="variation"),
    Drill("D19", 5, "Bispo bom contra bispo mau", "8/3b4/3k4/1p1p1p2/1P1P1P2/3BK3/8/8 w - - 0 1",
          "gain", 40, "Os peões pretos estão fixos na cor do bispo dele. Ataque-os com o bispo e entre com o rei por zugzwang.",
          unit="minor", stage="application", gain=2, fail_cp=50),
    Drill("D20", 6, "Cavalo contra bispo mau", "8/8/3k3p/2pPp3/2P1P3/3K4/5N2/2b5 w - - 0 1",
          "gain", 30, "O bispo preto está preso atrás dos próprios peões. Leve o cavalo até os peões fracos.",
          unit="minor", stage="application", fail_cp=50),
    # ------------------------------------------------------------- dama ---
    Drill("D21", 5, "Dama contra peão central na 7ª", "Q5K1/8/8/8/8/8/3kp3/8 w - - 0 1",
          "win", 40, "Aproxime a dama com xeques até o rei preto ocupar e1; cada vez que isso acontece, seu rei avança um passo.",
          unit="queen", stage="key"),
    Drill("D22", 6, "Dama contra peão do bispo: o afogamento salva", "6K1/8/8/8/8/8/1kp3Q1/8 b - - 0 1",
          "draw", 30, "O peão está cravado. Fique colado nele e, se precisar, vá para o canto (a1): tomar o peão dá afogamento.",
          unit="queen", stage="variation"),
    Drill("D10", 6, "Dama contra Torre", "3k4/3r4/8/8/8/8/8/4K2Q w - - 0 1",
          "win", 50, "Traga o rei, empurre o rei preto para a borda com a dama e procure zugzwang: a torre se separa do rei e cai num garfo.",
          unit="queen", stage="application"),
]


def get_drill(drill_id: str) -> Drill | None:
    return next((d for d in DRILLS if d.id == drill_id), None)


def unit_drills(unit_id: str) -> list[Drill]:
    """Drills da unidade, na ordem do currículo (chave → variação → aplicação)."""
    return [d for d in DRILLS if d.unit == unit_id]


def curriculum() -> list[dict]:
    return [
        {**asdict(u), "tracks": list(u.tracks), "drills": [d.id for d in unit_drills(u.id)]}
        for u in UNITS
    ]


def _queens(board: chess.Board, color: chess.Color) -> int:
    return len(board.pieces(chess.QUEEN, color))


def _queen_hangs(board: chess.Board, color: chess.Color) -> bool:
    """O lado a jogar pode capturar já uma dama de `color` (recém-promovida)?"""
    return board.turn != color and any(
        board.piece_type_at(m.to_square) == chess.QUEEN and board.color_at(m.to_square) == color
        for m in board.legal_moves
        if board.is_capture(m)
    )


@dataclass
class DrillStatus:
    state: str  # "playing" | "success" | "failed"
    message: str
    user_moves: int


def judge_drill(
    drill: Drill, board: chess.Board, user_moves: int, eval_cp: float | None = None, pending_reply: bool = False
) -> DrillStatus:
    """Avalia se o objetivo do drill foi cumprido.

    Normalmente roda após a resposta da engine. `eval_cp` é a avaliação da
    engine do ponto de vista do jogador; sem ela, só valem as regras de
    material e o limite de lances. Com `pending_reply` (logo após o lance do
    jogador, antes da resposta), a perda do peão ainda não reprova: pode ser
    uma troca que ganha (a avaliação decide depois da resposta).
    """
    start = chess.Board(drill.fen)
    user = start.turn
    opp = not user
    outcome = board.outcome(claim_draw=True)

    def st(state: str, msg: str) -> DrillStatus:
        return DrillStatus(state, msg, user_moves)

    if outcome and outcome.winner == opp:
        return st("failed", "Você levou mate.")

    if drill.goal == "draw":
        if _queens(board, opp) > _queens(start, opp) and not _queen_hangs(board, opp):
            return st("failed", "O adversário promoveu o peão.")
        if outcome and outcome.winner is None:
            return st("success", "Empate garantido!")
        if eval_cp is not None and eval_cp <= -drill.lose_cp:
            return st("failed", "A defesa caiu: a posição agora está perdida.")
        if user_moves >= drill.max_moves:
            return st("success", f"Você segurou {drill.max_moves} lances.")
        return st("playing", "")

    if outcome and outcome.winner == user:
        return st("success", "Xeque-mate!")
    if outcome:
        return st("failed", "A partida terminou empatada.")

    if drill.goal == "promote" and _queens(board, user) > _queens(start, user) and not _queen_hangs(board, user):
        return st("success", "Peão promovido e dama mantida!")
    opp_material = any(
        p.color == opp and p.piece_type != chess.KING for p in board.piece_map().values()
    )
    if (drill.goal == "promote" and not opp_material and board.turn == user
            and (board.pieces(chess.QUEEN, user) or board.pieces(chess.ROOK, user))):
        return st("success", "O adversário ficou só com o rei: vitória garantida!")
    if drill.goal == "win" and not opp_material:
        return st("success", "O adversário ficou só com o rei!")
    if (drill.goal == "promote" and not pending_reply and not board.pieces(chess.PAWN, user)
            and _queens(board, user) <= _queens(start, user) and (eval_cp is None or eval_cp < WON_CP)):
        return st("failed", "Você perdeu o peão.")
    gained = material_balance(board, user) - material_balance(start, user)
    if drill.goal == "gain" and gained >= drill.gain and (eval_cp is None or eval_cp > drill.fail_cp):
        return st("success", f"Material ganho (+{gained}) e vantagem mantida!")
    if eval_cp is not None and eval_cp <= drill.fail_cp:
        return st("failed", "A vitória escapou: a posição agora é de empate (ou pior).")
    if user_moves >= drill.max_moves:
        return st("failed", f"Limite de {drill.max_moves} lances atingido.")
    return st("playing", "")
