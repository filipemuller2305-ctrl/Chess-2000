"""Integração com o Stockfish (via python-chess / UCI)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from dataclasses import dataclass, field

import chess
import chess.engine

from .winprob import MATE_CP, centipawns_to_win_pct, score_to_cp

DEFAULT_DEPTH = int(os.environ.get("CHESSCHECK_DEPTH", "20"))


class EngineNotFound(RuntimeError):
    pass


PROJECT_DIR = Path(__file__).resolve().parent.parent
ENGINES_DIR = PROJECT_DIR / "engines"


def _is_executable(path: Path) -> bool:
    return path.is_file() and (os.name == "nt" or os.access(path, os.X_OK))


def _search_dir(folder: Path) -> str | None:
    """Procura um binário stockfish* na pasta e em subpastas (o zip oficial
    do Windows descompacta em uma subpasta)."""
    if not folder.is_dir():
        return None
    suffix = ".exe" if os.name == "nt" else ""
    found = sorted(
        p for p in folder.rglob("stockfish*")
        if _is_executable(p) and (not suffix or p.suffix.lower() == suffix)
    )
    return str(found[0]) if found else None


def find_stockfish() -> str:
    """Localiza o binário do Stockfish.

    Ordem: STOCKFISH_PATH (arquivo ou pasta), PATH, pasta engines/ do projeto
    e os caminhos comuns no Linux.
    """
    env = os.environ.get("STOCKFISH_PATH")
    if env:
        path = Path(env.strip().strip('"'))
        if _is_executable(path):
            return str(path)
        found = _search_dir(path)
        if found:
            return found
        raise EngineNotFound(
            f"STOCKFISH_PATH={env} não aponta para o executável do Stockfish "
            "nem para uma pasta que o contenha."
        )
    candidates = [
        shutil.which("stockfish"),
        _search_dir(ENGINES_DIR),
        "/usr/games/stockfish",
        "/usr/local/bin/stockfish",
    ]
    for path in candidates:
        if path and _is_executable(Path(path)):
            return path
    raise EngineNotFound(
        "Stockfish não encontrado. Baixe em https://stockfishchess.org/download/ "
        f"e descompacte na pasta {ENGINES_DIR}, ou defina STOCKFISH_PATH."
    )


@dataclass
class PositionEval:
    """Avaliação de uma posição, do ponto de vista do lado que vai jogar."""

    eval_cp: float
    best_move: chess.Move | None
    pv: list[chess.Move] = field(default_factory=list)
    second_best_cp: float | None = None
    second_best_move: chess.Move | None = None

    @property
    def win_pct(self) -> float:
        return round(centipawns_to_win_pct(self.eval_cp) * 100, 2)


def terminal_eval(board: chess.Board) -> PositionEval | None:
    """Avaliação exata para posições terminais (sem chamar a engine)."""
    if board.is_checkmate():
        return PositionEval(eval_cp=-float(MATE_CP), best_move=None)
    if board.is_game_over(claim_draw=False):
        return PositionEval(eval_cp=0.0, best_move=None)
    return None


class Analyzer:
    """Wrapper de contexto sobre uma instância do Stockfish.

    Uso:
        with Analyzer(depth=20) as az:
            ev = az.evaluate(board)
    """

    def __init__(
        self,
        engine_path: str | None = None,
        depth: int | None = None,
        time_limit: float | None = None,
        threads: int | None = None,
        hash_mb: int | None = None,
    ) -> None:
        self.engine_path = engine_path or find_stockfish()
        self.limit = (
            chess.engine.Limit(time=time_limit)
            if time_limit is not None
            else chess.engine.Limit(depth=depth or DEFAULT_DEPTH)
        )
        self.options: dict[str, int] = {}
        threads = threads or int(os.environ.get("CHESSCHECK_THREADS", "0") or 0)
        if threads:
            self.options["Threads"] = threads
        if hash_mb:
            self.options["Hash"] = hash_mb
        self._engine: chess.engine.SimpleEngine | None = None

    def __enter__(self) -> "Analyzer":
        self._engine = chess.engine.SimpleEngine.popen_uci(self.engine_path)
        if self.options:
            self._engine.configure(self.options)
        return self

    def __exit__(self, *exc: object) -> None:
        if self._engine is not None:
            self._engine.quit()
            self._engine = None

    def evaluate(self, board: chess.Board, multipv: int = 2) -> PositionEval:
        terminal = terminal_eval(board)
        if terminal is not None:
            return terminal
        if self._engine is None:
            raise RuntimeError("Use o Analyzer dentro de um bloco `with`.")
        infos = self._engine.analyse(board, self.limit, multipv=multipv)
        pov = board.turn
        top = infos[0]
        pv = list(top.get("pv", []))
        ev = PositionEval(
            eval_cp=score_to_cp(top["score"].pov(pov)),
            best_move=pv[0] if pv else None,
            pv=pv,
        )
        if len(infos) > 1 and infos[1].get("pv"):
            ev.second_best_cp = score_to_cp(infos[1]["score"].pov(pov))
            ev.second_best_move = infos[1]["pv"][0]
        return ev


    def extend_line(self, board: chess.Board, line: list[chess.Move], min_plies: int, max_calls: int = 3) -> list[chess.Move]:
        """Completa uma linha principal curta até `min_plies` meios-lances.

        O Stockfish às vezes devolve a PV truncada (corte por tabela de hash).
        Aqui a linha é continuada avaliando a posição em que ela parou.
        """
        out = []
        b = board.copy(stack=False)
        for mv in line:
            if mv not in b.legal_moves:
                break
            out.append(mv)
            b.push(mv)
        calls = 0
        while len(out) < min_plies and calls < max_calls and not b.is_game_over():
            ev = self.evaluate(b, multipv=1)
            calls += 1
            if not ev.pv:
                break
            for mv in ev.pv:
                if len(out) >= min_plies or mv not in b.legal_moves:
                    break
                out.append(mv)
                b.push(mv)
        return out


def analyze_position_with_stockfish(
    board: chess.Board, engine_path: str | None = None, time_limit: float = 0.5
) -> dict:
    """Equivalente à função de referência da Seção 5 (avaliação do POV das Brancas)."""
    with Analyzer(engine_path=engine_path, time_limit=time_limit) as az:
        ev = az.evaluate(board, multipv=1)
    white_cp = ev.eval_cp if board.turn == chess.WHITE else -ev.eval_cp
    return {
        "eval_cp": white_cp,
        "best_move": ev.best_move.uci() if ev.best_move else None,
        "win_pct": round(centipawns_to_win_pct(white_cp) * 100, 2),
    }
