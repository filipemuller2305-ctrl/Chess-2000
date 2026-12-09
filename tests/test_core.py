import json
from types import SimpleNamespace

import chess
import chess.engine
import pytest

from chesscheck import curriculum
from chesscheck.classifier import classify_move, is_sacrifice, static_exchange
from chesscheck.coach import CoachRequest, board_facts, explain_move
from chesscheck.openings import BOOK_LINES, book_match
from chesscheck.winprob import MATE_CP, centipawns_to_win_pct, score_to_cp


# ------------------------------------------------------------------ Win% ---

def test_win_pct_curve():
    assert centipawns_to_win_pct(0) == pytest.approx(0.5)
    assert centipawns_to_win_pct(400) == pytest.approx(10 / 11)
    assert centipawns_to_win_pct(-400) == pytest.approx(1 / 11)
    assert centipawns_to_win_pct(MATE_CP - 3) == 1.0
    assert centipawns_to_win_pct(-MATE_CP + 3) == 0.0


def test_score_to_cp_mate_ordering():
    assert score_to_cp(chess.engine.Cp(35)) == 35
    assert score_to_cp(chess.engine.Mate(1)) > score_to_cp(chess.engine.Mate(5))
    assert score_to_cp(chess.engine.Mate(-1)) < score_to_cp(chess.engine.Mate(-5)) < -9000
    assert score_to_cp(chess.engine.MateGiven) == MATE_CP
    assert score_to_cp(-chess.engine.MateGiven) == -MATE_CP


# ------------------------------------------------------------ classifier ---

@pytest.mark.parametrize(
    "played,label",
    [
        (50, "Best"),         # ΔXP = 0
        (45, "Excellent"),    # ΔXP ≈ 0.007
        (20, "Good"),         # ΔXP ≈ 0.043
        (0, "Inaccuracy"),    # ΔXP ≈ 0.072
        (-60, "Mistake"),     # ΔXP ≈ 0.157
        (-100, "Blunder"),    # ΔXP ≈ 0.212
        (-400, "Blunder"),    # ΔXP ≈ 0.481
    ],
)
def test_thresholds(played, label):
    assert classify_move(50, played).label == label


def test_best_move_flag_wins_over_noise():
    assert classify_move(80, 60, is_best_move=True).label == "Best"


def test_book():
    cls = classify_move(30, 10, is_book=True)
    assert cls.label == "Book" and cls.symbol == "📖"


def test_brilliant_requires_sacrifice_and_soundness():
    assert classify_move(300, 300, is_best_move=True, is_sacrifice=True).label == "Brilliant"
    # Sacrifício que deixa o jogador perdendo não é brilhante.
    assert classify_move(-300, -300, is_best_move=True, is_sacrifice=True).label != "Brilliant"


def test_great_only_move():
    cls = classify_move(0, 0, is_best_move=True, eval_second_best_cp=-300)
    assert cls.label == "Great"
    assert classify_move(0, 0, is_best_move=True, eval_second_best_cp=-20).label == "Best"


def test_miss_after_opponent_error():
    # Oponente errou (ΔXP 0.25); jogador devolve ~0.2 de Win%.
    best, played = 400, 100
    delta = centipawns_to_win_pct(best) - centipawns_to_win_pct(played)
    assert 0.15 < delta <= 0.30
    assert classify_move(best, played, opponent_last_delta_xp=0.25).label == "Miss"
    assert classify_move(best, played).label in ("Mistake", "Blunder")


def test_miss_missed_mate():
    assert classify_move(MATE_CP - 2, 200).label == "Miss"  # ΔXP ≈ 0.24
    assert classify_move(-690, -MATE_CP + 1).label == "Blunder"  # permite mate


# ------------------------------------------------------------- sacrifice ---

def test_static_exchange_hanging_queen():
    board = chess.Board("4k3/8/8/3q4/8/8/8/3RK3 w - - 0 1")
    assert static_exchange(board, chess.D5) == 9


def test_is_sacrifice_queen_for_pawn():
    # Qxf7?? defendida pelo rei: perde a dama por um peão.
    board = chess.Board("rnbqkbnr/pppp1ppp/8/4p3/4P3/5Q2/PPPP1PPP/RNB1KBNR w KQkq - 0 3")
    assert is_sacrifice(board, board.parse_san("Qxf7+"))


def test_not_sacrifice_equal_trade():
    board = chess.Board("r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 3 4")
    assert not is_sacrifice(board, board.parse_san("Bxc6"))


def test_not_sacrifice_mate():
    # Mate do pastor: a dama "pendurada" deu mate.
    board = chess.Board("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4")
    assert not is_sacrifice(board, board.parse_san("Qxf7#"))


# -------------------------------------------------------------- openings ---

@pytest.mark.parametrize("eco,name,line", BOOK_LINES)
def test_book_lines_are_legal(eco, name, line):
    board = chess.Board()
    for san in line.split():
        board.push_san(san)


def test_book_match():
    assert book_match(["e4", "e5", "Nf3", "Nc6", "Bc4"])[1] == "Jogo Italiano"
    assert book_match(["d4", "d5", "Bf4"])[1] == "Sistema London"
    assert book_match(["e4", "e5", "Qh5"]) is None


# ------------------------------------------------------------ curriculum ---

@pytest.mark.parametrize(
    "rating,track", [(500, 1), (800, 1), (999, 1), (1000, 2), (1450, 4), (1999, 6), (2400, 6)]
)
def test_track_for_rating(rating, track):
    assert curriculum.track_for_rating(rating).id == track


def test_progress_track1():
    ok = curriculum.evaluate_progress(1, acpl=60, blunders_per_game=0.5)
    assert ok.passed
    bad = curriculum.evaluate_progress(1, acpl=60, blunders_per_game=2)
    assert not bad.passed
    assert not curriculum.evaluate_progress(2, acpl=50).passed  # falta acerto tático
    assert curriculum.evaluate_progress(2, acpl=50, tactics_accuracy=85).passed


# ----------------------------------------------------------------- coach ---

def test_board_facts_flags_hanging_queen():
    fen = "rnbqkbnr/pppp1ppp/8/4p3/4P3/5Q2/PPPP1PPP/RNB1KBNR w KQkq - 0 3"
    facts = " ".join(board_facts(fen, "Qxf7+"))
    assert "xeque" in facts and "Dama em f7" in facts and "Rei em e8" in facts


class FakeMessages:
    def __init__(self):
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        body = {
            "move_label": "Blunder",
            "one_sentence_summary": "s",
            "detailed_explanation": "d",
            "tactical_concept": "Peça Pendurada",
            "actionable_tip": "t",
        }
        return SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text=json.dumps(body))],
        )


def test_explain_move_request_shape():
    fake = FakeMessages()
    client = SimpleNamespace(beta=SimpleNamespace(messages=fake))
    req = CoachRequest(
        user_rating=850,
        fen_before="rnbqkbnr/pppp1ppp/8/4p3/4P3/5Q2/PPPP1PPP/RNB1KBNR w KQkq - 0 3",
        move_played="Qxf7+",
        classification="Blunder",
        eval_before=0,
        eval_after=-900,
        best_engine_move="Nc3",
        pv_line=["Nc3", "Nf6"],
    )
    out = explain_move(req, client=client)
    assert out["move_label"] == "Blunder (??)"
    kw = fake.kwargs
    assert kw["model"] == "claude-opus-5-5"
    assert kw["output_config"]["format"]["type"] == "json_schema"
    payload = json.loads(kw["messages"][0]["content"].split("\n\n", 1)[1])
    assert payload["user_rating"] == 850 and payload["fen_after"]
