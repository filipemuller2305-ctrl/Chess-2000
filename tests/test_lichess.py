"""Importação da base de puzzles do Lichess."""

import csv
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chesscheck import exercises, lichess
from chesscheck.api import app

HEADER = ["PuzzleId", "FEN", "Moves", "Rating", "RatingDeviation", "Popularity", "NbPlays", "Themes", "GameUrl", "OpeningTags"]
# Exemplos da documentação do Lichess.
MATE = ["00sHx", "q3k1nr/1pp1nQpp/3p4/1P2p3/4P3/B1PP1b2/B5PP/5K2 b k - 0 17", "e8d7 a2e6 d7d8 f7f8",
        "1760", "80", "83", "72", "mate mateIn2 middlegame short", "https://lichess.org/yyznGmXs/black#34", ""]
FORK = ["00sJ9", "r3r1k1/p4ppp/2p2n2/1p6/3P1qb1/2NQR3/PPB2PP1/R1B3K1 w - - 5 18",
        "e3g3 e8e1 g1h2 e1c1 a1c1 f4h6 h2g1 h6c1", "2671", "105", "87", "325",
        "advantage attraction fork long sacrifice veryLong", "https://lichess.org/gyFeQsOE#35", ""]


def rec(row, **over):
    d = dict(zip(HEADER, row))
    d.update({k: str(v) for k, v in over.items()})
    return d


def test_convert_mate_puzzle():
    p = lichess.convert(lichess.Row.parse(rec(MATE)))
    assert p["id"] == "L00sHx" and p["last_move"] == "e8d7"
    import chess

    board = chess.Board(MATE[1])
    board.push_uci("e8d7")
    assert p["fen"] == board.fen()  # posição depois do lance que arma o puzzle
    assert p["solution"] == ["a2e6", "d7d8", "f7f8"]
    assert (p["goal"], p["mate_in"], p["track"], p["rating"]) == ("mate", 2, 5, 1760)
    assert p["themes"] == ["Mate em 2"] and "middlegame" in p["lichess_themes"]


def test_convert_advantage_puzzle():
    p = lichess.convert(lichess.Row.parse(rec(FORK)))
    assert (p["goal"], p["mate_in"], p["track"]) == ("advantage", None, 6)
    assert p["themes"] == ["Atração", "Garfo (duplo ataque)", "Sacrifício"]
    assert len(p["solution"]) == 7


def test_convert_rejects_bad_rows():
    assert lichess.convert(lichess.Row.parse(rec(MATE, Moves="e8d7 a2e6 d7d8 f7f7"))) is None
    # Tema "mate" numa linha que não termina em mate.
    assert lichess.convert(lichess.Row.parse(rec(MATE, Moves="e8d7 a2e6 d7d8"))) is None


def test_track_mapping():
    assert [lichess.track_for(r) for r in (650, 999, 1000, 1399, 1700, 1999, 2300)] == [1, 1, 2, 3, 5, 6, 6]


def make_records():
    rows = []
    for i in range(6):  # 6 mates de trilha 5
        rows.append(rec(MATE, PuzzleId=f"m{i}", Popularity=90 + i, NbPlays=1000, RatingDeviation=75))
    for i in range(3):  # 3 garfos de trilha 5 (rating ajustado)
        rows.append(rec(FORK, PuzzleId=f"f{i}", Rating=1700, Popularity=95, NbPlays=2000, RatingDeviation=75))
    rows.append(rec(MATE, PuzzleId="impopular", Popularity=10, NbPlays=1000, RatingDeviation=75))
    rows.append(rec(MATE, PuzzleId="pouco-jogado", Popularity=95, NbPlays=10, RatingDeviation=75))
    rows.append(rec(MATE, PuzzleId="incerto", Popularity=95, NbPlays=1000, RatingDeviation=200))
    rows.append({"PuzzleId": "quebrado"})
    return rows


def test_select_filters_and_mixes_themes():
    puzzles, stats = lichess.select(make_records(), per_track=4)
    ids = [p["id"] for p in puzzles]
    assert stats["read"] == 13 and stats["filtered"] == 9 and stats["invalid"] == 1
    assert len(puzzles) == 4 and all(p["track"] == 5 for p in puzzles)
    # Intercala os grupos: 2 garfos e 2 mates (os mais populares).
    assert sorted(ids) == ["Lf0", "Lf1", "Lm4", "Lm5"]
    again, _ = lichess.select(make_records(), per_track=4)
    assert [p["id"] for p in again] == ids  # determinístico


def write_csv(path: Path, records):
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=HEADER)
        w.writeheader()
        for r in records:
            if len(r) == len(HEADER):
                w.writerow(r)


def test_read_rows_plain_and_zst(tmp_path):
    plain = tmp_path / "p.csv"
    write_csv(plain, make_records())
    assert len(list(lichess.read_rows(plain))) == 12
    zstandard = pytest.importorskip("zstandard")
    packed = tmp_path / "p.csv.zst"
    packed.write_bytes(zstandard.ZstdCompressor().compress(plain.read_bytes()))
    assert list(lichess.read_rows(packed)) == list(lichess.read_rows(plain))


def test_import_script(tmp_path):
    src = tmp_path / "db.csv"
    write_csv(src, make_records())
    out = tmp_path / "lichess.json"
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([sys.executable, str(root / "scripts" / "import_lichess_puzzles.py"), str(src),
                        "--per-track", "3", "--out", str(out)], capture_output=True, text=True, check=True)
    assert "Selecionados: 3" in r.stdout
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["license"] == "CC0" and data["count"] == 3 and len(data["puzzles"]) == 3


@pytest.fixture
def with_lichess(tmp_path, monkeypatch):
    puzzles, _ = lichess.select(make_records(), per_track=10)
    path = tmp_path / "lichess.json"
    path.write_text(json.dumps({"puzzles": puzzles}), encoding="utf-8")
    monkeypatch.setattr(exercises, "LICHESS_PATH", path)
    exercises.reload_puzzles()
    yield puzzles
    monkeypatch.undo()
    exercises.reload_puzzles()


def test_app_serves_and_checks_lichess_puzzles(with_lichess, fresh_db):
    client = TestClient(app)
    data = client.get("/api/exercises").json()["puzzles"]
    local = [p for p in data if p["source"] == "local"]
    lich = {p["id"]: p for p in data if p["source"] == "lichess"}
    assert len(local) == 240 and len(lich) == 9
    assert all(p["goal"] in ("mate", "material") for p in local)
    m = lich["Lm0"]
    assert (m["goal"], m["mate_in"], m["user_moves"], m["rating"]) == ("mate", 2, 2, 1760)
    assert "solution" not in m

    r = client.post("/api/exercises/puzzle/Lm0/check", json={"step": 0, "move": "a2e6"}).json()
    assert r["correct"] and not r["done"] and r["reply"] == "d7d8"
    r = client.post("/api/exercises/puzzle/Lm0/check", json={"step": 2, "move": "f7f8"}).json()
    assert r["correct"] and r["done"]

    card = client.post("/api/review/cards/puzzle/Lf0").json()
    assert card["created"]
    c = client.get("/api/review/cards").json()["cards"][0]
    assert c["goal"] == "advantage" and c["tags"]["motifs"] == ["material", "fork"]


def test_without_lichess_file_only_local(monkeypatch, tmp_path):
    monkeypatch.setattr(exercises, "LICHESS_PATH", tmp_path / "nao-existe.json")
    exercises.reload_puzzles()
    try:
        assert len(exercises.load_puzzles()) == 240
    finally:
        monkeypatch.undo()
        exercises.reload_puzzles()


REAL_FILE = Path(exercises.__file__).resolve().parent / "data" / "lichess_puzzles.json"


@pytest.mark.skipif(not REAL_FILE.exists(), reason="base do Lichess não importada")
def test_real_lichess_file_is_valid():
    import chess

    data = json.loads(REAL_FILE.read_text(encoding="utf-8"))
    puzzles = data["puzzles"]
    assert data["license"] == "CC0" and data["count"] == len(puzzles) > 0
    assert len({p["id"] for p in puzzles}) == len(puzzles)
    for p in puzzles:
        assert p["id"].startswith("L") and p["source"] == "lichess"
        assert 1 <= p["track"] <= 6 and p["track"] == lichess.track_for(p["rating"])
        assert p["goal"] in ("mate", "advantage", "equality") and p["themes"]
        board = chess.Board(p["fen"])
        for uci in p["solution"]:
            mv = chess.Move.from_uci(uci)
            assert mv in board.legal_moves, p["id"]
            board.push(mv)
        if p["goal"] == "mate":
            assert board.is_checkmate(), p["id"]
