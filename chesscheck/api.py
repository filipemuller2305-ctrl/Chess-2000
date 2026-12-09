"""API HTTP do ChessCheck 2000 (FastAPI).

Executar:  uvicorn chesscheck.api:app --reload
"""

from __future__ import annotations

from pathlib import Path

import chess
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import curriculum
from .analysis import analyze_game
from .classifier import classify_move, is_sacrifice
from .coach import CoachError, CoachRequest, explain_move
from .engine import Analyzer, EngineNotFound
from .winprob import centipawns_to_win_pct

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

app = FastAPI(title="ChessCheck 2000", version="0.1.0")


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


@app.post("/api/analyze-game")
def analyze(body: GameIn) -> dict:
    try:
        with _analyzer(body.depth) as az:
            result = analyze_game(body.pgn, az)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return result.to_dict()


@app.post("/api/coach")
def coach(body: CoachIn) -> dict:
    board = _board(body.fen_before)
    _move(board, body.move_played)
    try:
        return explain_move(CoachRequest(**body.model_dump()))
    except CoachError as e:
        raise HTTPException(503, str(e)) from e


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


# --------------------------------------------------------------- frontend --

if WEB_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")
