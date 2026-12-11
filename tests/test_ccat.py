"""Modos CCAT (chesscheck/ccat.py): Ameaças e Blunder check, e suas rotas."""

import json
from collections import Counter

import chess
import pytest
from fastapi.testclient import TestClient

from chesscheck import ccat
from chesscheck.api import app
from chesscheck.db import ensure_user

ITEMS = [
    {  # Qxd5?? exd5: a dama cai para um peão defendido.
        "id": "Bt1u", "fen": "4k3/8/4p3/3p4/8/8/8/3QK3 w - - 0 1", "move": "d1d5", "san": "Qxd5",
        "safe": False, "eval_before": 0, "eval_after": -900, "rating": 1200, "track": 3,
        "refutations": ["e6d5"], "refutation_san": "exd5", "line_san": ["exd5"], "url": "",
    },
    {
        "id": "Bt2s", "fen": "4k3/8/4p3/3p4/8/8/8/3QK3 w - - 0 1", "move": "d1d4", "san": "Qd4",
        "safe": True, "eval_before": 0, "eval_after": 0, "rating": 1250, "track": 3,
        "refutations": [], "refutation_san": None, "line_san": ["Kd7"], "url": "",
    },
    {
        "id": "Bt3u", "fen": "4k3/8/4p3/3p4/8/8/8/3QK3 w - - 0 1", "move": "d1d5", "san": "Qxd5",
        "safe": False, "eval_before": 0, "eval_after": -900, "rating": 2300, "track": 6,
        "refutations": ["e6d5"], "refutation_san": "exd5", "line_san": ["exd5"], "url": "",
    },
]


@pytest.fixture
def s(fresh_db):
    session = fresh_db.session()
    ensure_user(session)
    yield session
    session.close()


@pytest.fixture
def items(tmp_path, monkeypatch):
    path = tmp_path / "blunder_checks.json"
    path.write_text(json.dumps({"items": ITEMS}), encoding="utf-8")
    monkeypatch.setattr(ccat, "BLUNDER_PATH", path)
    ccat.reload_blunder_items()
    yield ITEMS
    ccat.reload_blunder_items()


# ------------------------------------------------------------- ameaças ----

def test_threatened_piece_by_pawn():
    t = ccat.threats(chess.Board("4k3/8/3p4/4N3/8/8/8/4K3 w - - 0 1"))
    assert t["pieces"] == [{"square": "e5", "piece": "cavalo", "value": 3, "gain": 3, "attackers": ["dxe5"]}]
    assert t["mates"] == []


def test_defended_piece_attacked_by_equal_piece_is_not_a_threat():
    # Bxe5 fxe5: troca igual, nada a perder.
    t = ccat.threats(chess.Board("4k3/8/8/4N3/5P2/2b5/8/7K w - - 0 1"))
    assert t["pieces"] == []


def test_defended_rook_attacked_by_knight_is_a_threat():
    t = ccat.threats(chess.Board("4k3/8/2n5/8/3R4/4P3/8/7K w - - 0 1"))
    assert [(x["square"], x["gain"]) for x in t["pieces"]] == [("d4", 2)]  # torre (5) por cavalo (3)


def test_pinned_attacker_does_not_count():
    # O cavalo preto de c6 está cravado no rei pela torre de c1: não pode capturar em d4.
    t = ccat.threats(chess.Board("2k5/8/2n5/8/3B4/8/8/2R4K w - - 0 1"))
    assert t["pieces"] == []


def test_mate_threat_and_pawns_ignored():
    t = ccat.threats(chess.Board("r5k1/8/8/8/8/2p5/1P3PPP/6K1 w - - 0 1"))
    assert t["mates"] == ["Ra1#"] and t["pieces"] == []  # peão de b2 atacado não entra


def test_in_check_is_rejected():
    with pytest.raises(ccat.CcatError):
        ccat.threats(chess.Board("4k3/8/8/8/8/8/4r3/4K3 w - - 0 1"))


def test_pick_threat_position_is_stable_and_valid():
    a = ccat.pick_threat_position(1, 0)
    assert a == ccat.pick_threat_position(1, 0)
    board = chess.Board(a["fen"])
    assert not board.is_check() and a["user_color"] == ("white" if board.turn else "black")
    assert "pieces" not in a and "mates" not in a  # a resposta não vai para o cliente
    cats = Counter(ccat._threat_category(ccat.threats(chess.Board(ccat.pick_threat_position(1, n)["fen"])))
                   for n in range(30))
    assert len(cats) >= 2  # a resposta varia


def test_check_threats_records_first_answer(s):
    p = ccat.pick_threat_position(1, 0)
    truth = ccat.threats(chess.Board(p["fen"]))
    squares = [x["square"] for x in truth["pieces"]]
    r = ccat.check_threats(s, 1, p["ref"], squares, bool(truth["mates"]))
    assert r["correct"] and r["recorded"] and not r["missed"] and not r["extra"]
    again = ccat.check_threats(s, 1, p["ref"], squares + ["a1"], not truth["mates"])
    assert not again["correct"] and not again["recorded"] and "a1" in again["extra"] and not again["mate_ok"]
    st = ccat.stats(s, 1)["threats"]
    assert (st["answered"], st["correct"], st["recent_accuracy"]) == (1, 1, 100)
    with pytest.raises(ccat.CcatError):
        ccat.check_threats(s, 1, p["ref"], ["z9"], False)


# ------------------------------------------------------- blunder check ----

def test_pick_blunder_near_rating_and_unanswered(s, items):
    first = ccat.pick_blunder(s, 1, 1200)
    assert first["id"] in {"Bt1u", "Bt2s"} and "safe" not in first and "refutations" not in first
    assert ccat.pick_blunder(s, 1, 1200) == first  # estável até responder
    ccat.answer_blunder(s, 1, "Bt1u", safe=False)
    ccat.answer_blunder(s, 1, "Bt2s", safe=True)
    # Os dois perto de 1200 foram respondidos: a janela se abre até o de 2300.
    assert ccat.pick_blunder(s, 1, 1200)["id"] == "Bt3u"
    ccat.answer_blunder(s, 1, "Bt3u", safe=True)
    assert ccat.pick_blunder(s, 1, 1200) is None


def test_blunder_answer_and_refutation(s, items):
    wrong = ccat.answer_blunder(s, 1, "Bt1u", safe=True)
    assert not wrong["correct"] and not wrong["refute"] and wrong["verdict"]["refutation_san"] == "exd5"

    ok = ccat.answer_blunder(s, 1, "Bt3u", safe=False)
    assert ok["correct"] and ok["refute"] and "verdict" not in ok and "e6d5" in ok["legal_moves"]
    miss = ccat.refute_blunder(s, 1, "Bt3u", "e8e7")
    assert not miss["found"] and miss["played_san"] == "Ke7" and miss["verdict"]["refutation_san"] == "exd5"
    # Só a primeira tentativa de refutação fica registrada.
    assert ccat.refute_blunder(s, 1, "Bt3u", "e6d5")["found"]

    false_alarm = ccat.answer_blunder(s, 1, "Bt2s", safe=False)
    assert not false_alarm["correct"] and false_alarm["verdict"]["safe"]
    with pytest.raises(ccat.CcatError):
        ccat.refute_blunder(s, 1, "Bt2s", "e8d7")
    with pytest.raises(ccat.CcatError):
        ccat.refute_blunder(s, 1, "Bt1u", "a1a2")

    st = ccat.stats(s, 1)["blunder"]
    assert (st["answered"], st["correct"], st["missed"], st["false_alarms"]) == (3, 1, 1, 1)
    assert (st["refutations_tried"], st["refutations_found"]) == (1, 0)


# ------------------------------------------------------- dados reais -------

def test_real_blunder_dataset():
    path = ccat.Path(ccat.__file__).resolve().parent / "data" / "blunder_checks.json"
    if not path.exists():
        pytest.skip("blunder_checks.json ausente")
    items = json.loads(path.read_text(encoding="utf-8"))["items"]
    assert len({it["id"] for it in items}) == len(items) >= 300
    kinds = Counter(it["safe"] for it in items)
    assert abs(kinds[True] - kinds[False]) <= 0.2 * len(items)
    for it in items:
        board = chess.Board(it["fen"])
        mv = chess.Move.from_uci(it["move"])
        assert mv in board.legal_moves and board.san(mv) == it["san"], it["id"]
        board.push(mv)
        if it["safe"]:
            assert it["refutations"] == [] and it["eval_before"] - it["eval_after"] <= 40
        else:
            assert it["refutations"] and it["eval_before"] - it["eval_after"] >= 200, it["id"]
            assert all(chess.Move.from_uci(r) in board.legal_moves for r in it["refutations"])


# ---------------------------------------------------------------- rotas ---

def test_ccat_routes(fresh_db, items):
    c = TestClient(app)
    p = c.get("/api/ccat/threats/next").json()
    truth = ccat.threats(chess.Board(p["fen"]))
    r = c.post("/api/ccat/threats/check", json={"ref": p["ref"], "marked": [], "mate": False}).json()
    assert r["correct"] == (not truth["pieces"] and not truth["mates"])
    assert c.post("/api/ccat/threats/check", json={"ref": "nada", "marked": []}).status_code == 404
    assert c.post("/api/ccat/threats/check", json={"ref": p["ref"], "marked": ["x1"]}).status_code == 422

    b = c.get("/api/ccat/blunder/next").json()
    assert b["available"] == 3 and b["item"]["id"].startswith("Bt")
    a = c.post(f"/api/ccat/blunder/{b['item']['id']}/answer", json={"safe": True}).json()
    assert "correct" in a
    assert c.post("/api/ccat/blunder/nada/answer", json={"safe": True}).status_code == 404
    assert c.post("/api/ccat/blunder/Bt2s/refute", json={"move": "e8d7"}).status_code == 422
    st = c.get("/api/ccat/stats").json()
    assert st["threats"]["answered"] == 1 and st["blunder"]["answered"] == 1
