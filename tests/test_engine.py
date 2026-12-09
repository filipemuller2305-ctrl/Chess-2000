"""Testes de integração com o Stockfish (ignorados se não instalado)."""

import pytest
from fastapi.testclient import TestClient

from chesscheck.analysis import analyze_game
from chesscheck.api import app
from chesscheck.engine import Analyzer, EngineNotFound, find_stockfish

try:
    find_stockfish()
except EngineNotFound:
    pytest.skip("Stockfish não instalado", allow_module_level=True)

# Abertura do Jogo Italiano seguida de 4...Qxf2?? entregando a dama e do mate
# do pastor perdido pelas Brancas.
PGN = """[Event "Teste"]
[White "A"]
[Black "B"]

1. e4 e5 2. Nf3 Nc6 3. Bc4 Nd4 4. Nxe5 Qg5 5. Nxf7 Qxg2 6. Rf1 Qxe4+ 7. Be2 Nf3# 0-1
"""


@pytest.fixture(scope="module")
def analysis():
    with Analyzer(depth=10) as az:
        return analyze_game(PGN, az)


def test_game_analysis(analysis):
    moves = analysis.moves
    assert len(moves) == 14
    assert [m.classification.label for m in moves[:5]] == ["Book"] * 5
    # 7.Be2?? permite mate em 1: deve ser classificado como Blunder.
    be2 = moves[12]
    assert be2.san == "Be2" and be2.classification.label == "Blunder"
    # O lance final dá mate: é o melhor lance.
    assert moves[13].san == "Nf3#" and moves[13].classification.label in ("Best", "Great")
    assert analysis.white.acpl > analysis.black.acpl
    assert analysis.turning_point_ply is not None


def test_api_endpoints():
    client = TestClient(app)
    assert client.get("/api/health").json()["engine"] is True
    r = client.post(
        "/api/analyze-move",
        json={"fen": "rnbqkbnr/pppp1ppp/8/4p3/4P3/5Q2/PPPP1PPP/RNB1KBNR w KQkq - 0 3",
              "move": "Qxf7+", "depth": 10},
    )
    assert r.status_code == 200
    assert r.json()["classification"]["label"] == "Blunder"
    r = client.post("/api/analyze-game", json={"pgn": PGN, "depth": 8})
    assert r.status_code == 200 and len(r.json()["moves"]) == 14
    assert client.post("/api/analyze-game", json={"pgn": "1. e4 e5 2. Ke3 Ke6 3. Qxh8"}).status_code == 422
    assert client.get("/api/curriculum/rating/1500").json()["id"] == 4
    assert client.get("/").status_code == 200
