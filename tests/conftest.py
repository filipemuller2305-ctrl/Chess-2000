"""Configuração comum: cada sessão de testes usa um banco SQLite temporário."""

import os
import tempfile
from pathlib import Path

import pytest

_TMP = tempfile.mkdtemp(prefix="chesscheck-test-")
os.environ["CHESSCHECK_DB_URL"] = f"sqlite:///{Path(_TMP) / 'test.db'}"


@pytest.fixture
def fresh_db(tmp_path):
    """Banco vazio só para o teste (o esquema vem das migrações do Alembic)."""
    from chesscheck import db

    previous = os.environ["CHESSCHECK_DB_URL"]
    db.reset(f"sqlite:///{tmp_path / 'review.db'}")
    yield db
    db.reset(previous)


@pytest.fixture(autouse=True)
def local_puzzles_only(tmp_path_factory, monkeypatch):
    """Os testes não dependem do arquivo opcional de puzzles do Lichess.

    `tests/test_lichess.py` usa seus próprios dados e valida o arquivo real.
    """
    from chesscheck import exercises

    monkeypatch.setattr(exercises, "LICHESS_PATH", tmp_path_factory.getbasetemp() / "sem-lichess.json")
    exercises.reload_puzzles()
    yield
    monkeypatch.undo()
    exercises.reload_puzzles()
