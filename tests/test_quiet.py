"""Puzzles "sem tática" (chesscheck/quiet.py) e sua integração no app."""

import json
from pathlib import Path

import chess
import pytest
from fastapi.testclient import TestClient

from chesscheck import exercises, quiet, review
from chesscheck.api import app
from chesscheck.taxonomy import line_outcome

# 1.e4 e5 2.Nf3 Nc6: as brancas jogam.
FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"
BEST, GOOD2, GOOD3, TRAP = "f1b5", "f1c4", "d2d4", "f3e5"
REAL_FILE = Path(__file__).resolve().parent.parent / "chesscheck" / "data" / "quiet_puzzles.json"


def scores(**over):
    """Avaliação de todos os lances: bons (≤ 5 pontos), armadilha e o resto impreciso."""
    board = chess.Board(FEN)
    out = {m.uci(): (-50.0, [m.uci(), "a7a6"]) for m in board.legal_moves}  # imprecisos
    out[BEST] = (30.0, [BEST, "a7a6"])
    out[GOOD2] = (25.0, [GOOD2])
    out[GOOD3] = (20.0, [GOOD3])
    out[TRAP] = (-150.0, [TRAP, "c6e5"])
    for k, v in over.items():
        out[k] = v
    return out


def build(**kw):
    args = dict(puzzle_id="abc", fen=FEN, game_move=TRAP, best_pv=[BEST, "a7a6"], scores=scores(),
                rating=1300, track=3, url="https://lichess.org/x")
    args.update(kw)
    return quiet.build(**args)


def test_build_accepts_quiet_position():
    p = build()
    assert p["id"] == "Qabc" and p["type"] == "quiet" and p["goal"] == "quiet"
    assert p["solution"] == [BEST] and p["good"] == [BEST, GOOD2, GOOD3]
    assert p["game_move"] == TRAP and TRAP in p["traps"]
    assert p["drops"][BEST] == 0 and p["drops"][TRAP] >= quiet.TRAP_MIN_DROP
    assert set(p["drops"]) == {m.uci() for m in chess.Board(FEN).legal_moves}
    assert p["refutations"][TRAP] == [TRAP, "c6e5"] and BEST not in p["refutations"]
    assert p["themes"] == [quiet.THEME] and p["rating_rd"] == quiet.RATING_RD and p["track"] == 3


@pytest.mark.parametrize("over, why", [
    (dict(scores=scores(f3e5=(60.0, ["f3e5"]))), "melhor lance é captura"),
    (dict(scores={k: (v[0] + 400, v[1]) for k, v in scores().items()}), "posição já decidida"),
    (dict(game_move="a2a3"), "lance da partida não é armadilha"),
    (dict(scores={k: (25.0 if v[0] == -50 else v[0], v[1]) for k, v in scores().items()}), "qualquer lance serve"),
    (dict(scores=scores(f3e5=(-50.0, ["f3e5"]), a2a3=(-150.0, ["a2a3"])), game_move="a2a3"), "sem armadilha forçante"),
    (dict(fen="4k3/8/8/8/8/8/8/R3K3 b - - 0 1"), "poucos lances / outra posição"),
    (dict(game_move="e1e3"), "lance da partida ilegal"),
])
def test_build_rejects(over, why):
    if over.get("game_move") == "a2a3" and "scores" not in over:
        over["scores"] = scores()  # a2a3 é só impreciso
    assert build(**over) is None, why


def test_build_rejects_tactic_in_main_line():
    # Melhor lance tranquilo, mas a linha principal muda o material (Cxf7): há tática.
    fen = "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
    board = chess.Board(fen)
    sc = {m.uci(): (-100.0, [m.uci()]) for m in board.legal_moves}
    sc["f3g5"] = (60.0, ["f3g5"])
    sc["d2d3"] = (40.0, ["d2d3"])
    sc["f3e5"] = (-200.0, ["f3e5", "c6e5"])
    pv = ["f3g5", "d7d5", "e4d5", "f6d5", "g5f7"]
    assert line_outcome(board, [chess.Move.from_uci(u) for u in pv], chess.WHITE)[0] != 0
    assert quiet.build("t", fen, "f3e5", pv, sc, 1200, 2) is None


def test_build_rejects_good_promotion():
    fen = "6r1/2P4p/1B1k4/P7/8/2R2p1P/5Pr1/7K w - - 5 36"
    board = chess.Board(fen)
    sc = {m.uci(): (-200.0, [m.uci()]) for m in board.legal_moves}
    sc["c3c1"] = (40.0, ["c3c1"])
    sc["c7c8n"] = (38.0, ["c7c8n"])
    sc["h3h4"] = (-300.0, ["h3h4"])
    assert quiet.build("p", fen, "h3h4", ["c3c1"], sc, 1200, 2) is None
    sc["c7c8n"] = (-200.0, ["c7c8n"])
    assert quiet.build("p", fen, "h3h4", ["c3c1"], sc, 1200, 2) is not None


def test_analyze_rechecks_deciding_moves_deeper():
    board = chess.Board(FEN)
    shallow = scores()
    calls = []

    def root(b):
        return 30.0, [BEST, "a7a6"]

    def move(b, mv):
        return shallow[mv.uci()]

    def deep(b, mv):
        calls.append(mv.uci())
        # Na profundidade maior, Cc4 se mostra fraco.
        return (-120.0, [mv.uci()]) if mv.uci() == GOOD2 else shallow[mv.uci()]

    p = quiet.analyze(root, move, "abc", FEN, TRAP, 1300, 3, deep=deep)
    assert p["good"] == [BEST, GOOD3]
    assert set(calls) == {u for u, d in build()["drops"].items() if d < quiet.TRAP_MIN_DROP} | {TRAP}
    assert quiet.analyze(root, move, "abc", FEN, TRAP, 1300, 3, "https://lichess.org/x") == build()
    # Filtro barato: o melhor lance da raiz é forçante, nem avalia os lances.
    assert quiet.analyze(lambda b: (30.0, [TRAP]), move, "abc", FEN, TRAP, 1300, 3) is None
    assert board.fen() == FEN


def test_feedback_hides_good_moves_until_solved():
    p = build()
    bad = quiet.feedback(p, TRAP)
    assert bad["verdict"] == "bad" and bad["forcing"] and bad["san"] == "Nxe5"
    assert bad["line_san"] == ["Nxe5", "Nxe5"]
    assert "good_san" not in bad and "best_san" not in bad
    assert quiet.feedback(p, "a2a3")["verdict"] == "imprecise"
    good = quiet.feedback(p, GOOD2)
    assert good["verdict"] == "good" and good["best_san"] == "Bb5"
    assert good["good_san"] == ["Bb5", "d4"] and good["game_san"] == "Nxe5" and good["game_line_san"]


@pytest.fixture
def quiet_file(tmp_path, monkeypatch):
    path = tmp_path / "quiet.json"
    path.write_text(json.dumps({"puzzles": [build()]}), encoding="utf-8")
    monkeypatch.setattr(exercises, "QUIET_PATH", path)
    exercises.reload_puzzles()
    yield
    exercises.reload_puzzles()


def test_check_quiet_move(quiet_file):
    p = exercises.get_puzzle("Qabc")
    assert exercises.puzzle_rd(p) == quiet.RATING_RD and exercises.is_quiet(p)
    pub = exercises.public_puzzle(p)
    assert pub["type"] == "quiet" and pub["user_moves"] == 1 and pub["rating_estimated"]
    assert "good" not in pub and "drops" not in pub and "solution" not in pub
    wrong = exercises.check_puzzle_move(p, 0, TRAP)
    assert not wrong.correct and not wrong.done and wrong.feedback["verdict"] == "bad"
    assert wrong.fen == FEN
    ok = exercises.check_puzzle_move(p, 0, GOOD3)
    assert ok.correct and ok.done and ok.reply is None and ok.feedback["verdict"] == "good"
    with pytest.raises(ValueError):
        exercises.check_puzzle_move(p, 2, GOOD3)
    with pytest.raises(ValueError):
        exercises.check_puzzle_move(p, 0, "e1e3")


def test_quiet_puzzle_api_rating_and_card(fresh_db, quiet_file):
    c = TestClient(app)
    r = c.post("/api/exercises/puzzle/Qabc/check", json={"step": 0, "move": TRAP}).json()
    assert not r["correct"] and r["feedback"]["verdict"] == "bad" and r["rating"]["win"] is False
    r = c.post("/api/exercises/puzzle/Qabc/check", json={"step": 0, "move": BEST}).json()
    assert r["correct"] and r["done"] and r["rating"] is None  # só a 1ª tentativa conta
    assert c.post("/api/review/cards/puzzle/Qabc", json={}).json()["created"]
    card = c.get("/api/review/cards").json()["cards"][0]
    assert card["goal"] == "quiet" and card["tags"]["kind"] == "positional" and card["user_moves"] == 1
    sug = c.get("/api/puzzles/suggested", params={"theme": quiet.THEME}).json()
    assert sug["available"] == 0  # já tentado


def test_quiet_card_uses_engine_mode(fresh_db, quiet_file):
    from chesscheck.db import session

    with session() as s:
        card, created = review.add_puzzle_card(s, 1, exercises.get_puzzle("Qabc"))
        assert created and card.mode == "engine" and card.line == [BEST]
        assert card.meta["type"] == "quiet"


@pytest.mark.skipif(not REAL_FILE.exists(), reason="quiet_puzzles.json não gerado")
def test_real_quiet_file_is_valid():
    from chesscheck.lichess import track_for

    data = json.loads(REAL_FILE.read_text(encoding="utf-8"))
    puzzles = data["puzzles"]
    assert data["license"] == "CC0" and data["count"] == len(puzzles) > 0
    assert len({p["id"] for p in puzzles}) == len(puzzles)
    for p in puzzles:
        board = chess.Board(p["fen"])
        legal = {m.uci(): m for m in board.legal_moves}
        assert p["id"].startswith("Q") and p["type"] == "quiet" and not board.is_check(), p["id"]
        assert set(p["drops"]) == set(legal), p["id"]
        best = p["solution"][0]
        assert p["drops"][best] == 0 and not quiet.is_forcing(board, legal[best]), p["id"]
        assert p["good"] and best in p["good"], p["id"]
        assert not any(legal[u].promotion for u in p["good"]), p["id"]
        assert all(p["drops"][u] <= quiet.GOOD_MAX_DROP for u in p["good"]), p["id"]
        assert len(p["good"]) <= quiet.MAX_GOOD_FRACTION * len(legal), p["id"]
        assert p["drops"][p["game_move"]] >= quiet.TRAP_MIN_DROP, p["id"]
        assert p["traps"] and all(quiet.is_forcing(board, legal[u]) for u in p["traps"]), p["id"]
        assert abs(p["eval_cp"]) <= quiet.MAX_ABS_EVAL_CP, p["id"]
        assert p["track"] == track_for(p["rating"]), p["id"]
        for u, line in p["refutations"].items():
            b = board.copy()
            for x in line:
                mv = chess.Move.from_uci(x)
                assert mv in b.legal_moves, p["id"]
                b.push(mv)


def test_positional_errors_recommend_quiet_puzzles(fresh_db, quiet_file):
    from chesscheck.db import ensure_user
    from test_taxonomy import add_mistake, tags

    s = fresh_db.session()
    ensure_user(s)
    for i in range(3):
        add_mistake(s, i, "Mistake", tags("positional", "middlegame"))
    for i in range(3, 9):
        add_mistake(s, i, "Blunder", tags("tactical_defensive", "middlegame", "hanging_piece"))
    s.commit()
    recs = review.weaknesses(s, 1)["recommendations"]  # 3 de 9 = 33% posicionais
    quiet_rec = recs[-1]
    assert quiet_rec["motif"] == "positional" and quiet_rec["themes"] == [quiet.THEME]
    assert quiet_rec["puzzles"] == 1
    add_mistake(s, 9, "Blunder", tags("tactical_defensive", "middlegame", "hanging_piece"))
    for i in range(10, 13):
        add_mistake(s, i, "Blunder", tags("tactical_offensive", "middlegame", "fork"))
    s.commit()  # 3 de 13 = 23%: abaixo do limite
    assert all(r["motif"] != "positional" for r in review.weaknesses(s, 1)["recommendations"])
    s.close()
