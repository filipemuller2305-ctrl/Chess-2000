"""Confere os exemplos das lições com o Stockfish.

Para cada lance do aluno na solução de cada exemplo:

* o lance é o melhor da engine (profundidade `--depth`), ou dá mate;
* o segundo melhor lance fica pelo menos `MARGIN` centipawns atrás, para que o
  app possa cobrar um lance só. Lances alternativos que dão mate na hora são
  aceitos pelo app. Num mate forçado, o lance tem de ser o do mate mais curto
  (o enunciado diz "mate em N"), e mates mais longos não contam como empate.

Também confere que exemplos tirados do Lichess batem com o puzzle original,
quando o arquivo de puzzles do Lichess existe.

    python scripts/verify_lessons.py            # todas as lições
    python scripts/verify_lessons.py fork pin   # algumas

Sai com código 1 se algum exemplo falhar.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import chess  # noqa: E402
import chess.engine  # noqa: E402

from chesscheck.engine import find_stockfish  # noqa: E402
from chesscheck.exercises import get_puzzle  # noqa: E402
from chesscheck.lessons import BY_ID, LESSONS  # noqa: E402

MARGIN = 150  # cp entre o melhor lance e o segundo
MATE_CP = 100_000


def _cp(score: chess.engine.PovScore, turn: chess.Color) -> int:
    return score.pov(turn).score(mate_score=MATE_CP)


def check_example(eng: chess.engine.SimpleEngine, lesson_id: str, i: int, depth: int) -> list[str]:
    ex = BY_ID[lesson_id].examples[i]
    errors = []
    if ex.source:
        p = get_puzzle(ex.source)
        if p is not None and (p["fen"] != ex.fen or list(p["solution"]) != list(ex.solution)):
            errors.append(f"não bate com o puzzle {ex.source} do Lichess")
    board = chess.Board(ex.fen)
    for ply, uci in enumerate(ex.solution):
        move = chess.Move.from_uci(uci)
        if ply % 2 == 0:
            infos = eng.analyse(board, chess.engine.Limit(depth=depth), multipv=2)
            best = infos[0]["pv"][0]
            board.push(move)
            mates = board.is_checkmate()
            board.pop()
            if mates:
                board.push(move)
                continue
            if best != move:
                errors.append(f"lance {ply // 2 + 1}: a engine prefere {board.san(best)} a {board.san(move)}")
            elif infos[0]["score"].pov(board.turn).is_mate():
                pass  # o mate mais curto: o enunciado diz "mate em N", mates mais longos não servem
            elif len(infos) > 1:
                gap = _cp(infos[0]["score"], board.turn) - _cp(infos[1]["score"], board.turn)
                alt = infos[1]["pv"][0]
                board.push(alt)
                alt_mates = board.is_checkmate()
                board.pop()
                if gap < MARGIN and not alt_mates:
                    errors.append(f"lance {ply // 2 + 1}: {board.san(alt)} fica só {gap} cp atrás de {board.san(move)}")
        board.push(move)
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("lessons", nargs="*", help="ids das lições (padrão: todas)")
    ap.add_argument("--depth", type=int, default=20)
    args = ap.parse_args()
    ids = args.lessons or [lesson.id for lesson in LESSONS]
    eng = chess.engine.SimpleEngine.popen_uci(find_stockfish())
    failed = 0
    try:
        for lid in ids:
            for i in range(len(BY_ID[lid].examples)):
                errors = check_example(eng, lid, i, args.depth)
                print(f"{lid} #{i + 1}: " + ("OK" if not errors else "FALHOU: " + "; ".join(errors)))
                failed += bool(errors)
    finally:
        eng.quit()
    print(f"{failed} exemplo(s) com problema.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
