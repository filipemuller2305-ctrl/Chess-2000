"""Gera chesscheck/data/blunder_checks.json para o modo "Blunder check" (CCAT).

Cada item é uma posição e um lance candidato do lado que joga. A pergunta é:
"esse lance é seguro?". As posições vêm da base de puzzles do Lichess (CC0),
na posição ANTES do lance que deu origem ao puzzle (o erro do adversário):

* **Inseguro:** o candidato é o próprio erro da partida, e a refutação é o
  primeiro lance da solução do puzzle.
* **Seguro:** em outra posição do mesmo tipo, o candidato é um dos melhores
  lances da engine (até `SAFE_MARGIN` cp do melhor). Quando há, prefere uma
  captura ou um xeque, para que "capturar é perigoso" não vire pista.

Tudo é conferido pelo Stockfish (profundidade `--depth`):

* inseguro: o candidato perde pelo menos `UNSAFE_LOSS` cp em relação ao melhor
  lance, o lado não estava perdido antes, e o lance do puzzle está entre as
  refutações aceitas (respostas até `REFUTATION_MARGIN` cp da melhor que
  mantêm a perda);
* seguro: o candidato perde no máximo `SAFE_MARGIN` cp.

Os puzzles que já estão no app (lichess_puzzles.json) ficam de fora.

    python scripts/generate_blunder_checks.py /caminho/lichess_db_puzzle.csv.zst
    python scripts/generate_blunder_checks.py base.csv.zst --per-track 60 --depth 16
"""

from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import chess  # noqa: E402
import chess.engine  # noqa: E402

from chesscheck.engine import find_stockfish  # noqa: E402
from chesscheck.lichess import TRACK_BOUNDS, Row, read_rows, track_for  # noqa: E402

OUT = ROOT / "chesscheck" / "data" / "blunder_checks.json"
APP_PUZZLES = ROOT / "chesscheck" / "data" / "lichess_puzzles.json"

UNSAFE_LOSS = 200
SAFE_MARGIN = 40
REFUTATION_MARGIN = 80
LOST_BEFORE = -250  # lado já perdido: o "erro" não ensina nada
MATE = 100_000

_ENGINE: chess.engine.SimpleEngine | None = None
_DEPTH = 16


def _init(depth: int) -> None:
    global _ENGINE, _DEPTH
    _ENGINE = chess.engine.SimpleEngine.popen_uci(find_stockfish())
    _DEPTH = depth


def _cp(score: chess.engine.PovScore, color: chess.Color) -> int:
    return score.pov(color).score(mate_score=MATE)


def _analyse(board: chess.Board, multipv: int) -> list[dict]:
    return _ENGINE.analyse(board, chess.engine.Limit(depth=_DEPTH), multipv=multipv)


def _line_san(board: chess.Board, moves) -> list[str]:
    b = board.copy()
    out = []
    for m in moves:
        out.append(b.san(m))
        b.push(m)
    return out


def _evaluate(task: tuple[str, str, str, str, int, str]) -> dict | None:
    kind, pid, fen, blunder_uci, rating, url = task
    board = chess.Board(fen)
    mover = board.turn
    top = _analyse(board, 4 if kind == "safe" else 1)
    best = _cp(top[0]["score"], mover)
    if best < LOST_BEFORE or abs(best) >= MATE // 2:
        return None

    if kind == "unsafe":
        cand = chess.Move.from_uci(blunder_uci)
    else:
        near = [i["pv"][0] for i in top if best - _cp(i["score"], mover) <= SAFE_MARGIN]
        if chess.Move.from_uci(blunder_uci) in near:
            near.remove(chess.Move.from_uci(blunder_uci))
        if not near:
            return None
        forcing = [m for m in near if board.is_capture(m) or board.gives_check(m)]
        cand = (forcing or near)[0]

    after = board.copy()
    after.push(cand)
    if after.is_game_over():
        return None
    replies = _analyse(after, 4)
    value = _cp(replies[0]["score"], mover)
    loss = best - value
    item = {
        "id": f"B{pid}{'u' if kind == 'unsafe' else 's'}",
        "fen": fen,
        "move": cand.uci(),
        "san": board.san(cand),
        "safe": kind == "safe",
        "eval_before": best,
        "eval_after": value,
        "rating": rating,
        "track": track_for(rating),
        "url": url,
    }
    if kind == "safe":
        if loss > SAFE_MARGIN:
            return None
        item.update(refutations=[], refutation_san=None, line_san=_line_san(after, replies[0]["pv"][:4]))
        return item

    if loss < UNSAFE_LOSS:
        return None
    opp = not mover
    best_opp = _cp(replies[0]["score"], opp)
    accepted = [
        r["pv"][0] for r in replies
        if best_opp - _cp(r["score"], opp) <= REFUTATION_MARGIN and best - _cp(r["score"], mover) >= UNSAFE_LOSS
    ]
    return item | {
        "refutations": [m.uci() for m in accepted],
        "refutation_san": after.san(replies[0]["pv"][0]),
        "line_san": _line_san(after, replies[0]["pv"][:4]),
    }


def _order(pid: str) -> str:
    return hashlib.sha1(pid.encode()).hexdigest()


def collect(source: Path, per_track: int, exclude: set[str]) -> list[tuple]:
    """Candidatos por trilha (o dobro do necessário de cada tipo), em ordem pseudoaleatória."""
    want = 4 * per_track
    by_track: dict[int, list[tuple]] = {t: [] for t, _, _ in TRACK_BOUNDS}
    for rec in read_rows(source):
        try:
            row = Row.parse(rec)
        except (KeyError, ValueError):
            continue
        if not row.passes_filters() or "L" + row.puzzle_id in exclude:
            continue
        lst = by_track[track_for(row.rating)]
        lst.append((_order(row.puzzle_id), row))
        if len(lst) > 6 * want:  # mantém só os primeiros pela ordem do hash
            lst.sort(key=lambda x: x[0])
            del lst[want * 3:]
    tasks = []
    for t, lst in by_track.items():
        lst.sort(key=lambda x: x[0])
        rows = [r for _, r in lst[:want]]
        for i, row in enumerate(rows):
            kind = "unsafe" if i % 2 == 0 else "safe"
            tasks.append((kind, row.puzzle_id, row.fen, row.moves[0], row.rating, row.game_url))
    return tasks


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("source", type=Path)
    ap.add_argument("--per-track", type=int, default=60, help="itens de cada tipo por trilha")
    ap.add_argument("--depth", type=int, default=16)
    ap.add_argument("--workers", type=int, default=max(1, mp.cpu_count() - 1))
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()

    exclude = {p["id"] for p in json.loads(APP_PUZZLES.read_text(encoding="utf-8"))["puzzles"]} if APP_PUZZLES.exists() else set()
    tasks = collect(args.source, args.per_track, exclude)
    print(f"{len(tasks)} candidatos; avaliando com {args.workers} processo(s)...", flush=True)
    kept: dict[tuple[int, bool], list[dict]] = {}
    with mp.Pool(args.workers, initializer=_init, initargs=(args.depth,)) as pool:
        for n, item in enumerate(pool.imap(_evaluate, tasks, chunksize=4), 1):
            if item is not None:
                kept.setdefault((item["track"], item["safe"]), []).append(item)
            if n % 100 == 0:
                print(f"  {n}/{len(tasks)}", flush=True)
    items = []
    for key in sorted(kept):
        items += sorted(kept[key], key=lambda x: _order(x["id"]))[: args.per_track]
    items.sort(key=lambda x: (x["track"], x["rating"], x["id"]))
    summary = {f"T{t} {'seguros' if s else 'inseguros'}": len(v[: args.per_track]) for (t, s), v in sorted(kept.items())}
    args.out.write_text(json.dumps({
        "source": "Lichess puzzle database (CC0), posição antes do lance que originou o puzzle",
        "generated": date.today().isoformat(),
        "depth": args.depth,
        "items": items,
    }, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    print(f"{len(items)} itens gravados em {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
