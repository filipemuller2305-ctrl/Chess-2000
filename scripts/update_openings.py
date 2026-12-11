"""Atualiza o livro ECO (chesscheck/data/openings) a partir do lichess-org/chess-openings.

Baixa a.tsv..e.tsv e COPYING.txt de um commit fixo (padrão: o último de master),
valida cada arquivo (cabeçalho, ECO, lances legais) e só então substitui os
arquivos locais e reescreve SOURCE.txt. Depois rode os testes:

    python scripts/update_openings.py            # último commit
    python scripts/update_openings.py --commit <sha>
    pytest tests/test_openings.py tests/test_repertoire.py
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

import chess

REPO = "lichess-org/chess-openings"
DEST = Path(__file__).resolve().parent.parent / "chesscheck" / "data" / "openings"
FILES = ["a.tsv", "b.tsv", "c.tsv", "d.tsv", "e.tsv"]


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "chess-2000-openings-updater"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def resolve_commit(ref: str) -> tuple[str, str]:
    data = json.loads(_get(f"https://api.github.com/repos/{REPO}/commits/{ref}"))
    return data["sha"], data["commit"]["committer"]["date"][:10]


def validate(name: str, text: str) -> int:
    lines = text.rstrip("\n").split("\n")
    if lines[0].split("\t") != ["eco", "name", "pgn"]:
        raise ValueError(f"{name}: cabeçalho inesperado: {lines[0]!r}")
    for i, row in enumerate(lines[1:], 2):
        eco, title, pgn = row.split("\t")
        if not re.fullmatch(r"[A-E]\d\d", eco) or eco[0].lower() != name[0]:
            raise ValueError(f"{name}:{i}: ECO inválido {eco!r}")
        if not title:
            raise ValueError(f"{name}:{i}: nome vazio")
        board = chess.Board()
        for tok in pgn.split():
            if tok.endswith("."):
                continue
            board.push_san(re.sub(r"^\d+\.+", "", tok))
    return len(lines) - 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--commit", help="SHA do commit (padrão: último de master)")
    args = ap.parse_args()
    try:
        sha, date = resolve_commit(args.commit or "master")
    except OSError as e:
        if not args.commit:
            raise SystemExit(f"Não consegui consultar a API do GitHub ({e}); passe --commit <sha>.")
        sha, date = args.commit, "data desconhecida"
    raw = f"https://raw.githubusercontent.com/{REPO}/{sha}/"
    fetched = {}
    total = 0
    for f in FILES:
        text = _get(raw + f).decode("utf-8")
        total += validate(f, text)
        fetched[f] = text
    fetched["COPYING.txt"] = _get(raw + "COPYING.txt").decode("utf-8")
    DEST.mkdir(parents=True, exist_ok=True)
    for f, text in fetched.items():
        (DEST / f).write_text(text, encoding="utf-8")
    (DEST / "SOURCE.txt").write_text(
        f"Fonte: https://github.com/{REPO}\n"
        f"Commit: {sha} ({date})\n"
        "Licença: CC0 1.0 (COPYING.txt)\n"
        "Atualizar: python scripts/update_openings.py\n",
        encoding="utf-8",
    )
    print(f"{total} aberturas de {sha[:12]} gravadas em {DEST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
