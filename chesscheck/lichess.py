"""Conversão da base de puzzles do Lichess para o formato do ChessCheck.

Base: https://database.lichess.org/#puzzles (licença CC0). Colunas do CSV:

    PuzzleId,FEN,Moves,Rating,RatingDeviation,Popularity,NbPlays,Themes,GameUrl,OpeningTags

No Lichess, `FEN` é a posição ANTES do lance do adversário. O 1º lance de
`Moves` é esse lance (ele "arma" o puzzle); o resto é a solução, alternando
jogador e adversário. No ChessCheck, `fen` já é a posição depois desse lance,
`last_move` é o lance e `solution` é o resto.

Os temas são traduzidos para os nomes usados no app (`THEME_PT`). Os slugs
originais ficam em `lichess_themes`.
"""

from __future__ import annotations

import csv
import heapq
import io
import math
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import chess

# Faixas de rating de cada trilha (mesmas do currículo: 800–2000).
TRACK_BOUNDS = [(1, 0, 1000), (2, 1000, 1200), (3, 1200, 1400), (4, 1400, 1600), (5, 1600, 1800), (6, 1800, 10_000)]

THEME_PT = {
    "mateIn1": "Mate em 1",
    "mateIn2": "Mate em 2",
    "mateIn3": "Mate em 3",
    "mateIn4": "Mate em 4",
    "mateIn5": "Mate em 5",
    "backRankMate": "Mate no corredor",
    "smotheredMate": "Mate abafado",
    "anastasiaMate": "Mate de Anastácia",
    "arabianMate": "Mate árabe",
    "bodenMate": "Mate de Boden",
    "doubleBishopMate": "Mate dos dois bispos",
    "dovetailMate": "Mate da cauda de andorinha",
    "hookMate": "Mate do gancho",
    "hangingPiece": "Peça pendurada",
    "fork": "Garfo (duplo ataque)",
    "pin": "Cravada",
    "skewer": "Espeto",
    "discoveredAttack": "Ataque descoberto",
    "doubleCheck": "Xeque duplo",
    "xRayAttack": "Raio X",
    "promotion": "Promoção",
    "underPromotion": "Subpromoção",
    "advancedPawn": "Peão avançado",
    "sacrifice": "Sacrifício",
    "deflection": "Desvio",
    "attraction": "Atração",
    "clearance": "Liberação de casa",
    "interference": "Interferência",
    "intermezzo": "Lance intermediário",
    "capturingDefender": "Eliminação do defensor",
    "trappedPiece": "Peça presa",
    "quietMove": "Lance tranquilo",
    "defensiveMove": "Lance defensivo",
    "zugzwang": "Zugzwang",
    "exposedKing": "Rei exposto",
    "kingsideAttack": "Ataque na ala do rei",
    "queensideAttack": "Ataque na ala da dama",
    "attackingF2F7": "Ataque a f2/f7",
    "enPassant": "En passant",
    "castling": "Roque",
    "pawnEndgame": "Final de peões",
    "rookEndgame": "Final de torres",
    "bishopEndgame": "Final de bispos",
    "knightEndgame": "Final de cavalos",
    "queenEndgame": "Final de damas",
    "queenRookEndgame": "Final de dama e torre",
}

# Grupos usados para dar variedade à seleção (o primeiro que casar).
BUCKETS: list[tuple[str, set[str]]] = [
    ("mate", {"mate"}),
    ("fork", {"fork"}),
    ("pin_skewer", {"pin", "skewer", "xRayAttack"}),
    ("discovered", {"discoveredAttack", "doubleCheck"}),
    ("hanging", {"hangingPiece", "trappedPiece"}),
    ("promotion", {"promotion", "advancedPawn", "underPromotion"}),
    ("combination", {"sacrifice", "deflection", "attraction", "clearance", "interference", "capturingDefender", "intermezzo"}),
    ("quiet", {"quietMove", "defensiveMove", "zugzwang"}),
    ("endgame", {"endgame"}),
]

# Filtros de qualidade (ver o README para os critérios).
MIN_POPULARITY = 85
MIN_PLAYS = 500
MAX_RATING_DEVIATION = 80
MIN_RATING = 600
MAX_RATING = 2400


def track_for(rating: int) -> int:
    for track, lo, hi in TRACK_BOUNDS:
        if lo <= rating < hi:
            return track
    return 6


def bucket_for(themes: set[str]) -> str:
    for name, keys in BUCKETS:
        if themes & keys:
            return name
    return "other"


@dataclass
class Row:
    puzzle_id: str
    fen: str
    moves: list[str]
    rating: int
    deviation: int
    popularity: int
    plays: int
    themes: list[str]
    game_url: str

    @classmethod
    def parse(cls, rec: dict) -> "Row":
        return cls(
            puzzle_id=rec["PuzzleId"],
            fen=rec["FEN"],
            moves=rec["Moves"].split(),
            rating=int(rec["Rating"]),
            deviation=int(rec["RatingDeviation"]),
            popularity=int(rec["Popularity"]),
            plays=int(rec["NbPlays"]),
            themes=rec["Themes"].split(),
            game_url=rec.get("GameUrl", ""),
        )

    def passes_filters(self) -> bool:
        return (
            self.popularity >= MIN_POPULARITY
            and self.plays >= MIN_PLAYS
            and self.deviation <= MAX_RATING_DEVIATION
            and MIN_RATING <= self.rating < MAX_RATING
            and len(self.moves) >= 2
        )

    def score(self) -> float:
        """Prioridade: popularidade e número de partidas jogadas."""
        return self.popularity + 5 * math.log10(max(1, self.plays))


def convert(row: Row) -> dict | None:
    """Puzzle no formato do app, ou None se a linha for inválida."""
    try:
        board = chess.Board(row.fen)
        moves = [chess.Move.from_uci(m) for m in row.moves]
    except ValueError:
        return None
    b = board.copy()
    for mv in moves:
        if mv not in b.legal_moves:
            return None
        b.push(mv)
    setup = moves[0]
    board.push(setup)
    themes = set(row.themes)
    mate_in = next((int(t[6:]) for t in row.themes if t.startswith("mateIn") and t[6:].isdigit()), None)
    if "mate" in themes:
        goal = "mate"
        if mate_in is None:
            mate_in = len(moves[1:]) // 2 + 1
        if not b.is_checkmate():
            return None  # puzzle de mate que não termina em mate: descarta
    elif "equality" in themes:
        goal = "equality"
    else:
        goal = "advantage"
    return {
        "id": "L" + row.puzzle_id,
        "fen": board.fen(),
        "last_move": setup.uci(),
        "solution": [m.uci() for m in moves[1:]],
        "mate_in": mate_in if goal == "mate" else None,
        "goal": goal,
        "themes": [THEME_PT[t] for t in row.themes if t in THEME_PT] or ["Tática"],
        "lichess_themes": row.themes,
        "rating": row.rating,
        "track": track_for(row.rating),
        "source": "lichess",
        "url": row.game_url,
    }


def read_rows(path: Path) -> Iterator[dict]:
    """Lê o CSV do Lichess, comprimido (.zst) ou não."""
    if path.suffix == ".zst":
        try:
            import zstandard
        except ImportError as e:  # pragma: no cover - depende do ambiente
            raise SystemExit(
                "Para ler o .zst instale o zstandard (pip install zstandard) "
                "ou descompacte o arquivo antes."
            ) from e
        with path.open("rb") as fh:
            reader = zstandard.ZstdDecompressor().stream_reader(fh)
            yield from csv.DictReader(io.TextIOWrapper(reader, encoding="utf-8", newline=""))
    else:
        with path.open(encoding="utf-8", newline="") as fh:
            yield from csv.DictReader(fh)


def select(records: Iterable[dict], per_track: int) -> tuple[list[dict], dict]:
    """Escolhe até `per_track` puzzles por trilha, variando os temas.

    Mantém os melhores (por `Row.score`) de cada trilha e grupo de temas e
    depois os intercala grupo a grupo. Resultado determinístico.
    """
    heaps: dict[tuple[int, str], list] = {}
    stats = {"read": 0, "filtered": 0, "invalid": 0}
    for rec in records:
        stats["read"] += 1
        try:
            row = Row.parse(rec)
        except (KeyError, ValueError):
            stats["invalid"] += 1
            continue
        if not row.passes_filters():
            continue
        stats["filtered"] += 1
        key = (track_for(row.rating), bucket_for(set(row.themes)))
        heap = heaps.setdefault(key, [])
        item = (row.score(), row.puzzle_id, row)
        if len(heap) < per_track:
            heapq.heappush(heap, item)
        elif item[:2] > heap[0][:2]:
            heapq.heapreplace(heap, item)

    out: list[dict] = []
    for track, _, _ in TRACK_BOUNDS:
        groups = [
            sorted(h, key=lambda it: (-it[0], it[1]))
            for (t, _), h in sorted(heaps.items()) if t == track
        ]
        chosen = 0
        idx = 0
        while chosen < per_track and any(idx < len(g) for g in groups):
            for g in groups:
                if idx < len(g) and chosen < per_track:
                    puzzle = convert(g[idx][2])
                    if puzzle is None:
                        stats["invalid"] += 1
                    else:
                        out.append(puzzle)
                        chosen += 1
            idx += 1
    out.sort(key=lambda p: (p["track"], p["rating"], p["id"]))
    stats["selected"] = len(out)
    return out, stats
