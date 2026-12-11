"""Repertório de aberturas (chesscheck/repertoire.py) e suas rotas."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from chesscheck import repertoire
from chesscheck.api import app
from chesscheck.db import RepertoireNode, ensure_user, utcnow

ITALIAN = ["e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "c3"]
TWO_KNIGHTS = ["e4", "e5", "Nf3", "Nc6", "Bc4", "Nf6", "d3"]
PETROV = ["e4", "e5", "Nf3", "Nf6", "Nxe5"]


@pytest.fixture
def s(fresh_db):
    session = fresh_db.session()
    ensure_user(session)
    yield session
    session.close()


def nodes(s, color="white"):
    return {n.move_san: n for n in s.query(RepertoireNode).filter_by(color=color)}


def test_lines_share_nodes_as_a_tree(s):
    a, created = repertoire.add_line(s, 1, "white", ITALIAN)
    assert created and a.name.startswith("Jogo Italiano") and a.eco.startswith("C5")
    assert set(nodes(s)) == {"e4", "Nf3", "Bc4", "c3"}
    repertoire.add_line(s, 1, "white", TWO_KNIGHTS)  # o adversário varia: nova folha
    repertoire.add_line(s, 1, "white", PETROV)
    assert set(nodes(s)) == {"e4", "Nf3", "Bc4", "c3", "d3", "Nxe5"}
    again, created = repertoire.add_line(s, 1, "white", ITALIAN)
    assert not created and again.id == a.id


def test_conflicting_user_move_is_rejected(s):
    repertoire.add_line(s, 1, "white", ITALIAN)
    with pytest.raises(repertoire.RepertoireConflict) as e:
        repertoire.add_line(s, 1, "white", ["e4", "e5", "Nf3", "Nc6", "Bb5"])
    assert e.value.existing_san == "Bc4" and e.value.line_san == "Bb5" and e.value.ply == 4
    # Na outra cor, a mesma posição não conflita (é a vez do adversário).
    repertoire.add_line(s, 1, "black", ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6"])
    assert set(nodes(s, "black")) == {"e5", "Nc6", "a6"}


@pytest.mark.parametrize("moves, msg", [
    ([], "vazia"),
    (["e4", "e5", "Ke3"], "inválido"),
    (["e4"], "lance seu"),  # pretas sem nenhum lance próprio
])
def test_invalid_lines(s, moves, msg):
    with pytest.raises(repertoire.RepertoireError, match=msg):
        repertoire.add_line(s, 1, "black", moves)


def test_accepts_uci_and_check_suffixes(s):
    line, _ = repertoire.add_line(s, 1, "white", ["e2e4", "e7e5", "Qh5", "Nc6", "Bc4", "Nf6", "Qxf7#"])
    assert line.moves[-1] == "Qxf7#" and line.moves[0] == "e4"


def test_delete_line_removes_orphan_nodes_only(s):
    a, _ = repertoire.add_line(s, 1, "white", ITALIAN)
    repertoire.add_line(s, 1, "white", TWO_KNIGHTS)
    assert repertoire.delete_line(s, 1, a.id)
    assert set(nodes(s)) == {"e4", "Nf3", "Bc4", "d3"}
    assert not repertoire.delete_line(s, 1, a.id)


def test_answer_grades_only_due_nodes_on_first_try(s):
    now = utcnow()
    line, _ = repertoire.add_line(s, 1, "white", ITALIAN, now=now)
    r = repertoire.answer(s, 1, line.id, 0, "e2e4", now=now)
    assert r["correct"] and r["graded"] and not r["done"]
    assert nodes(s)["e4"].reps == 1 and nodes(s)["e4"].due > now
    # Não vencido: treino livre, sem nota.
    assert not repertoire.answer(s, 1, line.id, 0, "e2e4", now=now)["graded"]
    wrong = repertoire.answer(s, 1, line.id, 2, "b1c3", now=now)
    assert not wrong["correct"] and wrong["expected"]["san"] == "Nf3" and wrong["graded"]
    assert nodes(s)["Nf3"].reps == 1  # Again
    # Segunda tentativa (first_try=False) não conta de novo.
    assert not repertoire.answer(s, 1, line.id, 2, "g1f3", first_try=False, now=now)["graded"]
    done = repertoire.answer(s, 1, line.id, 6, "c2c3", now=now)
    assert done["done"] and s.get(type(line), line.id).drilled_at is not None
    with pytest.raises(repertoire.RepertoireError):
        repertoire.answer(s, 1, line.id, 1, "e7e5", now=now)  # vez do adversário
    with pytest.raises(repertoire.RepertoireError):
        repertoire.answer(s, 1, line.id, 0, "e2e5", now=now)


def test_next_line_prefers_due_then_oldest_practice(s):
    now = utcnow()
    a, _ = repertoire.add_line(s, 1, "white", ITALIAN, now=now)
    b, _ = repertoire.add_line(s, 1, "white", TWO_KNIGHTS, now=now)
    nxt = repertoire.next_line(s, 1, "white", now=now)
    assert nxt["id"] == a.id and not nxt["practice"] and nxt["due"] == 4
    for ply, mv in [(0, "e2e4"), (2, "g1f3"), (4, "f1c4"), (6, "c2c3")]:
        repertoire.answer(s, 1, a.id, ply, mv, now=now)
    nxt = repertoire.next_line(s, 1, "white", now=now)
    assert nxt["id"] == b.id and nxt["due"] == 1 and nxt["due_plies"] == [6]
    repertoire.answer(s, 1, b.id, 6, "d2d3", now=now)
    later = now + timedelta(minutes=1)
    practice = repertoire.next_line(s, 1, "white", now=later)
    assert practice["practice"] and practice["id"] == a.id  # treinada há mais tempo
    assert repertoire.next_line(s, 1, "black", now=now) is None


def test_check_game_finds_deviation_and_grades(s):
    now = utcnow()
    repertoire.add_line(s, 1, "white", ITALIAN, now=now)
    game = ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6"]
    dev = repertoire.check_game(s, 1, "white", game, now=now)
    assert dev == {"deviation": True, "ply": 4, "move_number": 3, "played": "Bb5", "expected": "Bc4"}
    assert nodes(s)["Bc4"].reps == 1
    assert repertoire.check_game(s, 1, "white", ["e4", "c5", "Nf3"], now=now) is None  # adversário saiu
    assert repertoire.check_game(s, 1, "white", ITALIAN + ["Nf6"], now=now) is None
    assert repertoire.check_game(s, 1, "black", game, now=now) is None


def test_api_flow(fresh_db):
    c = TestClient(app)
    assert c.get("/api/openings/search").json()["openings"]  # linhas curadas
    found = c.get("/api/openings/search", params={"q": "caro kann advance"}).json()["openings"]
    assert found and "Caro-Kann" in found[0]["name"]
    assert "Najdorf" in c.get("/api/openings/name", params={"moves": "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6"}).json()["name"]
    r = c.post("/api/repertoire/lines", json={"color": "black", "moves": found[0]["moves"]})
    assert r.status_code == 200 and r.json()["created"]
    line = r.json()["line"]
    assert c.post("/api/repertoire/lines", json={"color": "black", "moves": ["e4", "c6", "d4", "e6"]}).status_code == 409
    assert c.post("/api/repertoire/lines", json={"color": "black", "moves": ["e4", "x9"]}).status_code == 422
    rep = c.get("/api/repertoire").json()
    assert rep["stats"]["black"]["lines"] == 1 and rep["stats"]["black"]["due"] == len(line["user_plies"])
    nxt = c.get("/api/repertoire/next", params={"color": "black"}).json()["line"]
    ply = nxt["user_plies"][0]
    ans = c.post(f"/api/repertoire/lines/{nxt['id']}/answer", json={"ply": ply, "move": nxt["moves_uci"][ply]}).json()
    assert ans["correct"] and ans["graded"]
    assert c.post("/api/repertoire/lines/999/answer", json={"ply": 1, "move": "e7e5"}).status_code == 404
    assert c.delete(f"/api/repertoire/lines/{line['id']}").json()["deleted"]
    assert c.get("/api/repertoire").json()["lines"] == []


def test_hint_grades_again(s):
    now = utcnow()
    line, _ = repertoire.add_line(s, 1, "white", ITALIAN, now=now)
    r = repertoire.answer(s, 1, line.id, 0, "e2e4", hint_used=True, now=now)
    assert r["correct"] and r["graded"]
    e4 = nodes(s)["e4"]
    assert e4.due - now < timedelta(hours=1)  # Again: volta logo
