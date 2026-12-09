import random

import chess
import pytest
from fastapi.testclient import TestClient

from chesscheck import exercises
from chesscheck.api import app
from chesscheck.engine import EngineNotFound, find_stockfish
from chesscheck.play import choose_weighted, engine_move, temperature_for

try:
    find_stockfish()
    HAS_ENGINE = True
except EngineNotFound:
    HAS_ENGINE = False
needs_engine = pytest.mark.skipif(not HAS_ENGINE, reason="Stockfish não instalado")

MATE_IN_1 = "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4"


# ------------------------------------------------------------------ IA -----

def test_temperature_decreases_with_rating():
    assert temperature_for(800) > temperature_for(1100) > temperature_for(1350) == 30


def test_choose_weighted_prefers_best():
    a, b = chess.Move.from_uci("e2e4"), chess.Move.from_uci("a2a3")
    rng = random.Random(1)
    picks = [choose_weighted([(a, 50), (b, -400)], 30, rng) for _ in range(200)]
    assert picks.count(a) > 190


@needs_engine
@pytest.mark.parametrize("rating", [800, 1200, 1600, 3200])
def test_engine_move_is_legal(rating):
    board = chess.Board()
    assert engine_move(board, rating, think_time=0.05) in board.legal_moves


@needs_engine
def test_engine_takes_mate_in_one_even_when_weak():
    # Pretas perdem a dama ou levam mate; aqui é a vez das Brancas com Qxf7#.
    board = chess.Board(MATE_IN_1)
    for seed in range(5):
        assert engine_move(board, 800, rng=random.Random(seed)).uci() == "h5f7"


# ------------------------------------------------------------- puzzles -----

PUZZLE = {
    "id": "T1",
    "track": 2,
    "themes": ["Garfo"],
    # Nf5+ descobre a torre contra a dama; Kg6; Rxd8.
    "fen": "3q4/8/7k/8/3N4/8/8/3R2K1 w - - 0 1",
    "solution": ["d4f5", "h6g6", "d1d8"],
    "mate_in": None,
}


def test_puzzle_correct_sequence():
    r = exercises.check_puzzle_move(PUZZLE, 0, "d4f5")
    assert r.correct and not r.done and r.reply == "h6g6" and r.next_step == 2
    r = exercises.check_puzzle_move(PUZZLE, 2, "d1d8")
    assert r.correct and r.done


def test_puzzle_wrong_move():
    r = exercises.check_puzzle_move(PUZZLE, 0, "d4e6")
    assert not r.correct and r.solution_move == "d4f5"
    assert r.fen == chess.Board(PUZZLE["fen"]).fen()


def test_puzzle_accepts_alternative_mate():
    p = {"fen": MATE_IN_1, "solution": ["h5f7"], "themes": [], "track": 1}
    assert exercises.check_puzzle_move(p, 0, "h5f7").done
    with pytest.raises(ValueError):
        exercises.check_puzzle_move(p, 0, "h5h8")  # ilegal


def test_bundled_puzzles_are_legal():
    for p in exercises.load_puzzles():
        board = chess.Board(p["fen"])
        assert 1 <= p["track"] <= 6
        assert len(p["solution"]) % 2 == 1
        for uci in p["solution"]:
            mv = chess.Move.from_uci(uci)
            assert mv in board.legal_moves, (p["id"], uci)
            board.push(mv)
        if p.get("mate_in"):
            assert board.is_checkmate(), p["id"]


# -------------------------------------------------------------- drills -----

def _drill(drill_id):
    d = exercises.get_drill(drill_id)
    assert d is not None
    return d


def test_drills_are_valid_positions():
    ids = [d.id for d in exercises.DRILLS]
    assert len(ids) == len(set(ids))
    for d in exercises.DRILLS:
        assert chess.Board(d.fen).is_valid(), d.id


def test_judge_mate_goal():
    d = _drill("D01")
    mated = chess.Board("3k4/3Q4/3K4/8/8/8/8/8 b - - 0 1")
    assert exercises.judge_drill(d, mated, 5).state == "success"
    stalemate = chess.Board("k7/2Q5/1K6/8/8/8/8/8 b - - 0 1")
    assert exercises.judge_drill(d, stalemate, 5).state == "failed"
    assert exercises.judge_drill(d, chess.Board(d.fen), 15).state == "failed"
    assert exercises.judge_drill(d, chess.Board(d.fen), 3).state == "playing"


def test_judge_draw_goal():
    d = _drill("D08")
    assert exercises.judge_drill(d, chess.Board(d.fen), 30).state == "success"
    promoted = chess.Board("4Q3/8/r7/5K2/8/8/8/2k5 b - - 0 1")
    assert exercises.judge_drill(d, promoted, 10).state == "failed"


def test_judge_promote_and_win_goals():
    d = _drill("D07")
    promoted = chess.Board("1Q1k4/8/8/8/8/8/r7/2R1K3 b - - 0 1")
    assert exercises.judge_drill(d, promoted, 5).state == "success"
    d10 = _drill("D10")
    bare = chess.Board("3k4/8/8/8/8/8/8/4K2Q b - - 0 1")
    assert exercises.judge_drill(d10, bare, 10).state == "success"


# ----------------------------------------------------------------- API -----

@needs_engine
def test_api_play_flow():
    client = TestClient(app)
    r = client.post("/api/play/move", json={"moves": [], "move": "e2e4", "rating": 1000, "feedback": True,
                                            "feedback_depth": 8})
    assert r.status_code == 200
    body = r.json()
    assert body["user_move"]["san"] == "e4"
    assert body["user_move"]["classification"]["label"]
    assert body["engine_move"] and body["state"]["turn"] == "white"
    # IA joga primeiro quando o usuário é das Pretas.
    r = client.post("/api/play/move", json={"moves": [], "move": None, "rating": 1500})
    assert r.json()["user_move"] is None and r.json()["state"]["turn"] == "black"
    assert client.post("/api/play/move", json={"moves": [], "move": "e2e5"}).status_code == 422


@needs_engine
def test_api_drill_flow():
    client = TestClient(app)
    r = client.post("/api/exercises/drill/D01/move", json={"moves": [], "move": "d1d3"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"]["state"] == "playing" and body["engine_move"]


def test_api_exercises_hide_solution():
    client = TestClient(app)
    data = client.get("/api/exercises").json()
    assert len(data["drills"]) == len(exercises.DRILLS)
    for p in data["puzzles"]:
        assert "solution" not in p


def test_api_line_variation():
    client = TestClient(app)
    start = chess.STARTING_FEN
    r = client.post("/api/line", json={"fen": start, "moves": ["e2e4", "e5", "g1f3"]})
    assert r.status_code == 200
    body = r.json()
    assert [m["san"] for m in body["moves"]] == ["e4", "e5", "Nf3"]
    assert body["moves"][-1]["fen"].startswith("rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2")
    assert body["state"]["turn"] == "black" and len(body["state"]["legal_moves"]) > 0
    assert client.post("/api/line", json={"fen": start, "moves": ["e2e5"]}).status_code == 422


@needs_engine
def test_coach_returns_playable_lines():
    client = TestClient(app)
    # 3.Bc4 Nd4?! 4.Nxe5? — o Coach deve devolver a linha do lance e a melhor linha.
    fen = "r1bqkbnr/pppp1ppp/8/4p3/2BnP3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
    r = client.post("/api/coach", json={
        "user_rating": 1200, "fen_before": fen, "move_played": "Nxe5", "classification": "Mistake",
        "eval_before": 50, "eval_after": -150, "best_engine_move": "Nxd4", "pv_line": ["f3d4", "e5d4"]})
    assert r.status_code == 200
    lines = r.json()["lines"]
    assert lines and lines[0]["moves"][0]["san"] == "Nxe5"
    assert any(ln["moves"][0]["san"] == "Nxd4" for ln in lines)
    for ln in lines:
        b = chess.Board(ln["start_fen"])
        for m in ln["moves"]:
            b.push_uci(m["uci"])
            assert b.fen() == m["fen"]
