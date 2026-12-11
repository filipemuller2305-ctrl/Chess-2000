"""Repertório de aberturas com repetição espaçada por nó da árvore.

* Uma **linha** é uma sequência de lances (SAN) a partir da posição inicial,
  para uma cor. As linhas de uma cor formam uma árvore.
* Um **nó** é uma posição da linha em que é a vez do jogador, com o lance do
  repertório. O jogador tem um só lance por posição: uma linha que pede outro
  lance numa posição já coberta é recusada (`RepertoireConflict`).
* Cada nó tem estado FSRS próprio. No treino ("jogue sua linha") o app faz os
  lances do adversário e cobra os do jogador; só a primeira tentativa em cada
  nó conta, e só nos nós vencidos (os outros são treino livre).
* Ao analisar uma partida, sair do repertório num nó conta como esquecimento
  (nota Again), como os erros repetidos nos cards de revisão.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import chess
import fsrs
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import RepertoireLine, RepertoireNode, utcnow
from .openings import book_match, position_key
from .review import SCHEDULER, interval_text, new_fsrs_state

COLORS = ("white", "black")
MAX_PLIES = 40


class RepertoireError(ValueError):
    pass


class RepertoireConflict(RepertoireError):
    def __init__(self, message: str, ply: int, existing_san: str, line_san: str) -> None:
        super().__init__(message)
        self.ply, self.existing_san, self.line_san = ply, existing_san, line_san


def _color(name: str) -> chess.Color:
    if name not in COLORS:
        raise RepertoireError("Cor inválida: use white ou black.")
    return chess.WHITE if name == "white" else chess.BLACK


@dataclass
class Step:
    ply: int  # índice do lance na linha (0 = primeiro lance das brancas)
    board: chess.Board  # posição ANTES do lance
    move: chess.Move
    san: str


def parse_line(moves: list[str]) -> list[Step]:
    """Valida a linha (SAN ou UCI) e devolve os passos. Lança RepertoireError."""
    if not moves:
        raise RepertoireError("A linha está vazia.")
    if len(moves) > MAX_PLIES:
        raise RepertoireError(f"Linha longa demais (máximo {MAX_PLIES} meios-lances).")
    board = chess.Board()
    steps = []
    for i, tok in enumerate(moves):
        try:
            mv = board.parse_san(tok)
        except ValueError:
            try:
                mv = chess.Move.from_uci(tok)
            except ValueError:
                mv = None
            if mv is None or mv not in board.legal_moves:
                raise RepertoireError(f"Lance inválido na posição {i + 1}: {tok}") from None
        steps.append(Step(i, board.copy(stack=False), mv, board.san(mv)))
        board.push(mv)
    return steps


def _user_steps(steps: list[Step], color: chess.Color) -> list[Step]:
    return [st for st in steps if st.board.turn == color]


def _nodes(s: Session, user_id: int, color: str) -> dict[str, RepertoireNode]:
    rows = s.scalars(
        select(RepertoireNode).where(RepertoireNode.user_id == user_id, RepertoireNode.color == color)
    ).all()
    return {n.position_key: n for n in rows}


def _lines(s: Session, user_id: int, color: str | None = None) -> list[RepertoireLine]:
    q = select(RepertoireLine).where(RepertoireLine.user_id == user_id)
    if color:
        q = q.where(RepertoireLine.color == color)
    return list(s.scalars(q.order_by(RepertoireLine.id)).all())


def add_line(
    s: Session, user_id: int, color: str, moves: list[str], name: str | None = None, now: datetime | None = None
) -> tuple[RepertoireLine, bool]:
    """Adiciona uma linha (e os nós novos). Devolve (linha, criada?)."""
    now = now or utcnow()
    c = _color(color)
    steps = parse_line(moves)
    users = _user_steps(steps, c)
    if not users:
        raise RepertoireError("A linha precisa ter pelo menos um lance seu.")
    sans = [st.san for st in steps]
    for line in _lines(s, user_id, color):
        if line.moves == sans:
            return line, False
    nodes = _nodes(s, user_id, color)
    for st in users:
        node = nodes.get(position_key(st.board))
        if node is not None and node.move_uci != st.move.uci():
            raise RepertoireConflict(
                f"Seu repertório já tem {node.move_san} nesta posição (lance {st.ply // 2 + 1}); "
                f"a linha pede {st.san}.",
                st.ply, node.move_san, st.san,
            )
    match = book_match(sans)
    line = RepertoireLine(
        user_id=user_id,
        color=color,
        name=(name or (match[1] if match else "Linha própria"))[:200],
        eco=match[0] if match else None,
        moves=sans,
        created_at=now,
    )
    s.add(line)
    for st in users:
        key = position_key(st.board)
        if key not in nodes:
            nodes[key] = RepertoireNode(
                user_id=user_id, color=color, position_key=key, move_uci=st.move.uci(), move_san=st.san,
                fsrs=new_fsrs_state(now), due=now, reps=0, lapses=0,
            )
            s.add(nodes[key])
    s.commit()
    return line, True


def delete_line(s: Session, user_id: int, line_id: int) -> bool:
    """Remove a linha e os nós que nenhuma outra linha usa."""
    line = s.get(RepertoireLine, line_id)
    if line is None or line.user_id != user_id:
        return False
    color = line.color
    s.delete(line)
    s.flush()
    used = set()
    c = _color(color)
    for other in _lines(s, user_id, color):
        used |= {position_key(st.board) for st in _user_steps(parse_line(other.moves), c)}
    for key, node in _nodes(s, user_id, color).items():
        if key not in used:
            s.delete(node)
    s.commit()
    return True


def _line_nodes(s: Session, line: RepertoireLine) -> list[tuple[Step, RepertoireNode]]:
    nodes = _nodes(s, line.user_id, line.color)
    out = []
    for st in _user_steps(parse_line(line.moves), _color(line.color)):
        node = nodes.get(position_key(st.board))
        if node is not None:
            out.append((st, node))
    return out


def public_line(s: Session, line: RepertoireLine, now: datetime) -> dict:
    pairs = _line_nodes(s, line)
    steps = parse_line(line.moves)
    return {
        "id": line.id,
        "color": line.color,
        "name": line.name,
        "eco": line.eco,
        "moves": line.moves,
        "moves_uci": [st.move.uci() for st in steps],
        "user_plies": [st.ply for st, _ in pairs],
        "due_plies": [st.ply for st, n in pairs if n.due <= now],
        "nodes": len(pairs),
        "due": sum(1 for _, n in pairs if n.due <= now),
        "new": sum(1 for _, n in pairs if n.reps == 0),
        "next_due": min((n.due for _, n in pairs), default=None),
        "drilled_at": line.drilled_at.isoformat() if line.drilled_at else None,
    }


def overview(s: Session, user_id: int, now: datetime | None = None) -> dict:
    now = now or utcnow()
    lines = [public_line(s, ln, now) for ln in _lines(s, user_id)]
    for ln in lines:
        if ln["next_due"] is not None:
            ln["next_due"] = ln["next_due"].isoformat()
    stats = {}
    for color in COLORS:
        nodes = _nodes(s, user_id, color).values()
        stats[color] = {
            "lines": sum(1 for ln in lines if ln["color"] == color),
            "nodes": len(nodes),
            "due": sum(1 for n in nodes if n.due <= now),
        }
    return {"lines": lines, "stats": stats}


def next_line(s: Session, user_id: int, color: str | None = None, now: datetime | None = None) -> dict | None:
    """Próxima linha para treinar: a com mais nós vencidos; sem nenhum, a
    treinada há mais tempo (treino livre)."""
    now = now or utcnow()
    lines = _lines(s, user_id, color)
    if not lines:
        return None
    pub = [(ln, public_line(s, ln, now)) for ln in lines]
    due = [x for x in pub if x[1]["due"]]
    if due:
        ln, p = max(due, key=lambda x: (x[1]["due"], -x[1]["next_due"].timestamp(), -x[0].id))
        p["practice"] = False
    else:
        epoch = datetime.min.replace(tzinfo=now.tzinfo)
        ln, p = min(pub, key=lambda x: (x[0].drilled_at or epoch, x[0].id))
        p["practice"] = True
    p["next_due"] = p["next_due"].isoformat() if p["next_due"] else None
    return p


def _grade_node(node: RepertoireNode, rating: fsrs.Rating, now: datetime) -> None:
    state = fsrs.Card.from_dict(node.fsrs)
    state, _ = SCHEDULER.review_card(state, rating, review_datetime=now)
    if rating == fsrs.Rating.Again and node.reps > 0:
        node.lapses += 1
    node.fsrs = state.to_dict()
    node.due = state.due
    node.reps += 1
    node.last_review = now


def answer(
    s: Session,
    user_id: int,
    line_id: int,
    ply: int,
    move: str,
    first_try: bool = True,
    hint_used: bool = False,
    now: datetime | None = None,
) -> dict:
    """Confere o lance do jogador no meio-lance `ply` da linha.

    Nota do nó (só na 1ª tentativa e se vencido): Good se acertou sem dica;
    Again se errou ou precisou da dica.
    """
    now = now or utcnow()
    line = s.get(RepertoireLine, line_id)
    if line is None or line.user_id != user_id:
        raise LookupError("Linha não encontrada.")
    steps = parse_line(line.moves)
    if not 0 <= ply < len(steps) or steps[ply].board.turn != _color(line.color):
        raise RepertoireError("Não é a sua vez neste ponto da linha.")
    st = steps[ply]
    try:
        mv = chess.Move.from_uci(move)
    except ValueError:
        raise RepertoireError(f"Lance inválido: {move}") from None
    if mv not in st.board.legal_moves:
        raise RepertoireError(f"Lance ilegal: {move}")
    correct = mv == st.move
    node = _nodes(s, user_id, line.color).get(position_key(st.board))
    graded = False
    if node is not None and first_try and node.due <= now:
        _grade_node(node, fsrs.Rating.Good if correct and not hint_used else fsrs.Rating.Again, now)
        graded = True
    last_user_ply = max(x.ply for x in _user_steps(steps, _color(line.color)))
    if correct and ply == last_user_ply:
        line.drilled_at = now
    s.commit()
    return {
        "correct": correct,
        "expected": {"uci": st.move.uci(), "san": st.san},
        "played_san": st.board.san(mv),
        "graded": graded,
        "next": interval_text(node.due, now) if graded else None,
        "done": correct and ply == last_user_ply,
    }


def check_game(
    s: Session, user_id: int, color: str, moves_san: list[str], now: datetime | None = None, grade: bool = True
) -> dict | None:
    """Primeiro desvio do repertório numa partida (lance do jogador diferente
    do nó), ou None se a partida seguiu o repertório enquanto ele existia.

    Com `grade`, o nó esquecido recebe nota Again (fonte: partida).
    """
    now = now or utcnow()
    c = _color(color)
    nodes = _nodes(s, user_id, color)
    if not nodes:
        return None
    board = chess.Board()
    for i, san in enumerate(moves_san):
        try:
            mv = board.parse_san(san)
        except ValueError:
            return None
        if board.turn == c:
            node = nodes.get(position_key(board))
            if node is None:  # fim do repertório ou o adversário saiu dele
                return None
            if node.move_uci != mv.uci():
                if grade:
                    _grade_node(node, fsrs.Rating.Again, now)
                    s.commit()
                return {
                    "deviation": True,
                    "ply": i,
                    "move_number": board.fullmove_number,
                    "played": board.san(mv),
                    "expected": node.move_san,
                }
        board.push(mv)
    return None
