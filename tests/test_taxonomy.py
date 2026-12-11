"""Taxonomia de erros: fase, tipo, motivos e o perfil de fraquezas."""

from datetime import datetime, timezone

import chess
import pytest
from fastapi.testclient import TestClient

from chesscheck import review, taxonomy
from chesscheck.api import app
from chesscheck.db import Card, ensure_user
from chesscheck.engine import EngineNotFound, find_stockfish
from chesscheck.exercises import get_puzzle
from chesscheck.taxonomy import classify_error, game_phase, line_outcome, puzzle_tags

try:
    find_stockfish()
    HAS_ENGINE = True
except EngineNotFound:
    HAS_ENGINE = False
needs_engine = pytest.mark.skipif(not HAS_ENGINE, reason="Stockfish não instalado")

NOW = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)
ROOK_HANGS = "4k3/8/2p5/8/8/8/8/3RK3 w - - 0 40"  # Td5?? cxd5
KNIGHT_FORK = "r3k3/8/8/1N6/8/8/8/4K3 w - - 0 30"  # Cc7+ ganha a torre
PAWN_ENDGAME = "4k3/8/8/8/8/8/4P3/4K3 w - - 0 50"


# --------------------------------------------------------------- fases ----

@pytest.mark.parametrize("fen,phase", [
    (chess.STARTING_FEN, "opening"),
    ("r1bq1rk1/pp2bppp/2n1pn2/3p4/2PP4/2N1PN2/P3BPPP/R2QK2R w KQ - 0 9", "opening"),
    ("r1bq1rk1/pp2bppp/2n1pn2/3p4/2PP4/2N1PN2/P3BPPP/R2QK2R w KQ - 0 20", "middlegame"),
    ("2r2rk1/pp3ppp/2n1b3/8/8/2N1B3/PP3PPP/2R2RK1 w - - 0 20", "middlegame"),
    (PAWN_ENDGAME, "endgame"),
    ("3r2k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 30", "endgame"),
])
def test_game_phase(fen, phase):
    assert game_phase(chess.Board(fen)) == phase


# ------------------------------------------------------------ material ----

def test_line_outcome_counts_pending_recapture():
    b = chess.Board("4k3/8/2p5/3p4/8/8/8/3RK3 w - - 0 1")
    # Txd5 ganha um peão, mas cxd5 recaptura a torre: saldo -4.
    assert line_outcome(b, [chess.Move.from_uci("d1d5")], chess.WHITE) == (-4, False)


def test_line_outcome_detects_mate():
    b = chess.Board("6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1")
    assert line_outcome(b, [chess.Move.from_uci("d1d8")], chess.WHITE) == (0, True)


# ------------------------------------------------------- classificação ----

def test_hanging_piece_is_defensive():
    t = classify_error(ROOK_HANGS, "d1d5", ["e1e2"], ["c6d5"], 400, -100)
    assert (t.kind, t.motifs, t.phase, t.was_winning) == ("tactical_defensive", ["hanging_piece"], "endgame", True)


def test_missed_fork_is_offensive():
    t = classify_error(KNIGHT_FORK, "e1e2", ["b5c7", "e8d8", "c7a8"], ["e8d7"], 500, -200)
    assert (t.kind, t.motifs) == ("tactical_offensive", ["fork"])


def test_relative_swing_of_two_pawns_is_tactical():
    # Cxd5 ganharia um peão; Re2 deixa o peão b4 cair (Cxb4): oscilação de 2.
    fen = "4k3/8/2n5/3p4/1P6/2N5/8/4K3 w - - 0 30"
    t = classify_error(fen, "e1e2", ["c3d5", "e8d7"], ["c6b4"], 150, -20)
    assert (t.kind, t.motifs) == ("tactical_defensive", ["material"])
    # Oscilação de só 1 peão (não ganhou o peão, mas não perdeu nada): posicional.
    t = classify_error(fen, "e1d2", ["c3d5", "e8d7"], ["e8d7"], 150, 40)
    assert t.kind == "positional"


def test_allowed_mate():
    t = classify_error("6k1/5ppp/8/8/8/8/5PPP/3r2K1 w - - 0 30", "h2h3", ["g1f1"], ["d1d8"], 0, -10_000)
    assert t.kind == "tactical_defensive" and "mate" in t.motifs


def test_missed_mate():
    t = classify_error("6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 30", "g1f1", ["d1d8"], ["g8f8"], 9_999, 300)
    assert t.kind == "tactical_offensive" and t.motifs == ["mate"]


def test_conversion_and_positional():
    conv = classify_error(PAWN_ENDGAME, "e1f1", ["e1d2"], ["e8e7"], 600, 50)
    assert (conv.kind, conv.motifs) == ("conversion", [])
    pos = classify_error(chess.STARTING_FEN, "g2g4", ["e2e4"], ["d7d5"], 30, -80)
    assert (pos.kind, pos.phase, pos.was_winning) == ("positional", "opening", False)
    # +4,5 para +1,2: deixou de estar ganho.
    assert classify_error(PAWN_ENDGAME, "e1f1", ["e1d2"], ["e8e7"], 454, 118).kind == "conversion"
    # +2 para +1,6: ainda ganho, perda pequena.
    assert classify_error(PAWN_ENDGAME, "e1f1", ["e1d2"], ["e8e7"], 260, 210).kind == "positional"


def test_big_loss_without_short_tactic_is_calculation():
    t = classify_error(chess.STARTING_FEN, "g2g4", ["e2e4"], ["d7d5"], 50, -300)
    assert (t.kind, t.motifs) == ("calculation", [])
    # Mate contra você não é "cálculo": é tática permitida.
    t = classify_error("6k1/5ppp/8/8/8/8/5PPP/3r2K1 w - - 0 30", "h2h3", ["g1f1"], ["d1d8"], 0, -10_000)
    assert t.kind == "tactical_defensive"


def test_codes_are_known_and_labelled():
    assert set(taxonomy.PHASE_PT) == set(taxonomy.PHASES)
    assert set(taxonomy.KIND_PT) == set(taxonomy.KINDS)
    assert set(taxonomy.MOTIF_PT) == set(taxonomy.MOTIFS)
    assert set(taxonomy.PUZZLE_THEME_MOTIF.values()) <= set(taxonomy.MOTIFS)


def test_every_kind_has_headline():
    assert set(review.KIND_HEADLINE) == set(taxonomy.KINDS)


def test_puzzle_tags():
    t = puzzle_tags(get_puzzle("P115"))
    assert t.kind == "tactical_offensive" and t.motifs == ["mate", "promotion"]


# ------------------------------------------------- perfil de fraquezas ----

@pytest.fixture
def s(fresh_db):
    session = fresh_db.session()
    ensure_user(session)
    yield session
    session.close()


def add_mistake(s, i, label, tags):
    s.add(review._new_card(
        1, NOW, source="mistake", ref=f"t{i}", position_key=f"k{i}", fen=chess.STARTING_FEN,
        played_uci=f"x{i}", mode="engine", line=["e2e4"], user_moves=2,
        meta={"played_san": "?", "label": label, "tags": tags},
    ))


def tags(kind, phase, *motifs):
    return {"kind": kind, "phase": phase, "motifs": list(motifs), "was_winning": False,
            "version": taxonomy.TAXONOMY_VERSION}


def test_weaknesses_profile(s):
    for i in range(4):
        add_mistake(s, i, "Blunder", tags("tactical_defensive", "middlegame", "hanging_piece"))
    add_mistake(s, 4, "Blunder", tags("tactical_offensive", "opening", "fork"))
    add_mistake(s, 5, "Mistake", tags("positional", "endgame"))
    add_mistake(s, 6, "Mistake", None)  # sem tags: não entra na conta
    s.commit()
    w = review.weaknesses(s, 1)
    assert w["total_errors"] == 6 and w["untagged"] == 1 and w["enough_data"]
    assert w["by_motif"][0] == {"code": "hanging_piece", "label": "Peça pendurada", "count": 4, "pct": 67}
    assert w["by_kind"][0]["code"] == "tactical_defensive"
    assert w["headline"]["text"] == "80% das suas capivaradas envolvem peça pendurada no meio-jogo."
    rec = w["recommendations"][0]
    assert rec["motif"] == "hanging_piece" and rec["themes"] == ["Peça pendurada"] and rec["puzzles"] > 0
    # Cada recomendação e a manchete levam à lição do tema.
    assert rec["lesson"] == "hanging" and w["headline"]["lesson"] == "hanging"
    assert [x["id"] for x in w["lessons"]] == ["hanging", "fork", "defense"]
    assert w["lessons"][0]["title"] == "Peças penduradas"
    assert w["ccat_blunder"]  # 4 de 6 erros permitiram uma tática


def test_recommendations_merge_motifs_with_same_puzzles(s):
    for i in range(3):
        add_mistake(s, i, "Blunder", tags("tactical_defensive", "middlegame", "hanging_piece"))
    add_mistake(s, 3, "Miss", tags("tactical_offensive", "middlegame", "capture"))
    add_mistake(s, 4, "Miss", tags("tactical_offensive", "middlegame", "discovered_attack"))
    s.commit()
    recs = review.weaknesses(s, 1)["recommendations"]
    assert [r["label"] for r in recs] == ["Peça pendurada / Peça desprotegida", "Ataque descoberto"]
    # Os temas existem (puzzles do Lichess), mas não há puzzles locais com eles.
    assert recs[1]["themes"] == ["Ataque descoberto", "Xeque duplo"] and recs[1]["puzzles"] == 0


def test_weaknesses_counts_repeated_errors(s):
    for i in range(3):
        add_mistake(s, i, "Mistake", tags("positional", "middlegame"))
    s.commit()
    card = s.query(Card).first()
    review.apply_review(s, card, review.fsrs.Rating.Good, NOW, "pass")
    review.apply_review(s, card, review.fsrs.Rating.Again, NOW, "repeated", source="game")
    review.apply_review(s, card, review.fsrs.Rating.Again, NOW, "repeated", source="game")
    s.commit()
    w = review.weaknesses(s, 1)
    assert w["total_errors"] == 5 and w["enough_data"]
    assert w["headline"]["text"] == "100% dos seus erros são posicionais no meio-jogo."


def test_weaknesses_empty(s):
    w = review.weaknesses(s, 1)
    assert w["total_errors"] == 0 and w["headline"] is None and not w["enough_data"]
    assert w["lessons"] == [] and not w["ccat_blunder"]


def test_puzzle_card_gets_tags(s):
    card, _ = review.add_puzzle_card(s, 1, get_puzzle("P115"))
    assert card.meta["tags"]["motifs"] == ["mate", "promotion"]
    assert not review.needs_tags(card)


# ---------------------------------------------------------- com engine ----

@needs_engine
def test_retag_imported_cards(fresh_db):
    client = TestClient(app)
    client.post("/api/import", json={"mistakes": [
        {"fen_before": ROOK_HANGS, "san_played": "Rd5", "best_engine_move": "Ke2", "label": "Blunder"}]})
    card = client.get("/api/review/cards").json()["cards"][0]
    assert card["tags"] is None
    assert client.get("/api/weaknesses").json()["untagged"] == 1
    assert client.post("/api/review/retag").json() == {"retagged": 1, "remaining": 0}
    card = client.get("/api/review/cards").json()["cards"][0]
    assert card["tags"]["kind"] == "tactical_defensive" and "hanging_piece" in card["tags"]["motifs"]
    assert client.post("/api/review/retag").json() == {"retagged": 0, "remaining": 0}


@needs_engine
def test_analysis_tags_bad_moves(fresh_db):
    from tests.test_review import PGN

    r = TestClient(app).post("/api/analyze-game", json={"pgn": PGN, "depth": 12, "user_color": "white"}).json()
    for m in r["moves"]:
        assert (m["tags"] is not None) == (m["classification"]["label"] in ("Mistake", "Blunder", "Miss"))
    be2 = r["moves"][12]
    assert be2["san"] == "Be2" and be2["tags"]["kind"] == "tactical_defensive" and "mate" in be2["tags"]["motifs"]
    cards = TestClient(app).get("/api/review/cards").json()["cards"]
    assert cards and all(c["tags"] for c in cards)


@needs_engine
def test_extend_line_completes_truncated_pv():
    from chesscheck.engine import Analyzer

    board = chess.Board("2k4r/1ppr1pp1/p2q4/2b1p3/P5Q1/1P4p1/2RPNP1P/2B2RK1 w - - 2 23")
    board.push_uci("h2g3")
    with Analyzer(depth=10) as az:
        line = az.extend_line(board, [chess.Move.from_uci("d6d5")], 6)
        assert len(line) == 6 and line[0].uci() == "d6d5"
        # Linha já longa não muda; lance ilegal corta a linha antes de estender.
        long = line[:]
        assert az.extend_line(board, long, 4) == long
        assert az.extend_line(board, [chess.Move.from_uci("a1a2")], 2)[0] != chess.Move.from_uci("a1a2")
