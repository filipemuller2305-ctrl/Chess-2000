"""Livro de aberturas: ECO completo do Lichess + linhas de repertório curadas.

* `BOOK_LINES`: linhas citadas nas trilhas (nomes em português). Continuam
  no livro; o nome delas vale quando o ECO não nomeia a posição.
* `chesscheck/data/openings/*.tsv`: a base aberta do Lichess
  (github.com/lichess-org/chess-openings, CC0), com ~3.900 posições
  nomeadas. É indexada por posição (EPD), então transposições contam.

Um lance está "no livro" quando a posição depois dele aparece em alguma linha
(curada ou do ECO). O nome é o da posição nomeada mais profunda alcançada.
Os nomes do ECO vêm em inglês; `translate` traduz a família e os termos mais
comuns ("Sicilian Defense: Najdorf Variation" → "Defesa Siciliana: Variação
Najdorf"). O nome original fica em `name_en`.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import chess

DATA_DIR = Path(__file__).resolve().parent / "data" / "openings"

# (código ECO, nome, linha em SAN)
BOOK_LINES: list[tuple[str, str, str]] = [
    ("C50", "Jogo Italiano", "e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d3 d6 O-O O-O"),
    ("C50", "Jogo Italiano (Giuoco Pianissimo)", "e4 e5 Nf3 Nc6 Bc4 Bc5 d3 Nf6 O-O d6 c3"),
    ("C55", "Defesa dos Dois Cavalos", "e4 e5 Nf3 Nc6 Bc4 Nf6 d3 Be7 O-O O-O"),
    ("C60", "Ruy Lopez", "e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O"),
    ("C65", "Ruy Lopez, Defesa Berlinense", "e4 e5 Nf3 Nc6 Bb5 Nf6 O-O Nxe4 d4 Nd6 Bxc6 dxc6 dxe5 Nf5"),
    ("C42", "Defesa Petrov", "e4 e5 Nf3 Nf6 Nxe5 d6 Nf3 Nxe4 d4 d5 Bd3"),
    ("B90", "Siciliana Aberta, Najdorf", "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6"),
    ("B33", "Siciliana Aberta, Sveshnikov", "e4 c5 Nf3 Nc6 d4 cxd4 Nxd4 Nf6 Nc3 e5 Ndb5 d6"),
    ("B40", "Siciliana Aberta, Taimanov", "e4 c5 Nf3 e6 d4 cxd4 Nxd4 Nc6 Nc3 Qc7"),
    ("B22", "Siciliana Alapin", "e4 c5 c3 Nf6 e5 Nd5 d4 cxd4 Nf3"),
    ("C11", "Defesa Francesa, Clássica", "e4 e6 d4 d5 Nc3 Nf6 Bg5 Be7 e5 Nfd7"),
    ("C15", "Defesa Francesa, Winawer", "e4 e6 d4 d5 Nc3 Bb4 e5 c5 a3 Bxc3+ bxc3"),
    ("C02", "Defesa Francesa, Avanço", "e4 e6 d4 d5 e5 c5 c3 Nc6 Nf3 Qb6"),
    ("B12", "Caro-Kann, Avanço", "e4 c6 d4 d5 e5 Bf5 Nf3 e6 Be2"),
    ("B18", "Caro-Kann, Clássica", "e4 c6 d4 d5 Nc3 dxe4 Nxe4 Bf5 Ng3 Bg6"),
    ("D37", "Gambito da Rainha Recusado", "d4 d5 c4 e6 Nc3 Nf6 Bg5 Be7 e3 O-O Nf3"),
    ("D35", "Gambito da Rainha Recusado, Karlsbad", "d4 d5 c4 e6 Nc3 Nf6 cxd5 exd5 Bg5 c6 e3 Be7 Bd3"),
    ("D30", "Gambito da Rainha Recusado", "d4 d5 c4 e6 Nf3 Nf6 g3 Be7 Bg2 O-O O-O"),
    ("D20", "Gambito da Rainha Aceito", "d4 d5 c4 dxc4 Nf3 Nf6 e3 e6 Bxc4 c5 O-O a6"),
    ("D10", "Defesa Eslava", "d4 d5 c4 c6 Nf3 Nf6 Nc3 dxc4 a4 Bf5"),
    ("D02", "Sistema London", "d4 d5 Bf4 Nf6 e3 e6 Nf3 c5 c3 Nc6 Nbd2 Bd6 Bg3"),
    ("D02", "Sistema London", "d4 d5 Nf3 Nf6 Bf4 e6 e3 c5 c3 Nc6 Nbd2 Bd6 Bg3"),
    ("A46", "Sistema London", "d4 Nf6 Nf3 e6 Bf4 c5 e3 Nc6 c3 d5 Nbd2"),
    ("A45", "Sistema London", "d4 Nf6 Bf4 g6 e3 Bg7 Nf3 O-O Be2 d6 h3"),
    ("E60", "Índia do Rei", "d4 Nf6 c4 g6 Nc3 Bg7 e4 d6 Nf3 O-O Be2 e5 O-O Nc6 d5 Ne7"),
    ("E20", "Nimzo-Índia", "d4 Nf6 c4 e6 Nc3 Bb4 Qc2 O-O a3 Bxc3+ Qxc3"),
    ("E15", "Índia da Dama", "d4 Nf6 c4 e6 Nf3 b6 g3 Ba6 b3 Bb4+ Bd2 Be7"),
    ("A10", "Inglesa", "c4 e5 Nc3 Nf6 Nf3 Nc6 g3 d5 cxd5 Nxd5 Bg2"),
    ("A04", "Abertura Réti", "Nf3 d5 g3 Nf6 Bg2 e6 O-O Be7 d3 O-O"),
]

_BOOK: list[tuple[str, str, list[str]]] = [
    (eco, name, line.split()) for eco, name, line in BOOK_LINES
]


def _normalize(san: str) -> str:
    return san.rstrip("+#!?")


def position_key(board: chess.Board) -> str:
    """Posição sem os contadores de lances (transposições se encontram)."""
    return board.epd()


# ------------------------------------------------------------- tradução ---

FAMILY_PT = {
    "Sicilian Defense": "Defesa Siciliana",
    "French Defense": "Defesa Francesa",
    "Queen's Gambit Declined": "Gambito da Dama Recusado",
    "Queen's Gambit Accepted": "Gambito da Dama Aceito",
    "Queen's Gambit": "Gambito da Dama",
    "Italian Game": "Jogo Italiano",
    "English Opening": "Abertura Inglesa",
    "King's Gambit Accepted": "Gambito do Rei Aceito",
    "King's Gambit Declined": "Gambito do Rei Recusado",
    "King's Gambit": "Gambito do Rei",
    "King's Indian Defense": "Defesa Índia do Rei",
    "King's Indian Attack": "Ataque Índio do Rei",
    "Caro-Kann Defense": "Defesa Caro-Kann",
    "Nimzo-Indian Defense": "Defesa Nimzo-Índia",
    "Queen's Pawn Game": "Jogo do Peão da Dama",
    "King's Pawn Game": "Jogo do Peão do Rei",
    "Semi-Slav Defense": "Defesa Semi-Eslava",
    "Slav Defense": "Defesa Eslava",
    "Dutch Defense": "Defesa Holandesa",
    "Benoni Defense": "Defesa Benoni",
    "Grünfeld Defense": "Defesa Grünfeld",
    "Neo-Grünfeld Defense": "Defesa Neo-Grünfeld",
    "Queen's Indian Defense": "Defesa Índia da Dama",
    "Bogo-Indian Defense": "Defesa Bogo-Índia",
    "Old Indian Defense": "Defesa Índia Antiga",
    "Indian Defense": "Defesa Índia",
    "Alekhine Defense": "Defesa Alekhine",
    "Scotch Game": "Jogo Escocês",
    "Petrov's Defense": "Defesa Petrov",
    "Four Knights Game": "Jogo dos Quatro Cavalos",
    "Three Knights Opening": "Abertura dos Três Cavalos",
    "Scandinavian Defense": "Defesa Escandinava",
    "Philidor Defense": "Defesa Philidor",
    "Réti Opening": "Abertura Réti",
    "Vienna Game": "Jogo Vienense",
    "Vienna Gambit": "Gambito Vienense",
    "Bishop's Opening": "Abertura do Bispo",
    "Modern Defense": "Defesa Moderna",
    "Catalan Opening": "Abertura Catalã",
    "Pirc Defense": "Defesa Pirc",
    "Polish Opening": "Abertura Polonesa",
    "Hungarian Opening": "Abertura Húngara",
    "Center Game": "Jogo do Centro",
    "Danish Gambit": "Gambito Dinamarquês",
    "Latvian Gambit": "Gambito Letão",
    "Latvian Gambit Accepted": "Gambito Letão Aceito",
    "Benko Gambit": "Gambito Benko",
    "Benko Gambit Accepted": "Gambito Benko Aceito",
    "English Defense": "Defesa Inglesa",
}

# Termo final → (substantivo em PT, gênero). "Najdorf Variation" → "Variação Najdorf".
_NOUNS = {
    "Variation": ("Variação", "f"),
    "Defense": ("Defesa", "f"),
    "Line": ("Linha", "f"),
    "Opening": ("Abertura", "f"),
    "Trap": ("Armadilha", "f"),
    "Attack": ("Ataque", "m"),
    "Gambit": ("Gambito", "m"),
    "Countergambit": ("Contragambito", "m"),
    "Counterattack": ("Contra-ataque", "m"),
    "System": ("Sistema", "m"),
    "Game": ("Jogo", "m"),
}
_ADJ = {
    "Classical": ("Clássica", "Clássico"),
    "Modern": ("Moderna", "Moderno"),
    "Closed": ("Fechada", "Fechado"),
    "Open": ("Aberta", "Aberto"),
    "Old": ("Antiga", "Antigo"),
    "Accelerated": ("Acelerada", "Acelerado"),
    "Normal": ("Normal", "Normal"),
    "Exchange": ("das Trocas", "das Trocas"),
    "Advance": ("do Avanço", "do Avanço"),
    "Fianchetto": ("com Fianqueto", "com Fianqueto"),
    "Defensive": ("Defensiva", "Defensivo"),
}
_WHOLE = {
    "Main Line": "Linha principal",
    "Accepted": "Aceito",
    "Declined": "Recusado",
    "Deferred": "Adiada",
}


_PHRASES = {
    "Two Knights": "dos Dois Cavalos",
    "Three Knights": "dos Três Cavalos",
    "Four Knights": "dos Quatro Cavalos",
}


def _segment(seg: str) -> str:
    seg = seg.strip()
    if seg in _WHOLE:
        return _WHOLE[seg]
    if seg in _ADJ:  # "Closed" sozinho = (Variação) Fechada
        return _ADJ[seg][0]
    for en, pt in _PHRASES.items():
        seg = seg.replace(en, pt)
    if seg.startswith("with "):
        return "com " + seg[5:]
    words = seg.split(" ")
    if len(words) >= 2 and words[-1] in _NOUNS:
        noun, gender = _NOUNS[words[-1]]
        rest = words[:-1]
        if rest and rest[-1] in ("Accepted", "Declined"):
            noun += " " + _WHOLE[rest.pop()]
        adjs, names = [], []
        for w in rest:
            if w in _ADJ:
                adjs.append(_ADJ[w][0 if gender == "f" else 1])
            else:
                names.append(w)
        return " ".join([noun, *names, *adjs])
    return seg


def translate(name_en: str) -> str:
    """Nome do ECO do Lichess em português (família + termos comuns)."""
    family, _, rest = name_en.partition(": ")
    head, *extra = family.split(", ")
    out = FAMILY_PT.get(head) or _segment(head)
    parts = [_segment(e) for e in extra]
    if parts:
        out += ", " + ", ".join(parts)
    if rest:
        out += ": " + ", ".join(_segment(s) for s in rest.split(", "))
    return out


# ------------------------------------------------------------------ ECO ---

@dataclass(frozen=True)
class Opening:
    eco: str
    name: str  # em português (tradução automática ou curada)
    name_en: str
    moves: tuple[str, ...]  # SAN

    def to_dict(self) -> dict:
        return {"eco": self.eco, "name": self.name, "name_en": self.name_en, "moves": list(self.moves)}


def _parse_pgn(pgn: str) -> list[str]:
    return [t for t in pgn.split() if not re.fullmatch(r"\d+\.(\.\.)?", t)]


@lru_cache(maxsize=1)
def eco_openings() -> list[Opening]:
    """Todas as linhas do ECO do Lichess (vazio se os arquivos não existirem)."""
    out: list[Opening] = []
    for path in sorted(DATA_DIR.glob("*.tsv")):
        with path.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                out.append(Opening(row["eco"], translate(row["name"]), row["name"], tuple(_parse_pgn(row["pgn"]))))
    return out


@dataclass
class _Index:
    named: dict[str, Opening]  # posição → abertura que termina nela
    book: set[str]  # todas as posições de todas as linhas


@lru_cache(maxsize=1)
def _index() -> _Index:
    named: dict[str, Opening] = {}
    book: set[str] = set()
    for moves in [o.moves for o in eco_openings()] + [tuple(m) for _, _, m in _BOOK]:
        board = chess.Board()
        for san in moves:
            board.push_san(san)
            book.add(position_key(board))
    # Em duplicatas (mesma posição por ordens diferentes), vale a primeira do ECO.
    for op in eco_openings():
        board = chess.Board()
        for san in op.moves:
            board.push_san(san)
        named.setdefault(position_key(board), op)
    return _Index(named, book)


def is_book_position(board: chess.Board) -> bool:
    return position_key(board) in _index().book


def opening_at(board: chess.Board) -> Opening | None:
    """Abertura nomeada exatamente nesta posição (se houver)."""
    return _index().named.get(position_key(board))


def _curated(seq: list[str]) -> tuple[str, str] | None:
    for eco, name, line in _BOOK:
        if len(seq) <= len(line) and [_normalize(m) for m in line[: len(seq)]] == seq:
            return eco, name
    return None


def book_match(moves_san: Sequence[str]) -> tuple[str, str] | None:
    """(ECO, nome) se todas as posições de `moves_san` estão no livro.

    O nome é o da posição nomeada do ECO mais profunda ao longo da sequência
    (o mesmo para qualquer ordem de lances que chegue lá). Sem nome no ECO,
    vale o da linha curada que começa com esses lances.
    """
    seq = [_normalize(m) for m in moves_san]
    if not seq:
        return None
    board = chess.Board()
    best: Opening | None = None
    for san in seq:
        try:
            board.push_san(san)
        except ValueError:
            return None
        if not is_book_position(board):
            return None
        best = opening_at(board) or best
    if best:
        return best.eco, best.name
    return _curated(seq)


def search(query: str, limit: int = 20) -> list[Opening]:
    """Aberturas cujo nome (PT ou inglês) ou ECO contém todas as palavras."""
    words = [w for w in query.lower().split() if w]
    out = []
    for op in eco_openings():
        hay = f"{op.eco} {op.name} {op.name_en}".lower()
        if all(w in hay for w in words):
            # Primeiro as aberturas cuja família casa com a busca: "caro-kann" traz a
            # Defesa Caro-Kann antes do "Sistema Caro-Kann" da Abertura Inglesa.
            fam = f"{op.eco} {op.name.split(':')[0]} {op.name_en.split(':')[0]}".lower()
            out.append((not all(w in fam for w in words), len(op.moves), op.eco, op.name, op))
    out.sort(key=lambda t: t[:4])
    return [t[-1] for t in out[:limit]]
