"""Currículo de finais (chesscheck/endgames.py) e juiz dos drills."""

import chess
from fastapi.testclient import TestClient

from chesscheck import endgames, exercises
from chesscheck.api import app
from chesscheck.endgames import judge_drill

ORIGINAL_IDS = {f"D{i:02d}" for i in range(1, 11)}


def test_every_drill_belongs_to_one_unit_in_stage_order():
    seen = [d.id for u in endgames.UNITS for d in endgames.unit_drills(u.id)]
    assert sorted(seen) == sorted(d.id for d in endgames.DRILLS)
    assert ORIGINAL_IDS <= set(seen)  # progresso antigo (results) continua valendo
    order = {s: i for i, s in enumerate(endgames.STAGES)}
    for u in endgames.UNITS:
        drills = endgames.unit_drills(u.id)
        assert drills and drills[0].stage == "key", u.id
        assert [order[d.stage] for d in drills] == sorted(order[d.stage] for d in drills), u.id
        lo, hi = u.tracks
        assert all(lo <= d.track <= hi for d in drills), u.id


def test_drill_positions_and_goals():
    for d in endgames.DRILLS:
        board = chess.Board(d.fen)
        assert board.is_valid() and not board.is_game_over(), d.id
        assert d.goal in endgames.GOAL_TEXT and d.stage in endgames.STAGES, d.id
        out = d.to_dict()
        assert out["goal_text"] and out["stage_text"] and out["unit"] == d.unit


def test_exercises_reexports_endgames():
    assert exercises.DRILLS is endgames.DRILLS and exercises.get_drill("D07").unit == "rook"


def test_eval_ends_winning_drill_when_win_slips():
    d = endgames.get_drill("D07")
    board = chess.Board(d.fen)
    assert judge_drill(d, board, 3, eval_cp=500).state == "playing"
    assert judge_drill(d, board, 3, eval_cp=d.fail_cp).state == "failed"
    assert judge_drill(d, board, 3, eval_cp=None).state == "playing"  # sem engine: só regras


def test_eval_ends_draw_drill_when_defense_falls():
    d = endgames.get_drill("D08")
    board = chess.Board(d.fen)
    assert judge_drill(d, board, 5, eval_cp=-100).state == "playing"
    assert judge_drill(d, board, 5, eval_cp=-d.lose_cp).state == "failed"
    assert judge_drill(d, board, d.max_moves, eval_cp=-50).state == "success"


def test_gain_goal():
    d = endgames.get_drill("D19")  # ganhar +2 sem perder a vantagem
    board = chess.Board(d.fen)
    assert judge_drill(d, board, 3, eval_cp=300).state == "playing"
    for sq in (chess.B5, chess.D5):
        board.remove_piece_at(sq)
    assert judge_drill(d, board, 9, eval_cp=600).state == "success"
    assert judge_drill(d, board, 9, eval_cp=d.fail_cp).state == "failed"  # ganhou, mas empatou
    one = chess.Board(d.fen)
    one.remove_piece_at(chess.B5)
    assert judge_drill(d, one, 9, eval_cp=400).state == "playing"


def test_api_lists_curriculum():
    data = TestClient(app).get("/api/exercises").json()
    units = data["endgame_units"]
    assert [u["id"] for u in units] == [u.id for u in endgames.UNITS]
    ids = {d["id"] for d in data["drills"]}
    assert all(set(u["drills"]) <= ids and u["lesson"] for u in units)


def test_promotion_counts_only_if_queen_survives():
    draw = endgames.get_drill("D13")  # pretas defendem contra o peão de torre
    hanging = chess.Board("Q7/1k6/8/8/8/1K6/8/8 b - - 0 1")  # a8=Q+, Kxa8 é possível
    assert judge_drill(draw, hanging, 6).state == "playing"
    safe = chess.Board("Q7/8/2k5/8/8/1K6/8/8 b - - 0 1")
    assert judge_drill(draw, safe, 6).state == "failed"
    win = endgames.get_drill("D04")  # brancas promovem
    taken = chess.Board("3Qk3/8/8/8/8/8/8/4K3 b - - 0 1")  # d8=Q e o rei preto toma
    assert judge_drill(win, taken, 10).state == "playing"
    kept = chess.Board("3Q4/8/4k3/8/8/8/8/4K3 b - - 0 1")
    assert judge_drill(win, kept, 10).state == "success"


def test_promote_goal_accepts_trade_into_won_ending():
    d = endgames.get_drill("D09")
    # a8=Q Rxa8: sem peão e sem dama, mas a torre branca retoma em a8.
    board = chess.Board("r7/8/8/5k2/R7/8/1K6/8 w - - 0 1")
    assert judge_drill(d, board, 20).state == "failed"  # sem engine: regra antiga
    assert judge_drill(d, board, 20, eval_cp=2000).state == "playing"
    assert judge_drill(d, board, 20, eval_cp=0).state == "failed"
    bare = chess.Board("8/8/8/5k2/8/8/1K6/R7 w - - 0 1")  # após a resposta: vez do jogador
    assert judge_drill(d, bare, 21, eval_cp=2000).state == "success"


def test_pending_reply_does_not_fail_on_pawn_sacrifice():
    d = endgames.get_drill("D15")
    # O peão caiu, mas o lance do jogador (antes da resposta) pode ganhar a torre.
    board = chess.Board("3K4/2r5/3k4/8/8/3R4/8/8 b - - 0 4")
    assert judge_drill(d, board, 4, pending_reply=True).state == "playing"
    assert judge_drill(d, board, 4).state == "failed"
