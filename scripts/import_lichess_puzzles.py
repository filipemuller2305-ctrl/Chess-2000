"""Gera chesscheck/data/lichess_puzzles.json a partir da base do Lichess.

1. Baixe https://database.lichess.org/lichess_db_puzzle.csv.zst (~250 MB).
2. Rode (na raiz do projeto):

       pip install zstandard            # só para ler o .zst direto
       python scripts/import_lichess_puzzles.py lichess_db_puzzle.csv.zst

   Também aceita o .csv já descompactado. Leva alguns minutos.

O resultado tem até `--per-track` puzzles por trilha (padrão 800, ~4.800 no
total), com variedade de temas. A base do Lichess é CC0 (domínio público).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from chesscheck.lichess import read_rows, select  # noqa: E402

DEFAULT_OUT = ROOT / "chesscheck" / "data" / "lichess_puzzles.json"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", type=Path, help="lichess_db_puzzle.csv.zst ou .csv")
    ap.add_argument("--per-track", type=int, default=800)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    if not args.source.exists():
        raise SystemExit(f"Arquivo não encontrado: {args.source}")

    puzzles, stats = select(read_rows(args.source), args.per_track)
    payload = {
        "source": "https://database.lichess.org/#puzzles",
        "license": "CC0",
        "generated": date.today().isoformat(),
        "count": len(puzzles),
        "puzzles": puzzles,
    }
    args.out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    by_track = {}
    for p in puzzles:
        by_track[p["track"]] = by_track.get(p["track"], 0) + 1
    print(f"Linhas lidas: {stats['read']:,} · passaram nos filtros: {stats['filtered']:,} · inválidas: {stats['invalid']}")
    print(f"Selecionados: {len(puzzles)} · por trilha: {dict(sorted(by_track.items()))}")
    print(f"Arquivo: {args.out} ({args.out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
