"""Rating tático (Glicko-2) e seleção de puzzles pelo rating."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from chesscheck import exercises, glicko, puzzle_rating
from chesscheck.api import app
from chesscheck.db import PlayerRating, ensure_user, set_state

NOW = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)


# ------------------------------------------------------------- Glicko-2 ---

def test_glicko_matches_paper_example():
    # Exemplo do artigo de Glickman (2013).
    p = glicko.Rating(1500, 200, 0.06)
    r = glicko.update(p, [
        glicko.Result(glicko.Rating(1400, 30), 1),
        glicko.Result(glicko.Rating(1550, 100), 0),
        glicko.Result(glicko.Rating(1700, 300), 0),
    ], clamp=False)
    assert round(r.rating, 1) == 1464.1 and round(r.rd, 2) == 151.52 and round(r.vol, 5) == 0.06


def test_glicko_bounds_and_expectation():
    # Muitos resultados equilibrados num período: o desvio cairia abaixo do piso.
    games = [glicko.Result(glicko.Rating(1500, 30), i % 2) for i in range(400)]
    assert glicko.update(glicko.Rating(1500, 60), games, clamp=False).rd < glicko.MIN_RD
    assert glicko.update(glicko.Rating(1500, 60), games).rd == glicko.MIN_RD
    # Vencer sempre faz o rating subir, mas cada vez menos.
    p = glicko.Rating(1500, 100, 0.06)
    gains = []
    for _ in range(20):
        q = glicko.update(p, [glicko.Result(glicko.Rating(1500, 80), 1)])
        gains.append(q.rating - p.rating)
        p = q
    assert all(g > 0 for g in gains) and gains[-1] < gains[0]
    assert glicko.expected_score(glicko.Rating(1500, 80), glicko.Rating(1500, 80)) == pytest.approx(0.5)
    assert glicko.expected_score(glicko.Rating(1800, 80), glicko.Rating(1500, 80)) > 0.8
    assert glicko.inflate(glicko.Rating(1500, 50), 30).rd > 50
    assert glicko.inflate(glicko.Rating(1500, 340), 10_000).rd == glicko.MAX_RD


def test_upset_moves_rating_more():
    p = glicko.Rating(1500, 100, 0.06)
    easy = glicko.update(p, [glicko.Result(glicko.Rating(1100, 80), 0)])
    hard = glicko.update(p, [glicko.Result(glicko.Rating(1900, 80), 0)])
    assert (1500 - easy.rating) > (1500 - hard.rating) > 0


# ------------------------------------------------------------- domínio ----

@pytest.fixture
def s(fresh_db):
    session = fresh_db.session()
    ensure_user(session)
    yield session
    session.close()


def local(pid):
    return exercises.get_puzzle(pid)


def test_initial_rating_comes_from_declared_elo(s):
    set_state(s, 1, "rating", 1450)
    s.commit()
    r = puzzle_rating.get_rating(s, 1, NOW)
    assert r == {"rating": 1450, "rd": 250, "games": 0, "provisional": True}


def test_only_first_attempt_counts(s):
    p = local("P001")  # trilha 1: rating estimado 900
    assert exercises.puzzle_rating(p) == 900 and exercises.puzzle_rd(p) == exercises.LOCAL_PUZZLE_RD
    first = puzzle_rating.record_attempt(s, 1, p, win=False, reason="wrong", now=NOW)
    assert first["delta"] < 0 and first["games"] == 1 and not first["win"]
    assert puzzle_rating.record_attempt(s, 1, p, win=True, reason="solved", now=NOW) is None
    assert puzzle_rating.get_rating(s, 1, NOW)["games"] == 1


def test_rd_grows_while_inactive(s):
    puzzle_rating.record_attempt(s, 1, local("P001"), win=True, reason="solved", now=NOW)
    soon = puzzle_rating.get_rating(s, 1, NOW)["rd"]
    later = puzzle_rating.get_rating(s, 1, NOW + timedelta(days=60))["rd"]
    assert later > soon


def test_suggested_near_rating_and_stable(s):
    set_state(s, 1, "rating", 1300)
    s.commit()
    a = puzzle_rating.suggested(s, 1, limit=10, now=NOW)
    ratings = [p["rating"] for p in a["puzzles"]]
    assert len(ratings) == 10 and ratings == sorted(ratings)
    assert all(abs(r - 1300) <= 200 for r in ratings)
    assert puzzle_rating.suggested(s, 1, limit=10, now=NOW)["puzzles"] == a["puzzles"]  # estável
    first = exercises.get_puzzle(a["puzzles"][0]["id"])
    puzzle_rating.record_attempt(s, 1, first, win=True, reason="solved", now=NOW)
    b = puzzle_rating.suggested(s, 1, limit=10, now=NOW)
    assert first["id"] not in {p["id"] for p in b["puzzles"]}
    assert b["available"] == a["available"] - 1


def test_suggested_theme_filter_widens_window(s):
    set_state(s, 1, "rating", 600)
    s.commit()
    out = puzzle_rating.suggested(s, 1, limit=5, themes=["Promoção"], now=NOW)
    assert len(out["puzzles"]) == 5
    assert all("Promoção" in p["themes"] for p in out["puzzles"])


# ------------------------------------------------------------------ API ---

def test_api_wrong_then_solved_counts_once(fresh_db):
    c = TestClient(app)
    p = local("P115")  # mate em 2: Kxg2 g5 b8=D#
    r = c.post("/api/exercises/puzzle/P115/check", json={"step": 0, "move": "h1h2"}).json()
    assert not r["correct"] and r["rating"]["delta"] < 0
    r = c.post("/api/exercises/puzzle/P115/check", json={"step": 0, "move": "h1g2"}).json()
    assert r["correct"] and r["rating"] is None
    r = c.post("/api/exercises/puzzle/P115/check", json={"step": 2, "move": "b7b8q"}).json()
    assert r["done"] and r["rating"] is None
    assert c.get("/api/puzzles/rating").json()["games"] == 1
    hist = c.get("/api/puzzles/history").json()["attempts"]
    assert [(h["puzzle_id"], h["win"], h["reason"]) for h in hist] == [("P115", False, "wrong")]
    assert p["id"] == "P115"


def test_api_clean_solve_wins_and_hint_loses(fresh_db):
    c = TestClient(app)
    c.post("/api/exercises/puzzle/P115/check", json={"step": 0, "move": "h1g2"})
    r = c.post("/api/exercises/puzzle/P115/check", json={"step": 2, "move": "b7b8q"}).json()
    assert r["done"] and r["rating"]["win"] and r["rating"]["delta"] > 0
    h = c.post("/api/exercises/puzzle/P001/hint", json={"step": 0, "move": ""}).json()
    assert h["rating"]["delta"] < 0 and not h["rating"]["win"]
    again = c.post("/api/exercises/puzzle/P001/hint", json={"step": 0, "move": ""}).json()
    assert again["rating"] is None


def test_api_suggested_with_repeated_theme_params(fresh_db):
    c = TestClient(app)
    r = c.get("/api/puzzles/suggested", params=[("limit", 8), ("theme", "Mate em 1"), ("theme", "Promoção")]).json()
    assert len(r["puzzles"]) == 8 and r["rating"]["games"] == 0
    assert all({"Mate em 1", "Promoção"} & set(p["themes"]) for p in r["puzzles"])
    assert all("solution" not in p for p in r["puzzles"])


def test_public_puzzle_rating_flags_estimate():
    pub = exercises.public_puzzle(local("P200"))
    assert pub["rating_estimated"] and pub["rating"] == exercises.TRACK_MIDPOINT[local("P200")["track"]]
