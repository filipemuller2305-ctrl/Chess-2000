"""Lições temáticas (chesscheck/lessons.py) e suas rotas."""

import json

import chess
import pytest
from fastapi.testclient import TestClient

from chesscheck import exercises, lessons, puzzle_rating, taxonomy
from chesscheck.api import app
from chesscheck.db import LessonProgress, ensure_user
from chesscheck.lichess import THEME_PT
from chesscheck.quiet import THEME as QUIET_THEME


@pytest.fixture
def s(fresh_db):
    session = fresh_db.session()
    ensure_user(session)
    yield session
    session.close()


# ------------------------------------------------------------- conteúdo ---

@pytest.mark.parametrize("lesson", lessons.LESSONS, ids=lambda x: x.id)
def test_lesson_content(lesson):
    assert len(lesson.examples) == 3
    assert lesson.title and lesson.summary and lesson.body and len(lesson.checklist) >= 3
    assert lesson.themes or lesson.min_plies
    for ex in lesson.examples:
        board = chess.Board(ex.fen)
        assert board.is_valid(), ex.fen
        if ex.last_move:
            assert chess.Move.from_uci(ex.last_move).to_square in board.piece_map()
        # O enunciado diz quem joga.
        assert ex.prompt.startswith("Brancas" if board.turn == chess.WHITE else "Pretas")
        for uci in ex.solution:
            move = chess.Move.from_uci(uci)
            assert move in board.legal_moves, (lesson.id, ex.fen, uci)
            board.push(move)
        # A solução termina num lance do aluno.
        assert len(ex.solution) % 2 == 1
        if "mate" in ex.prompt.lower():
            assert board.is_checkmate(), (lesson.id, ex.fen)
        d = ex.to_dict()
        assert len(d["solution_san"]) == len(ex.solution) and d["user_color"] in ("white", "black")


def test_every_taxonomy_code_has_a_lesson():
    for code in (*taxonomy.MOTIFS, *taxonomy.KINDS):
        assert lessons.lesson_for(code) in lessons.BY_ID, code
    assert len(lessons.BY_CODE) == len(taxonomy.MOTIFS) + len(taxonomy.KINDS)  # nenhum código repetido
    assert lessons.lesson_for(None) is None and lessons.lesson_for("xyz") is None


def test_practice_themes_exist():
    known = set(THEME_PT.values()) | {QUIET_THEME, "Combinação"}
    for lesson in lessons.LESSONS:
        assert set(lesson.themes) <= known, lesson.id


def test_lichess_examples_match_the_real_puzzles():
    # O conftest esconde o arquivo do Lichess dos outros testes; aqui ele é lido direto.
    path = exercises.DATA_DIR / "lichess_puzzles.json"
    if not path.exists():
        pytest.skip("arquivo de puzzles do Lichess ausente")
    data = json.loads(path.read_text(encoding="utf-8"))
    by_id = {p["id"]: p for p in (data["puzzles"] if isinstance(data, dict) else data)}
    for lesson in lessons.LESSONS:
        for ex in lesson.examples:
            if ex.source:
                p = by_id[ex.source]
                assert (p["fen"], p["solution"], p["last_move"]) == (ex.fen, list(ex.solution), ex.last_move)


# -------------------------------------------------------------- prática ---

def test_pick_practice_prefers_unattempted_near_rating():
    mate = lessons.BY_ID["mate"]
    pool = lessons.practice_pool(mate)
    assert len(pool) > 10
    ids = lessons.pick_practice(mate, 1200, set())
    assert len(ids) == 10 and len(set(ids)) == 10
    ratings = [exercises.puzzle_rating(exercises.get_puzzle(i)) for i in ids]
    assert ratings == sorted(ratings)
    # Os já tentados vão para o fim da fila.
    again = lessons.pick_practice(mate, 1200, set(ids))
    assert not set(again) & set(ids)


def test_practice_excludes_examples_and_respects_min_plies(monkeypatch):
    calc = lessons.BY_ID["calculation"]
    assert all(len(p["solution"]) >= 5 for p in lessons.practice_pool(calc))
    some = lessons.practice_pool(lessons.BY_ID["mate"])[0]["id"]
    monkeypatch.setattr(lessons, "EXAMPLE_PUZZLES", {some})
    assert some not in {p["id"] for p in lessons.practice_pool(lessons.BY_ID["mate"])}


def test_detail_keeps_the_set_and_tracks_attempts(s):
    d = lessons.detail(s, 1, "mate")
    ids = [p["id"] for p in d["puzzles"]]
    assert len(ids) == 10 and d["progress"] == {**d["progress"], "total": 10, "done": 0, "wins": 0}
    assert all("solution" not in p and p["attempt"] is None for p in d["puzzles"])
    assert lessons.detail(s, 1, "mate")["puzzles"] == d["puzzles"]  # estável entre visitas

    puzzle_rating.record_attempt(s, 1, exercises.get_puzzle(ids[0]), win=True, reason="solved")
    puzzle_rating.record_attempt(s, 1, exercises.get_puzzle(ids[1]), win=False, reason="wrong")
    d = lessons.detail(s, 1, "mate")
    assert (d["progress"]["done"], d["progress"]["wins"]) == (2, 1)
    assert [p["attempt"] for p in d["puzzles"][:2]] == ["win", "loss"]
    assert d["progress"]["completed_at"] is None

    for i in ids[2:]:
        puzzle_rating.record_attempt(s, 1, exercises.get_puzzle(i), win=True, reason="solved")
    over = {x["id"]: x for x in lessons.overview(s, 1, ["mate"])}
    assert over["mate"]["progress"]["done"] == 10 and over["mate"]["progress"]["completed_at"]
    assert over["mate"]["recommended"] and over["fork"]["progress"] is None

    fresh = lessons.detail(s, 1, "mate", new_set=True)
    assert not {p["id"] for p in fresh["puzzles"]} & set(ids)
    assert fresh["progress"]["done"] == 0 and fresh["progress"]["completed_at"] is None


def test_detail_drops_puzzles_missing_from_the_base(s):
    lessons.detail(s, 1, "fork")
    row = s.get(LessonProgress, (1, "fork"))
    row.puzzle_ids = row.puzzle_ids[:3] + ["NAO-EXISTE"]
    s.commit()
    d = lessons.detail(s, 1, "fork")
    assert len(d["puzzles"]) == 3 and d["progress"]["total"] == 4


def test_lesson_without_local_puzzles_has_empty_practice(s):
    # Sem os arquivos do Lichess, "defesa" não tem puzzles: a lição abre assim mesmo.
    d = lessons.detail(s, 1, "defense")
    assert d["puzzles"] == [] and d["progress"]["total"] == 0 and len(d["examples"]) == 3


# ---------------------------------------------------------------- rotas ---

def test_lesson_routes(fresh_db):
    c = TestClient(app)
    r = c.get("/api/lessons").json()
    assert [x["id"] for x in r["lessons"]] == [x.id for x in lessons.LESSONS] and r["recommended"] == []
    assert c.get("/api/lessons/nada").status_code == 404

    d = c.get("/api/lessons/fork").json()
    assert d["examples"][0]["solution_san"][0] == "Nxc7+" and len(d["puzzles"]) == 10
    again = c.post("/api/lessons/fork/new-set").json()
    # Mesmo sem tentativas, o conjunto novo evita o anterior (há 32 garfos locais).
    assert not {p["id"] for p in again["puzzles"]} & {p["id"] for p in d["puzzles"]}


def test_example_check_route(fresh_db):
    c = TestClient(app)
    url = "/api/lessons/fork/examples/0/check"
    wrong = c.post(url, json={"step": 0, "move": "g1h1"}).json()
    assert not wrong["correct"] and wrong["solution_move"] == "b5c7"
    ok = c.post(url, json={"step": 0, "move": "b5c7"}).json()
    assert ok["correct"] and ok["reply"] == "e8d8" and not ok["done"] and ok["is_check"] is False
    end = c.post(url, json={"step": 2, "move": "c7a8"}).json()
    assert end["correct"] and end["done"]
    assert c.post(url, json={"step": 0, "move": "a1a8"}).status_code == 422  # ilegal
    assert c.post("/api/lessons/fork/examples/9/check", json={"step": 0, "move": "b5c7"}).status_code == 404
    # Qualquer mate serve, como nos puzzles.
    m = c.post("/api/lessons/mate/examples/0/check", json={"step": 0, "move": "d1d8"}).json()
    assert m["correct"] and m["done"]
