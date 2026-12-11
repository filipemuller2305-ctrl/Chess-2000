import os
import stat

import pytest

from chesscheck import engine
from chesscheck.engine import EngineNotFound, find_stockfish


def _fake_binary(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.fixture
def no_system_engine(monkeypatch, tmp_path):
    monkeypatch.delenv("STOCKFISH_PATH", raising=False)
    monkeypatch.setattr(engine.shutil, "which", lambda name: None)
    monkeypatch.setattr(engine, "ENGINES_DIR", tmp_path / "engines")
    real_is_exec = engine._is_executable
    monkeypatch.setattr(
        engine, "_is_executable",
        lambda p: str(p).startswith(str(tmp_path)) and real_is_exec(p),
    )
    return tmp_path


def _name():
    return "stockfish.exe" if os.name == "nt" else "stockfish"


def test_env_pointing_to_file(no_system_engine, monkeypatch):
    exe = _fake_binary(no_system_engine / "sf" / _name())
    monkeypatch.setenv("STOCKFISH_PATH", str(exe))
    assert find_stockfish() == str(exe)


def test_env_pointing_to_folder_with_nested_binary(no_system_engine, monkeypatch):
    exe = _fake_binary(no_system_engine / "dl" / "stockfish" / _name())
    monkeypatch.setenv("STOCKFISH_PATH", f'"{no_system_engine / "dl"}"')
    assert find_stockfish() == str(exe)


def test_env_wrong_path_names_the_variable(no_system_engine, monkeypatch):
    monkeypatch.setenv("STOCKFISH_PATH", str(no_system_engine / "nada"))
    with pytest.raises(EngineNotFound, match="STOCKFISH_PATH"):
        find_stockfish()


def test_engines_folder_in_project(no_system_engine):
    exe = _fake_binary(no_system_engine / "engines" / "stockfish" / _name())
    assert find_stockfish() == str(exe)


def test_not_found_message_mentions_engines_folder(no_system_engine):
    with pytest.raises(EngineNotFound, match="engines"):
        find_stockfish()
