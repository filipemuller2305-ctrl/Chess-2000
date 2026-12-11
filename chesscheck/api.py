"""API HTTP do ChessCheck 2000 (FastAPI).

Executar:  uvicorn chesscheck.api:app --reload
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import chess
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import ccat, curriculum, endgames, exercises, lessons, openings, puzzle_rating, repertoire, review
from .db import DEFAULT_USER_ID, Card, ensure_user, get_session, get_state, set_state, utcnow
from .analysis import analyze_game
from .classifier import classify_move, is_sacrifice
from .coach import CoachError, CoachRequest, explain
from .engine import Analyzer, EngineNotFound
from .play import FULL_STRENGTH, board_from, engine_move, game_state
from .winprob import centipawns_to_win_pct

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

app = FastAPI(title="ChessCheck 2000", version="0.1.0")
# Respostas grandes (lista de puzzles com a base do Lichess) vão comprimidas.
app.add_middleware(GZipMiddleware, minimum_size=2048)


# ---------------------------------------------------------------- modelos ---

class ClassifyIn(BaseModel):
    eval_best_cp: float
    eval_played_cp: float
    is_best_move: bool = False
    is_sacrifice: bool = False
    is_book: bool = False
    eval_second_best_cp: float | None = None
    opponent_last_delta_xp: float | None = None


class PositionIn(BaseModel):
    fen: str
    depth: int = Field(18, ge=6, le=30)


class MoveIn(BaseModel):
    fen: str
    move: str = Field(..., description="Lance em SAN ou UCI")
    depth: int = Field(18, ge=6, le=30)


class GameIn(BaseModel):
    pgn: str
    depth: int = Field(14, ge=6, le=30)
    user_color: Literal["white", "black"] | None = Field(
        None, description="Cor do jogador: salva a partida e cria os cards de revisão dos erros dele"
    )


class CoachIn(BaseModel):
    user_rating: int = Field(..., ge=100, le=3500)
    fen_before: str
    move_played: str
    classification: str
    eval_before: float
    eval_after: float
    best_engine_move: str | None = None
    pv_line: list[str] = []
    fen_after: str | None = None


class PlayMoveIn(BaseModel):
    start_fen: str = chess.STARTING_FEN
    moves: list[str] = Field(default_factory=list, description="Histórico em UCI")
    move: str | None = Field(None, description="Lance do usuário (UCI); vazio = vez da IA")
    rating: int = Field(1200, ge=400, le=FULL_STRENGTH)
    feedback: bool = True
    feedback_depth: int = Field(12, ge=6, le=20)


class PuzzleCheckIn(BaseModel):
    step: int = 0
    move: str


class DrillMoveIn(BaseModel):
    moves: list[str] = Field(default_factory=list)
    move: str


class ProgressIn(BaseModel):
    track_id: int
    acpl: float
    blunders_per_game: float | None = None
    tactics_accuracy: float | None = None


# -------------------------------------------------------------- utilidades --

def _board(fen: str) -> chess.Board:
    try:
        return chess.Board(fen)
    except ValueError as e:
        raise HTTPException(422, f"FEN inválido: {e}") from e


def _move(board: chess.Board, text: str) -> chess.Move:
    try:
        return board.parse_san(text)
    except ValueError:
        try:
            mv = chess.Move.from_uci(text)
        except ValueError as e:
            raise HTTPException(422, f"Lance inválido: {text}") from e
        if mv not in board.legal_moves:
            raise HTTPException(422, f"Lance ilegal: {text}")
        return mv


def _analyzer(depth: int) -> Analyzer:
    try:
        return Analyzer(depth=depth)
    except EngineNotFound as e:
        raise HTTPException(503, str(e)) from e


# --------------------------------------------------------------- rotas ----

@app.get("/api/health")
def health() -> dict:
    try:
        Analyzer()
        engine = True
    except EngineNotFound:
        engine = False
    return {"status": "ok", "engine": engine}


@app.post("/api/classify")
def classify(body: ClassifyIn) -> dict:
    """Classificação pura (sem engine), a partir de avaliações já calculadas."""
    return classify_move(**body.model_dump()).to_dict()


@app.post("/api/evaluate")
def evaluate(body: PositionIn) -> dict:
    board = _board(body.fen)
    with _analyzer(body.depth) as az:
        ev = az.evaluate(board)
    return {
        "eval_cp": ev.eval_cp,
        "win_pct": ev.win_pct,
        "pov": "white" if board.turn == chess.WHITE else "black",
        "best_move": board.san(ev.best_move) if ev.best_move else None,
        "pv": [m.uci() for m in ev.pv],
    }


@app.post("/api/analyze-move")
def analyze_move(body: MoveIn) -> dict:
    board = _board(body.fen)
    mv = _move(board, body.move)
    after = board.copy()
    after.push(mv)
    with _analyzer(body.depth) as az:
        ev_before = az.evaluate(board)
        ev_after = az.evaluate(after, multipv=1)
    is_best = ev_before.best_move == mv
    played_cp = ev_before.eval_cp if is_best else -ev_after.eval_cp
    second = ev_before.second_best_cp if ev_before.second_best_move != mv else None
    cls = classify_move(
        ev_before.eval_cp,
        played_cp,
        is_best_move=is_best,
        is_sacrifice=is_sacrifice(board, mv),
        eval_second_best_cp=second,
    )
    return {
        "move": board.san(mv),
        "fen_after": after.fen(),
        "eval_before": ev_before.eval_cp,
        "eval_after": played_cp,
        "best_engine_move": board.san(ev_before.best_move) if ev_before.best_move else None,
        "win_pct_before": round(centipawns_to_win_pct(ev_before.eval_cp) * 100, 2),
        "classification": cls.to_dict(),
    }


# ---------------------------------------------------------------- usuário --

def current_user(s: Session = Depends(get_session)) -> int:
    """Usuário da requisição. Hoje: o usuário padrão (sem autenticação).

    Quando o app for hospedado, só esta dependência muda (sessão/token).
    """
    ensure_user(s, DEFAULT_USER_ID)
    return DEFAULT_USER_ID


def user_tz(x_timezone: str | None = Header(None)):
    """Fuso do jogador (cabeçalho X-Timezone, nome IANA): define o "hoje"."""
    return review.timezone_for(x_timezone)


@app.post("/api/analyze-game")
def analyze(body: GameIn, s: Session = Depends(get_session)) -> dict:
    try:
        with _analyzer(body.depth) as az:
            result = analyze_game(body.pgn, az)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    out = result.to_dict()
    if body.user_color:
        user = current_user(s)
        out["review"] = review.save_game_cards(s, user, body.pgn, result, body.user_color)
        # Saiu do repertório? Só a primeira análise da partida conta como esquecimento.
        out["repertoire"] = repertoire.check_game(
            s, user, body.user_color, [m.san for m in result.moves], grade=not out["review"]["already_saved"]
        )
    return out


@app.post("/api/coach")
def coach(body: CoachIn) -> dict:
    board = _board(body.fen_before)
    _move(board, body.move_played)
    try:
        out = explain(CoachRequest(**body.model_dump()))
    except CoachError as e:
        raise HTTPException(503, str(e)) from e
    if "lines" not in out:  # Coach Claude: anexa a linha da engine para o tabuleiro
        from .coach_offline import line_dict, parse_moves

        start = _board(body.fen_before)
        pv = parse_moves(start, body.pv_line)
        out["lines"] = [ln for ln in [line_dict(start, pv, 8, "Linha da engine")] if ln]
    return out


class LineIn(BaseModel):
    fen: str
    moves: list[str] = []


@app.post("/api/line")
def line(body: LineIn) -> dict:
    """Aplica lances (UCI ou SAN) a uma posição: usado para explorar variantes."""
    board = _board(body.fen)
    out = []
    for m in body.moves:
        mv = _move(board, m)
        san = board.san(mv)
        board.push(mv)
        out.append({"san": san, "uci": mv.uci(), "fen": board.fen()})
    return {"moves": out, "state": game_state(board).to_dict()}


@app.get("/api/curriculum")
def get_curriculum() -> dict:
    return {
        "tracks": [t.to_dict() for t in curriculum.TRACKS],
        "ccat": curriculum.CCAT_PROTOCOL,
        "daily_routine": curriculum.DAILY_ROUTINE,
        "analysis_method": curriculum.ANALYSIS_METHOD,
    }


@app.get("/api/curriculum/rating/{rating}")
def track_for(rating: int) -> dict:
    return curriculum.track_for_rating(rating).to_dict()


@app.post("/api/progress")
def progress(body: ProgressIn) -> dict:
    try:
        return curriculum.evaluate_progress(**body.model_dump()).to_dict()
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


# ------------------------------------------------------------------ jogar ---

def _rebuild(start_fen: str, moves: list[str]) -> chess.Board:
    try:
        return board_from(start_fen, moves)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


def _engine_reply(board: chess.Board, rating: int) -> dict | None:
    if board.is_game_over(claim_draw=True):
        return None
    try:
        mv = engine_move(board, rating)
    except EngineNotFound as e:
        raise HTTPException(503, str(e)) from e
    san = board.san(mv)
    board.push(mv)
    return {"uci": mv.uci(), "san": san}


@app.post("/api/play/state")
def play_state(body: PlayMoveIn) -> dict:
    return game_state(_rebuild(body.start_fen, body.moves)).to_dict()


@app.post("/api/play/move")
def play_move(body: PlayMoveIn) -> dict:
    """Aplica o lance do usuário (com feedback opcional) e responde com a IA."""
    board = _rebuild(body.start_fen, body.moves)
    user = None
    if body.move:
        mv = _move(board, body.move)
        user = {"uci": mv.uci(), "san": board.san(mv), "fen_before": board.fen()}
        if body.feedback:
            with _analyzer(body.feedback_depth) as az:
                before = az.evaluate(board)
                after = board.copy()
                after.push(mv)
                ev_after = az.evaluate(after, multipv=1)
            is_best = before.best_move == mv
            played_cp = before.eval_cp if is_best else -ev_after.eval_cp
            second = before.second_best_cp if before.second_best_move != mv else None
            user["classification"] = classify_move(
                before.eval_cp,
                played_cp,
                is_best_move=is_best,
                is_sacrifice=is_sacrifice(board, mv),
                eval_second_best_cp=second,
            ).to_dict()
            user["eval_before"] = before.eval_cp
            user["eval_after"] = played_cp
            user["best_engine_move"] = board.san(before.best_move) if before.best_move else None
            user["pv_line"] = [m.uci() for m in before.pv[:8]]
        board.push(mv)
    reply = _engine_reply(board, body.rating)
    return {"user_move": user, "engine_move": reply, "state": game_state(board).to_dict()}


# ------------------------------------------------------------- exercícios --

@app.get("/api/exercises")
def list_exercises() -> dict:
    return {
        "puzzles": [exercises.public_puzzle(p) for p in exercises.load_puzzles()],
        "drills": [d.to_dict() for d in exercises.DRILLS],
        "endgame_units": endgames.curriculum(),
    }


@app.post("/api/exercises/puzzle/{puzzle_id}/check")
def check_puzzle(
    puzzle_id: str, body: PuzzleCheckIn, s: Session = Depends(get_session), user: int = Depends(current_user)
) -> dict:
    """Confere um lance do puzzle.

    A primeira tentativa de cada puzzle mexe no rating tático: o primeiro lance
    errado é derrota; terminar sem erro (e sem dica) é vitória.
    """
    puzzle = exercises.get_puzzle(puzzle_id)
    if puzzle is None:
        raise HTTPException(404, "Exercício não encontrado.")
    try:
        result = exercises.check_puzzle_move(puzzle, body.step, body.move)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    out = result.to_dict()
    out["rating"] = None
    if not result.correct:
        out["rating"] = puzzle_rating.record_attempt(s, user, puzzle, win=False, reason="wrong")
    elif result.done:
        out["rating"] = puzzle_rating.record_attempt(s, user, puzzle, win=True, reason="solved")
    board = chess.Board(result.fen)
    out["legal_moves"] = [m.uci() for m in board.legal_moves]
    out["is_check"] = board.is_check()
    return out


@app.post("/api/exercises/puzzle/{puzzle_id}/hint")
def puzzle_hint(
    puzzle_id: str, body: PuzzleCheckIn, s: Session = Depends(get_session), user: int = Depends(current_user)
) -> dict:
    """Lance correto do passo atual (o campo `move` é ignorado).

    Na primeira tentativa, pedir dica conta como derrota no rating tático.
    """
    puzzle = exercises.get_puzzle(puzzle_id)
    if puzzle is None:
        raise HTTPException(404, "Exercício não encontrado.")
    sol = puzzle["solution"]
    if body.step < 0 or body.step >= len(sol) or body.step % 2:
        raise HTTPException(422, "Passo inválido.")
    rating = puzzle_rating.record_attempt(s, user, puzzle, win=False, reason="hint")
    return {"move": sol[body.step], "rating": rating}


@app.get("/api/puzzles/rating")
def get_puzzle_rating(s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    """Rating tático (Glicko-2) do jogador."""
    return puzzle_rating.get_rating(s, user)


@app.get("/api/puzzles/suggested")
def suggested_puzzles(
    limit: int = Query(20, ge=1, le=100),
    theme: list[str] = Query(default_factory=list, description="Filtra por tema (pode repetir)"),
    s: Session = Depends(get_session),
    user: int = Depends(current_user),
) -> dict:
    """Puzzles ainda não tentados, perto do seu rating tático."""
    return puzzle_rating.suggested(s, user, limit=limit, themes=theme)


@app.get("/api/puzzles/history")
def puzzle_history(
    limit: int = Query(30, ge=1, le=200), s: Session = Depends(get_session), user: int = Depends(current_user)
) -> dict:
    return {"attempts": puzzle_rating.history(s, user, limit)}


@app.post("/api/exercises/drill/{drill_id}/move")
def drill_move(drill_id: str, body: DrillMoveIn) -> dict:
    drill = exercises.get_drill(drill_id)
    if drill is None:
        raise HTTPException(404, "Drill não encontrado.")
    board = _rebuild(drill.fen, body.moves)
    user_color = chess.Board(drill.fen).turn
    if board.turn != user_color:
        raise HTTPException(422, "Não é a sua vez.")
    mv = _move(board, body.move)
    user = {"uci": mv.uci(), "san": board.san(mv)}
    board.push(mv)
    user_moves = (len(body.moves) // 2) + 1
    status = exercises.judge_drill(drill, board, user_moves, pending_reply=True)
    reply = None
    if status.state == "playing":
        reply = _engine_reply(board, FULL_STRENGTH)
        try:
            ev = exercises.drill_eval(board, user_color)
        except EngineNotFound as e:
            raise HTTPException(503, str(e)) from e
        status = exercises.judge_drill(drill, board, user_moves, ev)
    return {
        "user_move": user,
        "engine_move": reply,
        "status": status.__dict__,
        "state": game_state(board).to_dict(),
    }


# ------------------------------------------------------------ aberturas --

class RepertoireLineIn(BaseModel):
    color: Literal["white", "black"]
    moves: list[str] = Field(..., description="Lances em SAN (ou UCI) desde a posição inicial")
    name: str | None = Field(None, max_length=200)


class RepertoireAnswerIn(BaseModel):
    ply: int = Field(..., ge=0)
    move: str
    first_try: bool = True
    hint_used: bool = False


@app.get("/api/openings/search")
def openings_search(q: str = "", limit: int = Query(20, ge=1, le=100)) -> dict:
    """Busca no ECO (nome em português ou inglês, ou código). Sem `q`, as linhas curadas."""
    if not q.strip():
        return {"openings": [
            {"eco": eco, "name": name, "name_en": name, "moves": line.split()} for eco, name, line in openings.BOOK_LINES
        ]}
    return {"openings": [o.to_dict() for o in openings.search(q, limit)]}


@app.get("/api/openings/name")
def opening_name(moves: str = "") -> dict:
    """Nome da abertura para uma sequência de lances SAN separados por espaço."""
    match = openings.book_match(moves.split())
    return {"eco": match[0], "name": match[1]} if match else {"eco": None, "name": None}


@app.get("/api/repertoire")
def get_repertoire(s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    return repertoire.overview(s, user)


@app.post("/api/repertoire/lines")
def add_repertoire_line(
    body: RepertoireLineIn, s: Session = Depends(get_session), user: int = Depends(current_user)
) -> dict:
    try:
        line, created = repertoire.add_line(s, user, body.color, body.moves, body.name)
    except repertoire.RepertoireConflict as e:
        raise HTTPException(409, str(e)) from e
    except repertoire.RepertoireError as e:
        raise HTTPException(422, str(e)) from e
    return {"created": created, "line": repertoire.public_line(s, line, utcnow()) | {"next_due": None}}


@app.delete("/api/repertoire/lines/{line_id}")
def delete_repertoire_line(line_id: int, s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    if not repertoire.delete_line(s, user, line_id):
        raise HTTPException(404, "Linha não encontrada.")
    return {"deleted": True}


@app.get("/api/repertoire/next")
def next_repertoire_line(
    color: Literal["white", "black"] | None = None, s: Session = Depends(get_session), user: int = Depends(current_user)
) -> dict:
    """Próxima linha para treinar (a com mais nós vencidos)."""
    return {"line": repertoire.next_line(s, user, color)}


@app.post("/api/repertoire/lines/{line_id}/answer")
def answer_repertoire(
    line_id: int, body: RepertoireAnswerIn, s: Session = Depends(get_session), user: int = Depends(current_user)
) -> dict:
    try:
        return repertoire.answer(s, user, line_id, body.ply, body.move, body.first_try, body.hint_used)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except repertoire.RepertoireError as e:
        raise HTTPException(422, str(e)) from e


# ------------------------------------------------------ revisão espaçada --

class ReviewMoveIn(BaseModel):
    moves: list[str] = Field(default_factory=list, description="Lances já jogados a partir do FEN do card (UCI)")
    move: str = ""
    hint_used: bool = False
    elapsed_ms: int | None = Field(None, ge=0)


class StateIn(BaseModel):
    value: object = None


class ImportIn(BaseModel):
    state: dict = Field(default_factory=dict)
    mistakes: list[dict] = Field(default_factory=list)


MAX_STATE_BYTES = 512_000


def _card(s: Session, user: int, card_id: int) -> Card:
    card = s.get(Card, card_id)
    if card is None or card.user_id != user:
        raise HTTPException(404, "Card não encontrado.")
    return card


def _review_out(card: Card, rating, now, recorded: bool) -> dict:
    return {
        "recorded": recorded,
        "rating": int(rating),
        "rating_name": review.RATING_NAMES[int(rating)],
        "next_due": card.due.isoformat() if recorded else None,
        "interval": review.interval_text(card.due, now) if recorded else None,
        "suspended": card.suspended,
    }


@app.get("/api/review/queue")
def review_queue(s: Session = Depends(get_session), user: int = Depends(current_user), tz=Depends(user_tz)) -> dict:
    now = utcnow()
    cards = review.queue(s, user, now, tz)
    return {
        "cards": [review.public_card(c, now, in_queue=True) for c in cards],
        "stats": review.stats(s, user, now, tz),
    }


@app.get("/api/review/stats")
def review_stats(s: Session = Depends(get_session), user: int = Depends(current_user), tz=Depends(user_tz)) -> dict:
    return review.stats(s, user, utcnow(), tz)


@app.get("/api/review/cards")
def review_cards(s: Session = Depends(get_session), user: int = Depends(current_user), tz=Depends(user_tz)) -> dict:
    """Todos os cards: os da fila de hoje primeiro, depois por vencimento."""
    from sqlalchemy import select

    now = utcnow()
    in_queue = {c.id for c in review.queue(s, user, now, tz)}
    cards = s.scalars(select(Card).where(Card.user_id == user).order_by(Card.due)).all()
    cards = sorted(cards, key=lambda c: (c.id not in in_queue, c.suspended, c.due))
    return {"cards": [review.public_card(c, now, c.id in in_queue) for c in cards]}


@app.post("/api/review/cards/puzzle/{puzzle_id}")
def review_add_puzzle(puzzle_id: str, s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    puzzle = exercises.get_puzzle(puzzle_id)
    if puzzle is None:
        raise HTTPException(404, "Exercício não encontrado.")
    card, created = review.add_puzzle_card(s, user, puzzle)
    return {"card_id": card.id, "created": created}


@app.post("/api/review/{card_id}/move")
def review_move(card_id: int, body: ReviewMoveIn, s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    """Confere um lance da revisão. Ao terminar, registra a nota no FSRS.

    A nota só é registrada se o card estiver vencido; fora disso é treino livre.
    """
    card = _card(s, user, card_id)
    now = utcnow()
    due = review.is_due(card, now)
    try:
        r = review.judge_step(card, body.moves, body.move)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except EngineNotFound as e:
        raise HTTPException(503, str(e)) from e
    out = {
        "correct": r.correct,
        "done": r.done,
        "outcome": r.outcome,
        "user_move": r.user_move,
        "reply": r.reply,
        "solution": r.solution,
        "state": game_state(r.board).to_dict(),
        "review": None,
        "reveal": None,
    }
    if r.done:
        rating = review.grade(r.outcome, body.hint_used, body.elapsed_ms, r.user_moves_made)
        if due:
            review.apply_review(s, card, rating, now, r.outcome, elapsed_ms=body.elapsed_ms, hint_used=body.hint_used)
            s.commit()
        out["review"] = _review_out(card, rating, now, due)
        out["reveal"] = review.reveal(card)
    return out


@app.post("/api/review/{card_id}/hint")
def review_hint(card_id: int, body: ReviewMoveIn, s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    """Dica: a casa da peça que deve ser movida (não o destino)."""
    card = _card(s, user, card_id)
    try:
        move = review.hint_move(card, body.moves)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except EngineNotFound as e:
        raise HTTPException(503, str(e)) from e
    return {"square": move[:2]}


@app.post("/api/review/{card_id}/give-up")
def review_give_up(card_id: int, body: ReviewMoveIn, s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    """Pediu a solução: conta como Again e mostra a linha."""
    card = _card(s, user, card_id)
    now = utcnow()
    try:
        move = review.hint_move(card, body.moves)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except EngineNotFound as e:
        raise HTTPException(503, str(e)) from e
    rating = review.grade("gave_up", body.hint_used, body.elapsed_ms, 0)
    due = review.is_due(card, now)
    if due:
        review.apply_review(s, card, rating, now, "gave_up", elapsed_ms=body.elapsed_ms, hint_used=body.hint_used)
        s.commit()
    board = review._replay(card, body.moves)
    mv = chess.Move.from_uci(move)
    return {
        "solution": {"uci": move, "san": board.san(mv)},
        "review": _review_out(card, rating, now, due),
        "reveal": review.reveal(card),
    }


@app.post("/api/review/{card_id}/unsuspend")
def review_unsuspend(card_id: int, s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    """Reativa um card suspenso (ponto cego): ele volta para a fila agora."""
    card = _card(s, user, card_id)
    card.suspended = False
    card.lapses = 0
    card.due = utcnow()
    s.commit()
    return review.public_card(card, utcnow())


@app.post("/api/review/retag")
def review_retag(s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    """Classifica pela taxonomia os cards sem tags (ex.: migrados do navegador)."""
    try:
        return review.retag_cards(s, user)
    except EngineNotFound as e:
        raise HTTPException(503, str(e)) from e


# ------------------------------------------------------------- taxonomia --

@app.get("/api/taxonomy")
def taxonomy_labels() -> dict:
    """Rótulos em português dos códigos da taxonomia de erros."""
    from . import taxonomy

    return {
        "version": taxonomy.TAXONOMY_VERSION,
        "phases": taxonomy.PHASE_PT,
        "kinds": taxonomy.KIND_PT,
        "motifs": taxonomy.MOTIF_PT,
    }


@app.get("/api/weaknesses")
def weaknesses(s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    """Perfil de fraquezas: tipo, fase e motivo dos erros das suas partidas."""
    return review.weaknesses(s, user)


@app.get("/api/lessons")
def list_lessons(s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    """Lições temáticas com o progresso da prática e as recomendadas pelos seus erros."""
    recommended = [x["id"] for x in review.weaknesses(s, user)["lessons"]]
    return {"lessons": lessons.overview(s, user, recommended), "recommended": recommended}


def _lesson_or_404(lesson_id: str) -> None:
    if lesson_id not in lessons.BY_ID:
        raise HTTPException(404, "Lição não encontrada.")


@app.get("/api/lessons/{lesson_id}")
def get_lesson(lesson_id: str, s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    """Explicação, exemplos (com solução) e os 10 puzzles da prática (sem solução)."""
    _lesson_or_404(lesson_id)
    return lessons.detail(s, user, lesson_id)


@app.post("/api/lessons/{lesson_id}/examples/{index}/check")
def check_lesson_example(lesson_id: str, index: int, body: PuzzleCheckIn) -> dict:
    """Confere um lance num exemplo da lição (mesma regra dos puzzles; não mexe no rating)."""
    _lesson_or_404(lesson_id)
    examples = lessons.BY_ID[lesson_id].examples
    if not 0 <= index < len(examples):
        raise HTTPException(404, "Exemplo não encontrado.")
    ex = examples[index]
    try:
        result = exercises.check_puzzle_move({"fen": ex.fen, "solution": list(ex.solution)}, body.step, body.move)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    out = result.to_dict()
    board = chess.Board(result.fen)
    out["legal_moves"] = [m.uci() for m in board.legal_moves]
    out["is_check"] = board.is_check()
    return out


@app.post("/api/lessons/{lesson_id}/new-set")
def new_lesson_set(lesson_id: str, s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    """Sorteia outro conjunto de prática (primeiro os puzzles ainda não tentados)."""
    _lesson_or_404(lesson_id)
    return lessons.detail(s, user, lesson_id, new_set=True)


class ThreatsCheckIn(BaseModel):
    ref: str
    marked: list[str] = Field(default_factory=list, max_length=16)
    mate: bool = False


class BlunderAnswerIn(BaseModel):
    safe: bool


class BlunderRefuteIn(BaseModel):
    move: str = Field(min_length=4, max_length=5)


def _ccat_call(fn, *args):
    try:
        return fn(*args)
    except ccat.CcatError as e:
        raise HTTPException(422, str(e)) from e


@app.get("/api/ccat/threats/next")
def ccat_threats_next(s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    """Posição para o modo Ameaças (sem a resposta)."""
    return _ccat_call(ccat.pick_threat_position, user, ccat.answered_count(s, user, "threats"))


@app.post("/api/ccat/threats/check")
def ccat_threats_check(body: ThreatsCheckIn, s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    """Confere as peças marcadas e a ameaça de mate; mostra todas as ameaças."""
    if exercises.get_puzzle(body.ref) is None:
        raise HTTPException(404, "Posição não encontrada.")
    return _ccat_call(ccat.check_threats, s, user, body.ref, body.marked, body.mate)


@app.get("/api/ccat/blunder/next")
def ccat_blunder_next(s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    """Posição e lance candidato perto do rating tático (sem dizer se é seguro)."""
    rating = puzzle_rating.get_rating(s, user)["rating"]
    return {"item": ccat.pick_blunder(s, user, rating), "available": len(ccat.blunder_items())}


@app.post("/api/ccat/blunder/{item_id}/answer")
def ccat_blunder_answer(item_id: str, body: BlunderAnswerIn, s: Session = Depends(get_session),
                        user: int = Depends(current_user)) -> dict:
    if ccat.get_blunder_item(item_id) is None:
        raise HTTPException(404, "Item não encontrado.")
    return _ccat_call(ccat.answer_blunder, s, user, item_id, body.safe)


@app.post("/api/ccat/blunder/{item_id}/refute")
def ccat_blunder_refute(item_id: str, body: BlunderRefuteIn, s: Session = Depends(get_session),
                        user: int = Depends(current_user)) -> dict:
    if ccat.get_blunder_item(item_id) is None:
        raise HTTPException(404, "Item não encontrado.")
    return _ccat_call(ccat.refute_blunder, s, user, item_id, body.move)


@app.get("/api/ccat/stats")
def ccat_stats(s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    """Acertos por modo; no blunder check, lances ruins deixados passar e alarmes falsos."""
    return ccat.stats(s, user)


# ------------------------------------------------- estado do jogador ------

@app.get("/api/user/state")
def user_state(s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    return get_state(s, user)


@app.put("/api/user/state/{key}")
def put_user_state(key: str, body: StateIn, s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    if key not in review.STATE_KEYS:
        raise HTTPException(404, f"Chave desconhecida: {key}")
    if len(body.model_dump_json()) > MAX_STATE_BYTES:
        raise HTTPException(413, "Valor grande demais.")
    set_state(s, user, key, body.value)
    s.commit()
    return {"ok": True}


@app.post("/api/import")
def import_local(body: ImportIn, s: Session = Depends(get_session), user: int = Depends(current_user)) -> dict:
    """Migra o progresso salvo no navegador (localStorage) para o servidor."""
    return review.import_local(s, user, body.state, body.mistakes)


# --------------------------------------------------------------- frontend --

if WEB_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")
