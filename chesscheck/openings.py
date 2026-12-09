"""Livro de aberturas compacto (subconjunto ECO) usado para o rótulo `Book`.

Contém as linhas de repertório citadas nas trilhas da especificação. Um lance
é "Book" quando a sequência de lances da partida até ele (inclusive) é
prefixo de alguma linha abaixo. Para cobertura completa, substitua
`BOOK_LINES` por um banco ECO completo (ex.: lichess-org/chess-openings).
"""

from __future__ import annotations

from collections.abc import Sequence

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


def book_match(moves_san: Sequence[str]) -> tuple[str, str] | None:
    """Retorna (ECO, nome) se `moves_san` for prefixo de uma linha do livro."""
    seq = [_normalize(m) for m in moves_san]
    if not seq:
        return None
    best: tuple[str, str] | None = None
    for eco, name, line in _BOOK:
        if len(seq) <= len(line) and [_normalize(m) for m in line[: len(seq)]] == seq:
            best = (eco, name)
            break
    return best
