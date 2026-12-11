"""Revisão espaçada: notas, fila diária, leeches, validação e criação de cards."""

from datetime import datetime, timedelta, timezone

import chess
import fsrs
import pytest
from fastapi.testclient import TestClient

from chesscheck import review
from chesscheck.analysis import analyze_game
from chesscheck.api import app
from chesscheck.db import Card, Review, ensure_user
from chesscheck.engine import Analyzer, EngineNotFound, find_stockfish
from chesscheck.exercises import get_puzzle, load_puzzles

try:
    find_stockfish()
    HAS_ENGINE = True
except EngineNotFound:
    HAS_ENGINE = False
needs_engine = pytest.mark.skipif(not HAS_ENGINE, reason="Stockfish não instalado")

NOW = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)
MATE_IN_1 = "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4"
# Dama preta pendurada: Cc3xd5 e Ce3xd5 ganham a dama.
HANGING_QUEEN = "4k3/8/8/3q4/8/2N1N3/8/R3K3 w Q - 0 1"
PUZZLE = "P115"  # mate em 2: Kxg2 g5 b8=D#


@pytest.fixture
def s(fresh_db):
    session = fresh_db.session()
    ensure_user(session)
    yield session
    session.close()


@pytest.fixture
def client(fresh_db):
    return TestClient(app)


def make_card(s, fen, line, user_moves=None, mode="engine", played="", now=NOW):
    card = review._new_card(
        1, now, source="mistake", ref="t", position_key=review.position_key(fen) + played,
        fen=fen, played_uci=played, mode=mode, line=line,
        user_moves=user_moves or review.line_user_moves(fen, line), meta={"played_san": "?", "label": "Blunder"},
    )
    s.add(card)
    s.commit()
    return card


# ----------------------------------------------------------- funções puras --

@pytest.mark.parametrize("outcome,hint,ms,moves,expected", [
    ("fail", False, 1000, 1, fsrs.Rating.Again),
    ("gave_up", False, None, 0, fsrs.Rating.Again),
    ("partial", False, 1000, 2, fsrs.Rating.Hard),
    ("pass", True, 1000, 2, fsrs.Rating.Hard),
    ("pass", False, 60_000, 2, fsrs.Rating.Good),
    ("pass", False, None, 2, fsrs.Rating.Good),
    ("pass", False, 15_000, 2, fsrs.Rating.Easy),
])
def test_grade(outcome, hint, ms, moves, expected):
    assert review.grade(outcome, hint, ms, moves) == expected


def test_line_user_moves_stops_at_mate():
    assert review.line_user_moves(MATE_IN_1, ["h5f7"]) == 1
    assert review.line_user_moves(HANGING_QUEEN, ["c3d5"]) == 2
    assert review.line_user_moves(get_puzzle(PUZZLE)["fen"], get_puzzle(PUZZLE)["solution"]) == 2


def test_position_key_ignores_move_counters():
    a = "4k3/8/8/3q4/8/2N1N3/8/R3K3 w Q - 0 1"
    b = "4k3/8/8/3q4/8/2N1N3/8/R3K3 w Q - 7 30"
    assert review.position_key(a) == review.position_key(b)


def test_day_start_uses_player_timezone():
    tz = review.timezone_for("America/Sao_Paulo")
    late = datetime(2026, 12, 12, 1, 0, tzinfo=timezone.utc)  # 22h do dia 11 em SP
    assert review.day_start(late, tz) == datetime(2026, 12, 11, 3, 0, tzinfo=timezone.utc)
    assert review.timezone_for("Nada/Isso") == timezone.utc


# ------------------------------------------------------ fila e agendamento --

def test_daily_new_limit(s):
    for p in load_puzzles()[:12]:
        review.add_puzzle_card(s, 1, p, now=NOW)
    q = review.queue(s, 1, NOW, timezone.utc)
    assert len(q) == review.NEW_PER_DAY
    review.apply_review(s, q[0], fsrs.Rating.Good, NOW, "pass")
    s.commit()
    later = NOW + timedelta(seconds=30)
    q2 = review.queue(s, 1, later, timezone.utc)
    assert q[0] not in q2  # aprendendo: volta em alguns minutos
    assert sum(1 for c in q2 if c.reps == 0) == review.NEW_PER_DAY - 1
    # No dia seguinte o limite de novos zera e o card revisado está vencido.
    q3 = review.queue(s, 1, NOW + timedelta(days=1), timezone.utc)
    assert q[0] in q3 and sum(1 for c in q3 if c.reps == 0) == min(11, review.NEW_PER_DAY)


def test_leech_is_suspended(s):
    card = make_card(s, HANGING_QUEEN, ["c3d5"])
    t = NOW
    review.apply_review(s, card, fsrs.Rating.Good, t, "pass")
    for _ in range(review.LEECH_LAPSES):
        t += timedelta(days=1)
        review.apply_review(s, card, fsrs.Rating.Again, t, "fail")
    s.commit()
    assert card.lapses == review.LEECH_LAPSES and card.suspended
    assert card not in review.queue(s, 1, t + timedelta(days=30), timezone.utc)


def test_puzzle_card_dedup(s):
    p = get_puzzle(PUZZLE)
    c1, created1 = review.add_puzzle_card(s, 1, p)
    c2, created2 = review.add_puzzle_card(s, 1, p)
    assert created1 and not created2 and c1.id == c2.id


# ------------------------------------------- revisão via API (sem engine) --

def test_exact_card_partial_is_hard(client):
    cid = client.post(f"/api/review/cards/puzzle/{PUZZLE}").json()["card_id"]
    q = client.get("/api/review/queue").json()
    assert [c["id"] for c in q["cards"]] == [cid] and "solution" not in q["cards"][0]

    r = client.post(f"/api/review/{cid}/move", json={"moves": [], "move": "h1g2"}).json()
    assert r["correct"] and not r["done"] and r["reply"]["uci"] == "g6g5"
    r = client.post(f"/api/review/{cid}/move", json={"moves": ["h1g2", "g6g5"], "move": "d7d8"}).json()
    assert not r["correct"] and r["done"] and r["outcome"] == "partial"
    assert r["solution"]["uci"] == "b7b8q"
    assert r["review"]["recorded"] and r["review"]["rating_name"] == "Hard"
    assert r["reveal"]["solution_san"][0] == "Kxg2"

    # O card não está mais vencido: nova tentativa é treino livre (não registra).
    r = client.post(f"/api/review/{cid}/move", json={"moves": [], "move": "h1h2"}).json()
    assert r["outcome"] == "fail" and not r["review"]["recorded"]
    stats = client.get("/api/review/stats").json()
    assert stats["done_today"] == 1 and stats["total_cards"] == 1


def test_exact_card_pass_and_mate_shortcut(client):
    cid = client.post(f"/api/review/cards/puzzle/{PUZZLE}").json()["card_id"]
    client.post(f"/api/review/{cid}/move", json={"moves": [], "move": "h1g2"})
    r = client.post(f"/api/review/{cid}/move",
                    json={"moves": ["h1g2", "g6g5"], "move": "b7b8q", "elapsed_ms": 5000}).json()
    assert r["correct"] and r["done"] and r["outcome"] == "pass"
    assert r["review"]["rating_name"] == "Easy" and r["state"]["is_over"]


def test_give_up_and_hint(client):
    cid = client.post(f"/api/review/cards/puzzle/{PUZZLE}").json()["card_id"]
    assert client.post(f"/api/review/{cid}/hint", json={"moves": []}).json() == {"square": "h1"}
    r = client.post(f"/api/review/{cid}/give-up", json={"moves": []}).json()
    assert r["solution"]["san"] == "Kxg2" and r["review"]["rating_name"] == "Again"


def test_illegal_moves_rejected(client):
    cid = client.post(f"/api/review/cards/puzzle/{PUZZLE}").json()["card_id"]
    assert client.post(f"/api/review/{cid}/move", json={"moves": [], "move": "a1a8"}).status_code == 422
    assert client.post(f"/api/review/{cid}/move", json={"moves": ["h1g2"], "move": "g6g5"}).status_code == 422
    assert client.post("/api/review/999/move", json={"moves": [], "move": "h1g2"}).status_code == 404


def test_user_state_and_import(client):
    assert client.get("/api/user/state").json() == {}
    assert client.put("/api/user/state/streak", json={"value": 3}).status_code == 200
    assert client.put("/api/user/state/hacker", json={"value": 1}).status_code == 404
    out = client.post("/api/import", json={
        "state": {"streak": 99, "rating": 1500, "results": {"P001": {"first": True}}},
        "mistakes": [
            {"fen_before": HANGING_QUEEN, "san_played": "Ra2", "best_engine_move": "Ncxd5",
             "move_number": 1, "label": "Blunder"},
            {"fen_before": "lixo", "san_played": "e4", "best_engine_move": "e4"},
        ],
    }).json()
    assert out == {"state_keys": 2, "cards": 1}
    state = client.get("/api/user/state").json()
    assert state["streak"] == 3 and state["rating"] == 1500  # o servidor não é sobrescrito
    cards = client.get("/api/review/cards").json()["cards"]
    assert len(cards) == 1 and cards[0]["played_san"] == "Ra2" and cards[0]["user_moves"] == 2
    # Importar de novo não duplica.
    assert client.post("/api/import", json={"mistakes": [
        {"fen_before": HANGING_QUEEN, "san_played": "Ra2", "best_engine_move": "Ncxd5"}]}).json()["cards"] == 0


def test_unsuspend(client, fresh_db):
    cid = client.post(f"/api/review/cards/puzzle/{PUZZLE}").json()["card_id"]
    with fresh_db.session() as s:
        card = s.get(Card, cid)
        card.suspended, card.lapses, card.reps = True, 6, 8
        s.commit()
    assert client.get("/api/review/stats").json()["suspended"] == 1
    r = client.post(f"/api/review/{cid}/unsuspend").json()
    assert not r["suspended"] and r["due_now"]


# ------------------------------------------------------- com o Stockfish ---

@needs_engine
def test_engine_card_accepts_alternative_and_continues_live(s):
    card = make_card(s, HANGING_QUEEN, ["c3d5"], played="a1a2")
    # Outro lance que também ganha a dama: aceito, e a engine responde ao vivo.
    r = review.judge_step(card, [], "e3d5", depth=10)
    assert r.correct and not r.done and r.reply is not None
    moves = ["e3d5", r.reply["uci"]]
    board = chess.Board(HANGING_QUEEN)
    for m in moves:
        board.push_uci(m)
    with Analyzer(depth=10) as az:
        best = az.evaluate(board, multipv=1).best_move.uci()
    r2 = review.judge_step(card, moves, best, depth=10)
    assert r2.correct and r2.done and r2.outcome == "pass" and r2.user_moves_made == 2


@needs_engine
def test_engine_card_rejects_bad_move(s):
    card = make_card(s, HANGING_QUEEN, ["c3d5"], played="a1a2")
    r = review.judge_step(card, [], "a1a2", depth=10)
    assert not r.correct and r.done and r.outcome == "fail" and r.solution["uci"] == "c3d5"


@needs_engine
def test_mate_in_one_card_needs_one_move(s):
    card = make_card(s, MATE_IN_1, ["h5f7"], played="a2a3")
    assert card.user_moves == 1
    r = review.judge_step(card, [], "h5f7")
    assert r.correct and r.done and r.outcome == "pass"


PGN = """[Event "Teste"]
[White "A"]
[Black "B"]

1. e4 e5 2. Nf3 Nc6 3. Bc4 Nd4 4. Nxe5 Qg5 5. Nxf7 Qxg2 6. Rf1 Qxe4+ 7. Be2 Nf3# 0-1
"""
# Mesma partida por transposição: mesmas posições de erro, partida diferente.
PGN_TRANSPOSED = PGN.replace("1. e4 e5 2. Nf3 Nc6", "1. Nf3 Nc6 2. e4 e5")


@needs_engine
def test_cards_from_game_dedup_and_reinforce(s):
    with Analyzer(depth=10) as az:
        a1 = analyze_game(PGN, az)
        a2 = analyze_game(PGN_TRANSPOSED, az)
    out = review.save_game_cards(s, 1, PGN, a1, "white", now=NOW)
    # 4.Cxe5, 5.Cxf7 e 7.Be2 (o 6.Tf1 não é erro).
    assert out["new_cards"] == 3
    cards = s.query(Card).all()
    assert all(c.source == "mistake" and c.mode == "engine" for c in cards)
    assert all(c.meta["label"] in review.CARD_LABELS for c in cards)
    assert all(chess.Board(c.fen).turn == chess.WHITE for c in cards)

    # A mesma partida de novo: nada muda.
    again = review.save_game_cards(s, 1, PGN, a1, "white", now=NOW)
    assert again["already_saved"] and again["new_cards"] == 0

    # Os cards já revisados recebem lapso quando o mesmo erro se repete.
    t = NOW + timedelta(days=1)
    for c in cards:
        review.apply_review(s, c, fsrs.Rating.Good, t, "pass")
    s.commit()
    known = {(c.position_key, c.played_uci): c for c in cards}
    errors = [m for m in a2.moves if m.color == "white" and review.skip_reason(m) is None]
    repeated = [known[(review.position_key(m.fen_before), m.uci)] for m in errors
                if (review.position_key(m.fen_before), m.uci) in known]
    assert repeated  # a transposição repete pelo menos um erro
    out2 = review.save_game_cards(s, 1, PGN_TRANSPOSED, a2, "white", now=t + timedelta(hours=1))
    assert out2["reinforced"] == len(repeated) and out2["new_cards"] == len(errors) - len(repeated)
    assert all(c.lapses == 1 for c in repeated)
    assert s.query(Review).filter_by(source="game").count() == len(repeated)


def test_only_move_filter(monkeypatch):
    from chesscheck.analysis import MoveAnalysis
    from chesscheck.classifier import classify_move

    def move(label_cp, second_cp):
        return MoveAnalysis(
            ply=1, move_number=1, color="white", san="a3", uci="a2a3", fen_before=chess.STARTING_FEN,
            fen_after=chess.STARTING_FEN, eval_before=300, eval_after=label_cp, eval_white_after=label_cp,
            best_engine_move="e4", pv_line=["e4"], cp_loss=0, classification=classify_move(300, label_cp),
            best_engine_uci="e2e4", pv_uci=["e2e4"], eval_second_best=second_cp,
        )

    blunder_many_good = move(-500, 280)
    assert review.skip_reason(blunder_many_good) is None
    monkeypatch.setattr(review, "REQUIRE_ONLY_MOVE", True)
    assert review.skip_reason(blunder_many_good) == "ambiguous"
    assert review.skip_reason(move(-500, -400)) is None
    assert review.skip_reason(move(290, 280)) == "label"


@needs_engine
def test_analyze_game_endpoint_creates_cards(client):
    r = client.post("/api/analyze-game", json={"pgn": PGN, "depth": 8, "user_color": "white"}).json()
    assert r["review"]["new_cards"] >= 1 and r["review"]["game_id"]
    # Sem a cor, a análise não salva nada.
    r2 = client.post("/api/analyze-game", json={"pgn": PGN, "depth": 8}).json()
    assert "review" not in r2
