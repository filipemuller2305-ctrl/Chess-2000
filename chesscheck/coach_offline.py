"""Coach offline: explicações sem LLM, geradas a partir do Stockfish e de
regras do tabuleiro. Gratuito e local; usado quando não há chave da API.

Produz o mesmo JSON do Coach AI (Seção 6.3): move_label, one_sentence_summary,
detailed_explanation, tactical_concept e actionable_tip, com vocabulário
adaptado à faixa de rating do jogador (Seção 6.1).
"""

from __future__ import annotations

from dataclasses import dataclass

import chess

from .classifier import PIECE_VALUES, SYMBOLS, static_exchange
from .engine import Analyzer, EngineNotFound
from .winprob import MATE_CP

LABELS_PT = {
    "Brilliant": "Brilhante", "Great": "Ótimo lance", "Best": "Melhor lance",
    "Excellent": "Excelente", "Good": "Bom", "Book": "Teoria",
    "Inaccuracy": "Imprecisão", "Mistake": "Erro", "Miss": "Oportunidade perdida",
    "Blunder": "Capivarada",
}
NAMES = {
    chess.PAWN: "peão", chess.KNIGHT: "cavalo", chess.BISHOP: "bispo",
    chess.ROOK: "torre", chess.QUEEN: "dama", chess.KING: "rei",
}
ARTICLE = {chess.PAWN: "o", chess.KNIGHT: "o", chess.BISHOP: "o",
           chess.ROOK: "a", chess.QUEEN: "a", chess.KING: "o"}
BAD = {"Inaccuracy", "Mistake", "Miss", "Blunder"}
MATE_LIMIT = MATE_CP - 1_000


def band(rating: int) -> int:
    """Faixas da Seção 6.1: 1 (<1000), 2 (<1400), 3 (<1700), 4 (≥1700)."""
    return 1 if rating < 1000 else 2 if rating < 1400 else 3 if rating < 1700 else 4


def piece_str(board: chess.Board, sq: chess.Square, article: bool = True) -> str:
    p = board.piece_at(sq)
    if p is None:
        return chess.square_name(sq)
    name = f"{NAMES[p.piece_type]} em {chess.square_name(sq)}"
    return f"{ARTICLE[p.piece_type]} {name}" if article else name


def feminine(board: chess.Board, sq: chess.Square) -> bool:
    p = board.piece_at(sq)
    return bool(p) and ARTICLE[p.piece_type] == "a"


def by_piece(board: chess.Board, sq: chess.Square) -> str:
    """'pelo cavalo em f3' / 'pela dama em d8'."""
    return ("pela " if feminine(board, sq) else "pelo ") + piece_str(board, sq, article=False)


def of_piece(board: chess.Board, sq: chess.Square) -> str:
    """'do cavalo em f3' / 'da dama em d8'."""
    return ("da " if feminine(board, sq) else "do ") + piece_str(board, sq, article=False)


def pawns(cp: float) -> str:
    if cp >= MATE_LIMIT:
        return "mate a seu favor"
    if cp <= -MATE_LIMIT:
        return "mate contra você"
    return f"{cp / 100:+.1f}"


def san_line(board: chess.Board, moves: list[chess.Move], limit: int) -> str:
    b = board.copy(stack=False)
    parts = []
    for mv in moves[:limit]:
        if mv not in b.legal_moves:
            break
        num = b.fullmove_number
        if b.turn == chess.WHITE:
            parts.append(f"{num}.{b.san(mv)}")
        else:
            parts.append(f"{num}...{b.san(mv)}" if not parts else b.san(mv))
        b.push(mv)
    return " ".join(parts)


def parse_moves(board: chess.Board, items: list[str]) -> list[chess.Move]:
    """Aceita a linha em SAN ou UCI."""
    b = board.copy(stack=False)
    out = []
    for it in items:
        try:
            mv = b.parse_san(it)
        except ValueError:
            try:
                mv = chess.Move.from_uci(it)
            except ValueError:
                break
            if mv not in b.legal_moves:
                break
        out.append(mv)
        b.push(mv)
    return out


def forked_targets(board: chess.Board, square: chess.Square, owner: chess.Color) -> list[chess.Square]:
    """Peças valiosas (≥ 3) ou o rei do oponente atacadas pela peça em `square`."""
    return [
        sq for sq in board.attacks(square)
        if (p := board.piece_at(sq)) is not None and p.color != owner
        and (p.piece_type == chess.KING or PIECE_VALUES[p.piece_type] >= 3)
    ]


def hanging_after(board_after: chess.Board, mover: chess.Color) -> tuple[chess.Square, int] | None:
    """Peça do jogador que o oponente ganha com mais lucro após o lance."""
    worst: tuple[chess.Square, int] | None = None
    for sq, p in board_after.piece_map().items():
        if p.color != mover or p.piece_type == chess.KING:
            continue
        gain = static_exchange(board_after, sq)
        if gain >= 2 and (worst is None or gain > worst[1]):
            worst = (sq, gain)
    return worst


def capture_gain(board: chess.Board, mv: chess.Move) -> int:
    """Ganho material líquido de uma captura (troca estática)."""
    if not board.is_capture(mv):
        return 0
    captured = 1 if board.is_en_passant(mv) else PIECE_VALUES[board.piece_at(mv.to_square).piece_type]
    b = board.copy(stack=False)
    b.push(mv)
    return captured - static_exchange(b, mv.to_square)


@dataclass
class Motif:
    concept: str
    summary: str
    reason: str  # o que o lance faz, sem o nome do lance (ex.: "dá xeque-mate")
    tip: str

    def detail(self, san: str) -> str:
        return f"{san} {self.reason}."


def discovered_targets(board: chess.Board, mv: chess.Move) -> list[tuple[chess.Square, chess.Square]]:
    """Ataques descobertos: (atacante, alvo) novos de outra peça do jogador."""
    mover = board.turn
    after = board.copy(stack=False)
    after.push(mv)
    found = []
    for sq, p in after.piece_map().items():
        if p.color != mover or sq == mv.to_square:
            continue
        for t in after.attacks(sq):
            q = after.piece_at(t)
            if q and q.color != mover and q.piece_type != chess.KING and PIECE_VALUES[q.piece_type] >= 5:
                if t not in board.attacks(sq):
                    found.append((sq, t))
    return found


def describe_move(board: chess.Board, mv: chess.Move, b: int) -> Motif | None:
    """O que um lance (normalmente o melhor) faz de concreto."""
    mover = board.turn
    after = board.copy(stack=False)
    after.push(mv)
    san = board.san(mv)
    if after.is_checkmate():
        return Motif("Xeque-mate", f"{san} dá xeque-mate.",
                     "dá xeque-mate: o rei adversário não tem para onde fugir",
                     "Comece o CCAT sempre pelos xeques: às vezes um deles é mate.")
    if mv.promotion:
        return Motif("Promoção", f"{san} promove o peão.",
                     "leva o peão à última fileira e o transforma em uma peça nova",
                     "Peões passados avançados valem ouro: empurre-os quando for seguro.")
    disc = discovered_targets(board, mv)
    if disc:
        atk, tgt = disc[0]
        xeque = "dá xeque e, ao mesmo tempo, " if after.is_check() else ""
        return Motif("Ataque descoberto", f"{san} descobre um ataque.",
                     f"{xeque}abre a linha {of_piece(after, atk)} contra {piece_str(after, tgt)}",
                     "Peças alinhadas com o rei ou a dama do adversário são alvos de ataques descobertos.")
    targets = forked_targets(after, mv.to_square, mover)
    if len(targets) >= 2:
        alvos = " e ".join(piece_str(after, t) for t in targets[:2])
        nome = "Garfo de cavalo" if board.piece_type_at(mv.from_square) == chess.KNIGHT else "Duplo ataque"
        return Motif(nome, f"{san} ataca duas peças ao mesmo tempo.",
                     f"ataca {alvos} de uma vez, e o adversário não consegue salvar as duas",
                     "Procure casas de onde uma peça sua ataque duas peças inimigas ao mesmo tempo.")
    gain = capture_gain(board, mv)
    if gain >= 2:
        alvo = piece_str(board, mv.to_square)
        mal = "mal defendida" if feminine(board, mv.to_square) else "mal defendido"
        return Motif("Captura de peça desprotegida", f"{san} ganha material.",
                     f"captura {alvo}, que estava {mal}: material de graça",
                     "Em cada lance, pergunte: alguma peça do adversário está desprotegida?")
    if after.is_check():
        return Motif("Xeque forçante", f"{san} dá xeque e força a resposta.",
                     "dá xeque e tira a iniciativa do adversário",
                     "Xeques forçam respostas; calcule-os primeiro (o 'C' do CCAT).")
    if board.is_castling(mv):
        return Motif("Segurança do rei", f"{san} protege o rei.",
                     "coloca o rei em segurança e conecta as torres",
                     "Na abertura, roque cedo para tirar o rei do centro.")
    piece = board.piece_at(mv.from_square)
    back_rank = 0 if mover == chess.WHITE else 7
    if (
        board.fullmove_number <= 12
        and piece
        and piece.piece_type in (chess.KNIGHT, chess.BISHOP)
        and chess.square_rank(mv.from_square) == back_rank
    ):
        return Motif("Desenvolvimento", f"{san} desenvolve uma peça.",
                     "desenvolve uma peça nova e aumenta o controle do centro",
                     "Na abertura, desenvolva cavalos e bispos antes de mover peões das alas.")
    if b >= 3:
        return Motif("Melhoria posicional", f"{san} melhora a posição.",
                     "é a continuação mais precisa segundo a engine",
                     "Antes de lances de ataque, melhore a sua pior peça.")
    return None


def refutation(after: chess.Board, depth: int) -> tuple[list[chess.Move], float | None]:
    """Linha principal do oponente após o lance jogado (POV do oponente)."""
    try:
        with Analyzer(depth=depth) as az:
            ev = az.evaluate(after, multipv=1)
    except EngineNotFound:
        return [], None
    return ev.pv, ev.eval_cp


def line_dict(board: chess.Board, moves: list[chess.Move], limit: int, title: str) -> dict | None:
    """Linha jogável para o tabuleiro: cada lance com SAN, UCI e FEN resultante."""
    b = board.copy(stack=False)
    out = []
    for mv in moves[:limit]:
        if mv not in b.legal_moves:
            break
        san = b.san(mv)
        b.push(mv)
        out.append({"san": san, "uci": mv.uci(), "fen": b.fen()})
    if not out:
        return None
    return {"title": title, "start_fen": board.fen(), "moves": out}


def explain_offline(
    user_rating: int,
    fen_before: str,
    move_played: str,
    classification: str,
    eval_before: float,
    eval_after: float,
    best_engine_move: str | None,
    pv_line: list[str],
    engine_depth: int = 14,
) -> dict:
    b = band(user_rating)
    board = chess.Board(fen_before)
    move = board.parse_san(move_played)
    mover = board.turn
    san = board.san(move)
    after = board.copy(stack=False)
    after.push(move)
    best = None
    if best_engine_move:
        best = parse_moves(board, [best_engine_move])
        best = best[0] if best else None
    line_moves = parse_moves(board, pv_line) or ([best] if best else [])
    label = f"{classification} ({SYMBOLS.get(classification, '')})".replace(" ()", "")
    swing = f" (avaliação {pawns(eval_before)} → {pawns(eval_after)})" if b >= 3 else ""
    line_len = {1: 2, 2: 4, 3: 6, 4: 8}[b]
    best_san = board.san(best) if best else None
    best_line = san_line(board, line_moves, line_len) if line_moves else ""

    # ------------------------------------------------------- lances bons --
    if classification not in BAD:
        motif = describe_move(board, move, b)
        if classification == "Book":
            summary = f"{san} é um lance de teoria de abertura."
            detail = f"{san} é a jogada conhecida nesta abertura: segue os princípios de centro, desenvolvimento e segurança do rei."
            concept, tip = "Teoria de abertura", "Entenda o plano por trás dos lances de abertura, não apenas a ordem deles."
        elif motif:
            summary, detail, concept, tip = motif.summary, motif.detail(san), motif.concept, motif.tip
        else:
            summary = f"{san} mantém a posição sob controle."
            detail = f"{san} é um lance sólido{swing}."
            concept, tip = "Lance sólido", "Continue aplicando o CCAT a cada lance."
        if classification in ("Brilliant", "Great"):
            detail += " Era o único lance que mantinha a vantagem" + (" — com sacrifício de material!" if classification == "Brilliant" else ".")
        if best_san and best_san != san and classification in ("Good", "Excellent"):
            detail += f" A engine preferia {best_san}, mas a diferença é pequena."
        lines = [line_dict(board, [move], 1, "Seu lance")]
        if best and best != move:
            lines.append(line_dict(board, line_moves, max(line_len, 4), "Linha da engine"))
        return _result(label, summary, detail + (swing if motif and b >= 3 else ""), concept, tip, lines)

    # ------------------------------------------------------- lances ruins --
    ref_moves, ref_eval = refutation(after, engine_depth)
    ref_line = san_line(after, ref_moves, line_len) if ref_moves else ""
    parts: list[str] = []
    concept, tip, summary = "", "", ""

    hang = hanging_after(after, mover)
    allows_mate = eval_after <= -MATE_LIMIT or (ref_eval is not None and ref_eval >= MATE_LIMIT)
    missed_mate = eval_before >= MATE_LIMIT and eval_after < MATE_LIMIT

    if allows_mate:
        concept = "Mate permitido"
        summary = f"{san} permite que o adversário dê xeque-mate."
        parts.append(f"Depois de {san}, o adversário tem um mate forçado" + (f": {ref_line}." if ref_line else "."))
        tip = "Antes de jogar, pergunte: 'Quais xeques o adversário tem depois do meu lance?'"
    elif missed_mate and best_san:
        concept = "Mate perdido"
        summary = f"Havia um mate forçado começando com {best_san}."
        parts.append(f"Você tinha mate com {best_line or best_san}, mas jogou {san}.")
        tip = "Procure primeiro todos os xeques: em posições de ataque, um deles pode ser mate."
    elif hang:
        sq, gain = hang
        concept = "Peça pendurada" if b <= 2 else "Peça desprotegida"
        alvo = piece_str(after, sq)
        fem = feminine(after, sq)
        atacantes = [by_piece(after, s) for s in after.attackers(not mover, sq)]
        summary = f"Depois de {san}, {alvo} fica sem defesa suficiente."
        pontos = "1 ponto" if gain == 1 else f"{gain} pontos"
        parts.append(
            f"Após {san}, {alvo} pode ser {'capturada' if fem else 'capturado'}"
            + (f" {' ou '.join(atacantes[:2])}" if atacantes else "")
            + f": o adversário ganha cerca de {pontos} de material."
        )
        if ref_line:
            parts.append(f"A resposta mais forte é {ref_line}.")
        tip = ("Antes de soltar a peça, pergunte: 'Se eu mover para lá, alguma peça dele pode me capturar?'"
               if b <= 2 else "Confira as trocas na casa de destino antes de jogar (contagem de atacantes e defensores).")
    else:
        # Sem perda material direta: explica pela ameaça do adversário ou pelo melhor lance.
        threat = describe_move(after, ref_moves[0], b) if ref_moves else None
        if threat and threat.concept not in ("Melhoria posicional",):
            concept = threat.concept
            summary = f"{san} deixa o adversário jogar {after.san(ref_moves[0])}."
            parts.append(f"Depois de {san}, o adversário responde {ref_line or after.san(ref_moves[0])}: "
                         f"{after.san(ref_moves[0])} {threat.reason}.")
            tip = "Depois de escolher um lance, imagine a melhor resposta do adversário (checagem defensiva do CCAT)."
        elif classification == "Miss":
            concept = "Oportunidade perdida"
            summary = f"{san} deixou passar a chance de punir o erro do adversário."
            tip = "Quando o adversário erra, procure imediatamente capturas e ataques: é a hora de punir."
        else:
            severe = classification in ("Blunder", "Mistake")
            concept = ("Erro de cálculo" if severe else
                       "Imprecisão posicional" if b >= 3 else "Lance impreciso")
            summary = {
                "Blunder": f"{san} é um erro grave: a posição piora muito.",
                "Mistake": f"{san} é um erro que piora bastante a sua posição.",
            }.get(classification, f"{san} piora a sua posição.")
            if ref_line:
                after_eval = f" (avaliação {pawns(-ref_eval)})" if ref_eval is not None and b >= 2 else ""
                parts.append(f"Depois de {san}, a melhor resposta do adversário é {ref_line}{after_eval}.")
            tip = ("Antes de jogar, imagine a melhor resposta do adversário e calcule até o fim."
                   if severe else
                   "Antes de cada lance, pergunte qual é a sua pior peça e como melhorá-la."
                   if b >= 3 else "Siga os princípios: centro, desenvolvimento e rei seguro.")

    if best_san and not missed_mate:
        bm = describe_move(board, best, b)
        if bm and bm.concept != "Melhoria posicional":
            parts.append(f"O melhor era {best_san}, que {bm.reason}.")
        else:
            parts.append(f"O melhor era {best_san}.")
        if b >= 2 and len(line_moves) > 1:
            parts.append(f"Linha da engine: {best_line}.")
        if bm and concept in ("Imprecisão posicional", "Lance impreciso", "Oportunidade perdida") and classification != "Blunder":
            concept = bm.concept if bm.concept != "Melhoria posicional" else concept
    if b >= 3 and swing:
        parts.append(f"Impacto{swing}.")
    if b == 1:
        parts.append("Lembre do CCAT: Cheques, Capturas, Ataques e Ameaças — para você e para o adversário.")
    lines = [line_dict(board, [move] + ref_moves, max(line_len, 4) + 1, f"Seu lance {san} e a resposta")]
    if line_moves:
        lines.append(line_dict(board, line_moves, max(line_len, 4), f"Melhor: {best_san}" if best_san else "Linha da engine"))
    return _result(label, summary, " ".join(parts), concept, tip, lines)


def _result(label: str, summary: str, detail: str, concept: str, tip: str, lines: list | None = None) -> dict:
    return {
        "lines": [ln for ln in (lines or []) if ln],
        "move_label": label,
        "one_sentence_summary": summary,
        "detailed_explanation": detail.strip(),
        "tactical_concept": concept,
        "actionable_tip": tip,
        "source": "offline",
    }
