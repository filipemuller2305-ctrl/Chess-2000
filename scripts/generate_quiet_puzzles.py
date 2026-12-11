"""Gera chesscheck/data/quiet_puzzles.json: puzzles "sem tática".

Usa a mesma base do Lichess de scripts/import_lichess_puzzles.py. Cada puzzle
tático da base começa com o lance (humano) que o armou; a posição ANTES desse
lance é candidata a puzzle "sem tática", em que o lance da partida é a
armadilha. O Stockfish avalia todos os lances legais e `chesscheck.quiet`
decide se a posição serve (critérios no docstring do módulo).

    python scripts/generate_quiet_puzzles.py lichess_db_puzzle.csv.zst

Leva alguns minutos (todos os lances de cada posição são avaliados). O
resultado é determinístico para a mesma base, profundidade e parâmetros.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import sys
import time
import zlib
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import chess  # noqa: E402

from chesscheck import quiet  # noqa: E402
from chesscheck.engine import Analyzer  # noqa: E402
from chesscheck.lichess import Row, read_rows, track_for  # noqa: E402

DEFAULT_OUT = ROOT / "chesscheck" / "data" / "quiet_puzzles.json"

_az: Analyzer | None = None
_args: dict = {}


def _init(root_depth: int, move_depth: int, deep_depth: int) -> None:
    global _az
    _args.update(root_depth=root_depth, move_depth=move_depth, deep_depth=deep_depth)
    _az = Analyzer(depth=move_depth, threads=1).__enter__()


def _root(board: chess.Board) -> tuple[float, list[str]]:
    _az.limit = chess.engine.Limit(depth=_args["root_depth"])
    ev = _az.evaluate(board, multipv=1)
    line = _az.extend_line(board, ev.pv, quiet.QUIET_PLIES)
    return ev.eval_cp, [m.uci() for m in line]


def _move(board: chess.Board, mv: chess.Move, depth_key: str = "move_depth") -> tuple[float, list[str]]:
    _az.limit = chess.engine.Limit(depth=_args[depth_key])
    b = board.copy(stack=False)
    b.push(mv)
    ev = _az.evaluate(b, multipv=1)
    return -ev.eval_cp, [mv.uci(), *[m.uci() for m in ev.pv[: quiet.REFUTATION_PLIES - 1]]]


def _deep(board: chess.Board, mv: chess.Move) -> tuple[float, list[str]]:
    return _move(board, mv, "deep_depth")


def _work(row: Row) -> tuple[int, dict | None]:
    track = track_for(row.rating)
    p = quiet.analyze(_root, _move, row.puzzle_id, row.fen, row.moves[0], row.rating, track, row.game_url, deep=_deep)
    return track, p


def candidates(path: Path, sample: int) -> dict[int, list[Row]]:
    """Linhas boas da base, amostradas de forma determinística (crc32 do id)."""
    by_track: dict[int, list[Row]] = {}
    for rec in read_rows(path):
        try:
            row = Row.parse(rec)
        except (KeyError, ValueError):
            continue
        if not row.passes_filters() or zlib.crc32(row.puzzle_id.encode()) % sample:
            continue
        by_track.setdefault(track_for(row.rating), []).append(row)
    for rows in by_track.values():
        rows.sort(key=lambda r: (zlib.crc32(r.puzzle_id.encode()), r.puzzle_id))
    return by_track


def batches(by_track: dict[int, list[Row]], chosen: dict[int, list[dict]], per_track: int, size: int):
    """Lotes intercalados por trilha, só das trilhas que ainda não encheram."""
    pos = {t: 0 for t in by_track}
    while True:
        open_tracks = [t for t in sorted(by_track) if len(chosen.get(t, [])) < per_track and pos[t] < len(by_track[t])]
        if not open_tracks:
            return
        batch: list[Row] = []
        while len(batch) < size and any(pos[t] < len(by_track[t]) for t in open_tracks):
            for t in open_tracks:
                if pos[t] < len(by_track[t]) and len(batch) < size:
                    batch.append(by_track[t][pos[t]])
                    pos[t] += 1
        yield batch


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", type=Path, help="lichess_db_puzzle.csv.zst ou .csv")
    ap.add_argument("--per-track", type=int, default=100)
    ap.add_argument("--sample", type=int, default=40, help="usa 1 de cada N linhas da base")
    ap.add_argument("--root-depth", type=int, default=16)
    ap.add_argument("--move-depth", type=int, default=12)
    ap.add_argument("--deep-depth", type=int, default=18, help="reavaliação dos lances que decidem o puzzle")
    ap.add_argument("--workers", type=int, default=mp.cpu_count())
    ap.add_argument("--max-positions", type=int, default=6000, help="limite de posições avaliadas (0 = sem limite)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    if not args.source.exists():
        raise SystemExit(f"Arquivo não encontrado: {args.source}")

    t0 = time.time()
    by_track = candidates(args.source, args.sample)
    print(f"Candidatas: {sum(map(len, by_track.values())):,} em {time.time() - t0:.0f}s", flush=True)
    chosen: dict[int, list[dict]] = {}
    tried = 0
    with mp.Pool(args.workers, initializer=_init, initargs=(args.root_depth, args.move_depth, args.deep_depth)) as pool:
        for batch in batches(by_track, chosen, args.per_track, args.workers * 8):
            for track, p in pool.imap(_work, batch):
                tried += 1
                if p and len(chosen.setdefault(track, [])) < args.per_track:
                    chosen[track].append(p)
            print(f"  {tried} posições · aceitas {sum(map(len, chosen.values()))} "
                  f"{dict(sorted((t, len(v)) for t, v in chosen.items()))} · {time.time() - t0:.0f}s", flush=True)
            if args.max_positions and tried >= args.max_positions:
                break

    puzzles = [p for t in sorted(chosen) for p in chosen[t]]
    payload = {
        "source": "https://database.lichess.org/#puzzles",
        "license": "CC0",
        "generated": date.today().isoformat(),
        "params": {
            "root_depth": args.root_depth, "move_depth": args.move_depth,
            "deep_depth": args.deep_depth, "sample": args.sample,
        },
        "count": len(puzzles),
        "puzzles": puzzles,
    }
    args.out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Posições avaliadas: {tried} · aceitas: {len(puzzles)} "
          f"{dict(sorted((t, len(v)) for t, v in chosen.items()))} · {time.time() - t0:.0f}s")
    print(f"Arquivo: {args.out} ({args.out.stat().st_size / 1e6:.2f} MB)")


if __name__ == "__main__":
    main()
