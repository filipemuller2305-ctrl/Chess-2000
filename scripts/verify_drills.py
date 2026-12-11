"""Confere os drills de finais jogando com o Stockfish dos dois lados.

Para cada drill:

1. **Resolvível:** o Stockfish joga pelo usuário (`--user-time` por lance) contra
   o adversário do app (força máxima, 0,3 s por lance). O objetivo tem de ser
   alcançado dentro do limite de lances, com o mesmo juiz do app (inclusive a
   avaliação que encerra o drill cedo).
2. **Não trivial:** lances aleatórios pelo usuário não podem cumprir o objetivo
   (exceto nos drills de mate/defesa em que isso é esperado, listados em
   `TRIVIAL_OK`).

    python scripts/verify_drills.py            # todos
    python scripts/verify_drills.py D15 D19    # alguns

Sai com código 1 se algum drill falhar.
"""

from __future__ import annotations

import argparse
import multiprocessing as mp
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import chess  # noqa: E402
import chess.engine  # noqa: E402

from chesscheck.endgames import DRILLS, get_drill, judge_drill  # noqa: E402
from chesscheck.engine import find_stockfish  # noqa: E402
from chesscheck.exercises import DRILL_EVAL_DEPTH  # noqa: E402
from chesscheck.winprob import score_to_cp  # noqa: E402

OPP_TIME = 0.3  # o mesmo tempo do adversário no app (play.engine_move)
RANDOM_TRIES = 3
# Drills de defesa em que lances aleatórios às vezes empatam (afogamento,
# peão de torre): a checagem de "não trivial" só avisa.
TRIVIAL_OK = {"D03", "D13", "D16", "D17", "D18", "D22"}


def play(drill_id: str, user_time: float, rng: random.Random | None) -> tuple[str, str, int, list[str]]:
    drill = get_drill(drill_id)
    board = chess.Board(drill.fen)
    user = board.turn
    path = find_stockfish()
    sans: list[str] = []
    with chess.engine.SimpleEngine.popen_uci(path) as eng:
        moves = 0
        while True:
            if rng is None:
                mv = eng.play(board, chess.engine.Limit(time=user_time)).move
            else:
                mv = rng.choice(list(board.legal_moves))
            sans.append(board.san(mv))
            board.push(mv)
            moves += 1
            status = judge_drill(drill, board, moves, pending_reply=True)
            if status.state == "playing":
                reply = eng.play(board, chess.engine.Limit(time=OPP_TIME)).move
                if reply is None:
                    return "failed", f"engine sem lance em {board.fen()}", moves, sans
                sans.append(board.san(reply))
                board.push(reply)
                ev = None
                if not board.is_game_over(claim_draw=True):
                    info = eng.analyse(board, chess.engine.Limit(depth=DRILL_EVAL_DEPTH))
                    ev = score_to_cp(info["score"].pov(user))
                status = judge_drill(drill, board, moves, ev)
            if status.state != "playing":
                return status.state, status.message, moves, sans


def check(args: tuple[str, float]) -> tuple[str, list[str]]:
    drill_id, user_time = args
    drill = get_drill(drill_id)
    lines, ok = [], True
    state, msg, n, sans = play(drill_id, user_time, None)
    good = state == "success"
    ok &= good
    lines.append(f"  engine: {state} em {n}/{drill.max_moves} lances · {msg}")
    if not good:
        lines.append("    " + " ".join(sans))
    wins = 0
    for i in range(RANDOM_TRIES):
        r_state, _, r_n, _ = play(drill_id, user_time, random.Random(i))
        wins += r_state == "success"
    trivial = wins > 0
    if trivial and drill_id not in TRIVIAL_OK:
        ok = False
    lines.append(f"  aleatório: {wins}/{RANDOM_TRIES} sucessos" + (" (aceito)" if trivial and drill_id in TRIVIAL_OK else ""))
    head = f"{'OK ' if ok else 'FALHOU'} {drill_id} {drill.title}"
    return ("ok" if ok else "fail"), [head, *lines]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--user-time", type=float, default=0.5)
    ap.add_argument("--workers", type=int, default=mp.cpu_count())
    args = ap.parse_args()
    ids = args.ids or [d.id for d in DRILLS]
    failed = 0
    with mp.Pool(args.workers) as pool:
        for res, lines in pool.imap(check, [(i, args.user_time) for i in ids]):
            failed += res == "fail"
            print("\n".join(lines), flush=True)
    print(f"\n{len(ids) - failed}/{len(ids)} drills OK")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
