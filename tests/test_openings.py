"""ECO completo do Lichess (chesscheck/openings.py)."""

import chess
import pytest

from chesscheck import openings
from chesscheck.openings import book_match, translate


def test_eco_data_loaded_and_legal():
    ops = openings.eco_openings()
    assert len(ops) > 3000
    assert all(op.eco[0] in "ABCDE" and op.moves and op.name and op.name_en for op in ops)
    # O índice repete os lances; uma linha ilegal levantaria erro aqui.
    idx = openings._index()
    assert len(idx.named) > 3000 and len(idx.book) > len(idx.named)


@pytest.mark.parametrize("en, pt", [
    ("Sicilian Defense: Najdorf Variation", "Defesa Siciliana: Variação Najdorf"),
    ("Caro-Kann Defense: Classical Variation", "Defesa Caro-Kann: Variação Clássica"),
    ("French Defense: Advance Variation", "Defesa Francesa: Variação do Avanço"),
    ("Italian Game: Two Knights Defense, Fried Liver Attack", "Jogo Italiano: Defesa dos Dois Cavalos, Ataque Fried Liver"),
    ("Ruy Lopez: Closed, Main Line", "Ruy Lopez: Fechada, Linha principal"),
    ("Queen's Pawn Game: Accelerated London System", "Jogo do Peão da Dama: Sistema London Acelerado"),
    ("Amar Opening: Paris Gambit", "Abertura Amar: Gambito Paris"),
    ("Vienna Gambit, with Max Lange Defense", "Gambito Vienense, com Max Lange Defense"),
])
def test_translate(en, pt):
    assert translate(en) == pt


def test_book_match_by_position_and_transposition():
    najdorf = ["e4", "c5", "Nf3", "d6", "d4", "cxd4", "Nxd4", "Nf6", "Nc3", "a6", "Be3"]
    eco, name = book_match(najdorf)
    assert eco == "B90" and name.startswith("Defesa Siciliana: Variação Najdorf")
    # Ordem diferente, mesma posição: a transposição continua no livro.
    a = book_match(["d4", "Nf6", "c4", "e6", "Nc3", "Bb4"])
    b = book_match(["c4", "e6", "Nc3", "Nf6", "d4", "Bb4"])
    assert a is not None and b is not None and a[1] == b[1] and "Nimzo" in a[1]
    assert book_match([]) is None and book_match(["e4", "e9"]) is None


def test_opening_at_and_search():
    board = chess.Board()
    for san in ["e4", "e5", "Nf3", "Nc6", "Bc4"]:
        board.push_san(san)
    assert openings.opening_at(board).name == "Jogo Italiano"
    res = openings.search("caro kann advance", 5)
    assert res and all("Caro-Kann" in r.name_en and "Advance" in r.name_en for r in res)
    assert len(res[0].moves) <= len(res[-1].moves)


def test_search_prefers_family_match():
    # "Caro-Kann Defensive System" da Inglesa é mais curta, mas a família vem antes.
    first = openings.search("caro-kann", 5)
    assert all(o.name.startswith("Defesa Caro-Kann") for o in first)
    assert openings.search("inglesa caro")[0].name == "Abertura Inglesa: Sistema Caro-Kann Defensivo"
