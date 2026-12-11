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
