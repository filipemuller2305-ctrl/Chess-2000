"""Lições temáticas curtas: explicação, 3 exemplos e 10 puzzles do tema.

Cada lição corresponde a um ou mais códigos da taxonomia de erros
(`taxonomy.MOTIFS` e `taxonomy.KINDS`), para que o painel de fraquezas leve
direto a ela. A lição de cravada e espeto não tem código na taxonomia e só é
aberta pela lista.

Os exemplos têm a solução completa (lances do aluno e respostas), porque o
aluno pode vê-la. Exemplos feitos à mão foram conferidos pelo Stockfish
(`scripts/verify_lessons.py`): o primeiro lance é o melhor, com folga sobre o
segundo. Os demais vêm da base de puzzles do Lichess (CC0), cujas soluções já
são únicas; o campo `source` guarda o id do puzzle.

A prática escolhe 10 puzzles do tema perto do rating tático do jogador, sem
repetir os exemplos; o conjunto fica salvo (`LessonProgress`) até o jogador
pedir outro.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime

import chess
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import LessonProgress, PuzzleAttempt, utcnow
from .exercises import load_puzzles, public_puzzle, puzzle_rating
from .quiet import THEME as QUIET_THEME

PRACTICE_SIZE = 10


@dataclass(frozen=True)
class Example:
    fen: str
    solution: tuple[str, ...]  # UCI, começando pelo lado que joga
    prompt: str  # o que procurar (antes de resolver)
    explain: str  # por que funciona (depois)
    last_move: str | None = None
    source: str | None = None  # id do puzzle do Lichess

    def to_dict(self) -> dict:
        board = chess.Board(self.fen)
        d = asdict(self)
        d["solution"] = list(self.solution)
        d["solution_san"] = _san_line(board, self.solution)
        d["user_color"] = "white" if board.turn == chess.WHITE else "black"
        return d


@dataclass(frozen=True)
class Lesson:
    id: str
    title: str
    summary: str
    body: tuple[str, ...]
    checklist: tuple[str, ...]
    examples: tuple[Example, ...]
    codes: tuple[str, ...] = ()  # códigos da taxonomia que levam a esta lição
    themes: tuple[str, ...] = ()  # temas dos puzzles da prática
    min_plies: int = 0  # prática só com soluções deste tamanho (cálculo)
    extra: dict = field(default_factory=dict)  # ex.: {"drills": True}

    def summary_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "summary": self.summary, "codes": list(self.codes)}

    def to_dict(self) -> dict:
        return {
            **self.summary_dict(),
            "body": list(self.body),
            "checklist": list(self.checklist),
            "examples": [e.to_dict() for e in self.examples],
            "themes": list(self.themes),
            **self.extra,
        }


def _san_line(board: chess.Board, ucis) -> list[str]:
    b = board.copy()
    out = []
    for u in ucis:
        m = chess.Move.from_uci(u)
        out.append(b.san(m))
        b.push(m)
    return out


LESSONS: tuple[Lesson, ...] = (
    Lesson(
        id="mate",
        title="Padrões de mate",
        summary="Corredor, mate abafado e mate árabe: reconheça o desenho e o mate sai sozinho.",
        codes=("mate",),
        body=(
            "Mate é xeque sem saída: o rei não pode fugir, ninguém captura a peça que dá xeque "
            "e não há como bloquear. Quase todos os mates de partida repetem alguns desenhos.",
            "Procure o rei com poucas casas de fuga, em geral preso pelas próprias peças: os "
            "peões na frente do roque (corredor) ou peças em volta dele (mate abafado). Depois, "
            "conte quem cobre cada casa de fuga.",
        ),
        checklist=(
            "Quais xeques eu tenho? Olhe todos, inclusive os que entregam material.",
            "Para onde o rei pode fugir depois do xeque? Quem cobre cada casa?",
            "A peça que dá xeque pode ser capturada ou o xeque bloqueado?",
        ),
        themes=("Mate em 1", "Mate em 2", "Mate em 3", "Mate em 4", "Mate em 5", "Mate no corredor",
                "Mate abafado", "Mate de Anastácia", "Mate árabe", "Mate de Boden",
                "Mate dos dois bispos", "Mate da cauda de andorinha", "Mate do gancho"),
        examples=(
            Example(
                fen="3r2k1/5ppp/8/8/8/8/5PPP/3RR1K1 w - - 0 1",
                solution=("d1d8",),
                prompt="Brancas jogam e dão mate. Olhe a última fileira das pretas.",
                explain="Rxd8# é o mate do corredor: os peões f7, g7 e h7 prendem o próprio rei. "
                        "A torre de e1 não participa, mas sem ela também seria mate. Um lance de "
                        "peão (h6, por exemplo) daria ao rei uma casa de fuga.",
            ),
            Example(
                fen="4r2k/6pp/7N/8/2Q5/8/5PPP/6K1 w - - 0 1",
                solution=("c4g8", "e8g8", "h6f7"),
                prompt="Brancas dão mate em 2. O rei preto está no canto, cercado pelos próprios peões.",
                explain="É o mate abafado (mate de Philidor). Qg8+! entrega a dama: o rei não pode "
                        "capturá-la (o cavalo de h6 a protege), então a torre captura e tampa a "
                        "última casa de fuga. Nf7# dá mate com o rei cercado pelas próprias peças. "
                        "Na partida, essa posição costuma surgir depois de Nf7+ Kg8 Nh6+ Kh8.",
            ),
            Example(
                fen="7k/1R6/5N2/8/8/8/6PP/6K1 w - - 0 1",
                solution=("b7h7",),
                prompt="Brancas dão mate em 1 com torre e cavalo.",
                explain="Rh7# é o mate árabe: a torre dá xeque ao lado do rei, o cavalo de f6 a "
                        "protege e ainda cobre g8. Rb8+ não serve: o rei foge para g7.",
            ),
        ),
    ),
    Lesson(
        id="hanging",
        title="Peças penduradas",
        summary="Conte atacantes e defensores antes de cada lance, seu e do adversário.",
        codes=("hanging_piece", "capture"),
        body=(
            "Uma peça está pendurada quando é atacada e não tem defesa suficiente. É o erro mais "
            "comum até 1600: ou deixamos a nossa, ou não vemos a do adversário.",
            "Contar resolve: se uma peça é atacada mais vezes do que é defendida, ela cai. Na "
            "troca, compare também os valores: capturar uma torre defendida com um cavalo "
            "ainda ganha material.",
        ),
        checklist=(
            "O último lance do adversário deixou alguma peça sem defesa?",
            "Cada peça minha atacada está defendida pelo menos tantas vezes quanto é atacada?",
            "Depois do meu lance, o que fica desprotegido?",
        ),
        themes=("Peça pendurada",),
        examples=(
            Example(
                fen="r3k2r/ppp2ppp/2n5/3q4/3P4/2N5/PPP2PPP/R2QK2R w KQkq - 0 1",
                solution=("c3d5",),
                prompt="Brancas jogam. Alguma peça preta está sem defesa?",
                explain="A dama preta em d5 é atacada pelo cavalo de c3 e nenhuma peça preta a "
                        "defende. Nxd5 ganha a dama. Antes de procurar planos, olhe o que o "
                        "adversário deixou solto.",
            ),
            Example(
                fen="4r1k1/5ppp/8/4n3/8/8/4R1PP/4R1K1 w - - 0 1",
                solution=("e2e5",),
                prompt="Brancas jogam. Conte quantas vezes o cavalo de e5 é atacado e defendido.",
                explain="O cavalo é atacado duas vezes (as torres dobradas na coluna e) e "
                        "defendido uma (a torre de e8). Rxe5 ganha a peça: se Rxe5, a torre de e1 "
                        "recaptura. Dois atacantes contra um defensor.",
            ),
            Example(
                fen="8/1p6/p1k5/2p5/3p4/1P1K2r1/P1PR3r/4B3 w - - 6 42",
                last_move="g2g3",
                solution=("e1g3", "h2d2", "d3d2"),
                prompt="Brancas jogam. O último lance preto deixou algo para trás.",
                explain="A torre preta foi para g3 sem defesa e o bispo de e1 a captura. Rxd2+ "
                        "Kxd2 só troca a outra torre: as brancas ficam com uma peça a mais.",
                source="L4rQ7F",
            ),
        ),
    ),
    Lesson(
        id="fork",
        title="Garfo (duplo ataque)",
        summary="Uma peça ataca duas ao mesmo tempo: o adversário só salva uma.",
        codes=("fork",),
        body=(
            "No garfo, uma peça ataca dois alvos de uma vez. O adversário só tem um lance e "
            "perde o outro alvo. O garfo mais forte vem com xeque, porque o rei tem de sair "
            "primeiro.",
            "Cavalos são os grandes garfeadores, porque atacam em todas as direções e não podem "
            "ser bloqueados. Damas e bispos garfam em linha, e até peões garfam duas peças "
            "lado a lado.",
        ),
        checklist=(
            "Quais peças do adversário estão soltas ou no mesmo alcance de uma das minhas?",
            "Existe uma casa de onde uma peça minha ataca o rei e mais alguma coisa?",
            "As peças do adversário estão na mesma cor, fileira ou a um salto de cavalo uma da outra?",
        ),
        themes=("Garfo (duplo ataque)",),
        examples=(
            Example(
                fen="r3k3/ppp5/8/1N6/8/8/5PPP/6K1 w - - 0 1",
                solution=("b5c7", "e8d8", "c7a8"),
                prompt="Brancas jogam. O rei e a torre pretos estão a um salto de cavalo de uma mesma casa.",
                explain="Nxc7+ ataca o rei em e8 e a torre em a8 de uma vez. O rei tem de sair e "
                        "o cavalo captura a torre. Garfo com xeque não dá tempo de defesa.",
            ),
            Example(
                fen="6k1/4rpp1/pQp4p/Pq1p4/8/2P4P/1P3PP1/R5K1 w - - 3 29",
                last_move="e2b5",
                solution=("b6d8", "g8h7", "d8e7"),
                prompt="Brancas jogam. A torre de e7 está solta.",
                explain="Qd8+ dá xeque e, da mesma casa, ataca a torre de e7 pela diagonal. "
                        "Depois de Kh7, Qxe7 ganha a torre. A dama garfa em linha reta e em diagonal.",
                source="L6lW1M",
            ),
            Example(
                fen="3r1bk1/7p/pR3Bp1/8/P3p3/1P1b4/6PP/3R2K1 b - - 4 31",
                last_move="d4f6",
                solution=("f8c5", "g1h1", "c5b6", "f6d8", "b6d8"),
                prompt="Pretas jogam. O rei branco e a torre de b6 estão na mesma diagonal.",
                explain="Bc5+ dá xeque em g1 e ataca a torre de b6. Depois de Kh1, Bxb6. As "
                        "brancas recuperam uma torre com Bxd8, mas Bxd8 deixa as pretas com uma "
                        "peça a mais.",
                source="LNjant",
            ),
        ),
    ),
    Lesson(
        id="discovered",
        title="Ataque descoberto e xeque duplo",
        summary="Uma peça sai da frente e revela o ataque de outra: duas ameaças num lance só.",
        codes=("discovered_attack",),
        body=(
            "No ataque descoberto, uma peça sai da linha de outra (torre, bispo ou dama) e revela "
            "o ataque escondido atrás dela. A peça que se move ganha um lance livre para criar a "
            "segunda ameaça.",
            "Se as duas peças dão xeque ao mesmo tempo, é xeque duplo: o único lance possível é "
            "mover o rei, porque não dá para capturar ou bloquear dois atacantes.",
        ),
        checklist=(
            "Alguma peça minha está na frente de uma torre, bispo ou dama apontando para o rei ou a dama adversária?",
            "Para onde essa peça pode ir criando uma segunda ameaça?",
            "Se for xeque descoberto, a peça que sai pode atacar qualquer coisa, até algo defendido.",
        ),
        themes=("Ataque descoberto", "Xeque duplo"),
        examples=(
            Example(
                fen="4k3/8/8/2P5/q3N3/8/8/4R1K1 w - - 0 1",
                solution=("e4c3", "e8d8", "c3a4"),
                prompt="Brancas jogam. O cavalo está na frente da torre de e1, que aponta para o rei.",
                explain="Nc3+ é xeque descoberto da torre e, ao mesmo tempo, o cavalo ataca a dama "
                        "em a4. As pretas têm de cuidar do rei e perdem a dama.",
            ),
            Example(
                fen="3qkb2/3p1p2/5P2/8/4N3/8/8/4R1K1 w - - 0 1",
                solution=("e4d6",),
                prompt="Brancas dão mate em 1. O rei preto não tem casas livres.",
                explain="Nd6# é xeque duplo: o cavalo dá xeque e revela o xeque da torre. Contra "
                        "dois xeques, só o rei pode se mover, e d8, f8, d7, f7 e e7 estão ocupadas "
                        "ou atacadas.",
            ),
            Example(
                fen="6k1/3q1ppr/8/8/8/3B4/8/3R2K1 w - - 0 1",
                solution=("d3h7", "g8h7", "d1d7"),
                prompt="Brancas jogam. O bispo de d3 está na frente da torre de d1, que aponta para a dama.",
                explain="Bxh7+ captura a torre com xeque e revela a torre de d1 contra a dama de "
                        "d7. Depois de Kxh7, Rxd7: as brancas trocam o bispo por torre e dama.",
            ),
        ),
    ),
    Lesson(
        id="pin",
        title="Cravada e espeto",
        summary="Peças alinhadas com o rei ou a dama viram alvos de torres, bispos e damas.",
        body=(
            "Na cravada, uma peça não pode (ou não deve) sair da frente de outra mais valiosa. "
            "Se atrás está o rei, a cravada é absoluta: mover a peça seria ilegal. Uma peça "
            "cravada não defende nada e é um ótimo alvo: ataque-a de novo.",
            "O espeto é o contrário: a peça valiosa está na frente. Ela é atacada, sai, e a "
            "peça de trás cai.",
        ),
        checklist=(
            "Rei e dama adversários estão na mesma linha, coluna ou diagonal que outra peça?",
            "Alguma peça adversária está cravada? Posso atacá-la mais uma vez?",
            "As minhas peças valiosas estão alinhadas com algo que pode ser atacado?",
        ),
        themes=("Cravada", "Espeto", "Raio X"),
        examples=(
            Example(
                fen="5bk1/5p2/4p1p1/1p5p/1P3Q2/3q3P/1R3PPK/8 b - - 11 44",
                last_move="b1b2",
                solution=("f8d6", "f4d6", "d3d6"),
                prompt="Pretas jogam. A dama branca e o rei estão na mesma diagonal.",
                explain="Bd6 crava a dama de f4 no rei de h2: ela não pode sair da diagonal. "
                        "Qxd6 Qxd6 é forçado, e as pretas ganham dama por bispo.",
                source="LOCrHV",
            ),
            Example(
                fen="4q1k1/1Q3pp1/2p4p/3p4/1P6/1r4P1/5P1P/R5K1 w - - 2 31",
                last_move="c3b3",
                solution=("a1a8", "e8a8", "b7a8"),
                prompt="Brancas jogam. A dama preta e o rei estão na oitava fileira.",
                explain="Ra8 crava a dama de e8 no rei de g8. A torre está protegida pela dama de "
                        "b7, então Qxa8 Qxa8+ deixa as brancas com dama contra torre.",
                source="L4msxG",
            ),
            Example(
                fen="8/8/4k2q/8/8/8/8/R5K1 w - - 0 1",
                solution=("a1a6", "e6e5", "a6h6"),
                prompt="Brancas jogam. Rei e dama pretos estão na mesma fileira.",
                explain="Ra6+ é um espeto: o rei, na frente, tem de sair da sexta fileira, e a "
                        "torre captura a dama que estava atrás dele.",
            ),
        ),
    ),
    Lesson(
        id="promotion",
        title="Promoção",
        summary="Um peão passado perto da coroação vale uma peça; abra caminho para ele.",
        codes=("promotion",),
        body=(
            "Um peão na sétima fileira ameaça virar dama. Muitas táticas servem para isso: "
            "desviar ou capturar a peça que vigia a casa de promoção, ou promover com xeque "
            "para não dar tempo ao adversário.",
            "Com vários peões contra vários, uma ruptura pode criar um passado que nenhum rei "
            "alcança. Conte os lances: quem chega primeiro?",
        ),
        checklist=(
            "Quem vigia a casa de promoção? Dá para desviar ou capturar essa peça?",
            "Posso promover com xeque, ou com ganho de tempo?",
            "O rei adversário entra no quadrado do peão?",
        ),
        themes=("Promoção", "Subpromoção", "Peão avançado"),
        examples=(
            Example(
                fen="R7/P4k2/8/8/8/6K1/r7/8 w - - 0 1",
                solution=("a8h8",),
                prompt="Brancas jogam. A torre de a8 está na frente do próprio peão.",
                explain="Rh8! libera a casa a8. Se Rxa7, Rh7+ é um espeto e ganha a torre. Se as "
                        "pretas deixam, a8=Q, e depois de Rxa8 Rxa8 as brancas ficam com torre "
                        "contra nada.",
            ),
            Example(
                fen="8/ppp5/8/PPP5/5k2/8/8/7K w - - 0 1",
                solution=("b5b6", "a7b6", "c5c6", "b7c6", "a5a6"),
                prompt="Brancas jogam. Três peões contra três; o rei preto ameaça comê-los.",
                explain="b6! é a ruptura clássica. Depois de axb6, c6! e, depois de bxc6, a6: o "
                        "peão de a corre sozinho e promove antes do rei preto chegar. (Se cxb6, "
                        "a6! e o peão de c promove.) Qualquer lance de espera perde: o rei preto "
                        "chega aos peões brancos.",
            ),
            Example(
                fen="4k3/5N2/3PP1p1/8/4npr1/8/8/5K2 w - - 0 60",
                last_move="f5f4",
                solution=("d6d7", "e8e7", "d7d8q"),
                prompt="Brancas jogam. Os peões de d6 e e6 estão perto da coroação.",
                explain="d7+ dá xeque com o peão e o rei não pode capturá-lo (e6 o protege). "
                        "Depois de Ke7, d8=Q+ promove com xeque, e o cavalo de f7 protege a nova dama.",
                source="L3cU9L",
            ),
        ),
    ),
    Lesson(
        id="combination",
        title="Combinações: desvio, atração e eliminação do defensor",
        summary="Quando a tática não sai direto, force uma peça adversária a sair do lugar.",
        codes=("material", "tactical_offensive"),
        body=(
            "Muitas táticas ficam a um lance de funcionar porque uma peça adversária defende "
            "tudo. A combinação resolve isso: um xeque ou uma entrega força essa peça a sair "
            "(desvio), a ir para uma casa ruim (atração) ou simplesmente a sumir (eliminação do "
            "defensor).",
            "Para achar, pergunte: qual peça do adversário está segurando a posição? E o que "
            "acontece se ela não estiver lá?",
        ),
        checklist=(
            "Que tática eu teria se uma certa peça adversária não existisse?",
            "Tenho um xeque, uma captura ou uma entrega que obrigue essa peça a se mover?",
            "Depois da troca, o que ficou sem defesa?",
        ),
        themes=("Desvio", "Atração", "Eliminação do defensor", "Interferência", "Liberação de casa",
                "Sacrifício", "Combinação"),
        examples=(
            Example(
                fen="6k1/p1N3pp/5pb1/2P5/2P5/7P/PB3PP1/3rNK2 b - - 2 29",
                last_move="g1f1",
                solution=("g6d3", "f1g1", "d1e1"),
                prompt="Pretas jogam. O cavalo de e1 só está defendido pelo rei.",
                explain="Bd3+ tira o rei de f1. O cavalo não pode capturar o bispo, porque está "
                        "cravado pela torre de d1. Depois de Kg1, Rxe1+ ganha a peça: o defensor "
                        "foi desviado com xeque.",
                source="LBYj78",
            ),
            Example(
                fen="2r2k2/2P1R2p/6p1/3r4/p7/6P1/8/4R2K w - - 2 43",
                last_move="g8f8",
                solution=("e7e8", "c8e8", "e1e8", "f8e8", "c7c8q"),
                prompt="Brancas jogam. O peão de c7 só não promove porque a torre de c8 vigia a casa.",
                explain="Re8+! atrai a torre de c8 para e8. Depois de Rxe8 Rxe8+ Kxe8, a casa c8 "
                        "ficou livre e c8=Q+ promove com xeque.",
                source="LUV4zu",
            ),
            Example(
                fen="r4rk1/pp1qbppp/4pn2/1Q1p2B1/8/7P/PPPN1PP1/R3R1K1 w - - 1 14",
                last_move="d8d7",
                solution=("b5d7", "f6d7", "g5e7"),
                prompt="Brancas jogam. Quem defende o bispo de e7?",
                explain="O bispo de e7 é defendido pela dama de d7, e o cavalo de f6 bloqueia o "
                        "bispo de g5. Qxd7 elimina a dama, e o cavalo que recaptura em d7 abre a "
                        "diagonal: Bxe7 ganha o bispo.",
                source="LtRgI9",
            ),
        ),
    ),
    Lesson(
        id="defense",
        title="Defesa: veja a ameaça antes de jogar",
        summary="Antes de cada lance, pergunte o que o adversário quer. Defenda ganhando tempo.",
        codes=("tactical_defensive",),
        body=(
            "Metade das táticas perdidas não são nossas: são do adversário, que fez uma ameaça "
            "que não vimos. O hábito que resolve é perguntar, a cada lance dele, o que ele "
            "ameaça agora.",
            "A melhor defesa costuma ser ativa: bloquear um xeque atacando a peça que deu o "
            "xeque, ou defender com uma peça que já cria uma ameaça própria.",
        ),
        checklist=(
            "O que o último lance do adversário ameaça? Xeques, capturas, mate?",
            "Se estou em xeque: fugir, capturar ou bloquear. Qual das três ganha tempo?",
            "Depois da minha defesa, quais xeques ele ainda tem?",
        ),
        themes=("Lance defensivo",),
        examples=(
            Example(
                fen="2kr3r/1pp2Rpp/p7/3P4/8/4Q3/PP3RPP/1q5K w - - 2 26",
                last_move="c2b1",
                solution=("f2f1", "b1f1", "f7f1"),
                prompt="Brancas jogam. A dama preta deu xeque na primeira fileira.",
                explain="Rf1 bloqueia o xeque com uma peça defendida pela torre de f7. Se Qxf1+, "
                        "Rxf1 e as brancas ganham dama por torre. Bloquear com a dama (Qg1) só "
                        "trocaria as damas.",
                source="L8X5S7",
            ),
            Example(
                fen="r3k2r/pp1b2pp/4p3/3p2PQ/2p1qP1P/2P1P2B/PP6/R3K2R b KQkq - 4 18",
                last_move="d1h5",
                solution=("g7g6", "h5e2", "e4h1"),
                prompt="Pretas jogam. A dama branca deu xeque em h5.",
                explain="g6 bloqueia o xeque e ataca a dama. Ela tem de sair, e a dama preta em e4 "
                        "captura a torre de h1 com xeque (Qxh1+). A defesa ganhou um tempo.",
                source="L8LfJ7",
            ),
            Example(
                fen="6k1/5p2/p4rp1/5q1p/1pP1RP1P/1P4P1/P2Q3K/8 b - - 0 40",
                last_move="g2g3",
                solution=("f5e4", "d2d8", "g8g7"),
                prompt="Pretas jogam. A torre de e4 está solta, mas confira os xeques das brancas.",
                explain="Qxe4 ganha a torre. As brancas respondem com Qd8+, e Kg7 resolve: o rei "
                        "fica seguro atrás dos peões e não há mais xeques perigosos. Capturar é "
                        "bom quando você já conferiu a resposta.",
                source="L2y7o9",
            ),
        ),
    ),
    Lesson(
        id="quiet",
        title="O lance tranquilo",
        summary="Nem toda posição tem tática. Às vezes o melhor lance não dá xeque nem captura.",
        codes=("positional",),
        body=(
            "Depois de treinar táticas, é comum querer forçar tudo. Mas muitas vezes o lance "
            "mais forte é tranquilo: trazer mais uma peça, melhorar o rei, cravar e esperar.",
            "Um lance tranquilo bom cria uma ameaça que o adversário não consegue parar, ou "
            "deixa o adversário sem bons lances (zugzwang). Se nenhum lance forçado funciona, "
            "melhore a pior peça.",
        ),
        checklist=(
            "Os lances forçados (xeques, capturas, ameaças) funcionam mesmo? Se não, não force.",
            "Qual peça minha está pior? Para onde ela iria?",
            "Existe um lance que aumenta a pressão sobre um alvo já atacado?",
        ),
        themes=("Lance tranquilo", QUIET_THEME),
        examples=(
            Example(
                fen="3k3r/p2nbppp/1p6/3R4/8/8/PP4PP/2K4R w - - 1 19",
                last_move="f8e7",
                solution=("h1d1", "d8c8", "d5d7"),
                prompt="Brancas jogam. O cavalo de d7 está cravado no rei pela torre de d5.",
                explain="Rhd1 é tranquilo, mas decisivo: a segunda torre ataca o cavalo cravado, "
                        "que só é defendido pelo rei. Depois de Kc8, Rxd7 ganha a peça.",
                source="LBPf1h",
            ),
            Example(
                fen="8/kb3Q2/pp6/2pn4/8/2qP3K/2P3RP/8 w - - 0 40",
                last_move="a1c3",
                solution=("g2g7", "c3g7", "f7g7"),
                prompt="Brancas jogam. O bispo de b7 está cravado no rei de a7 pela dama.",
                explain="Rg7 coloca a torre atrás da dama na sétima fileira e ameaça o bispo "
                        "cravado. A dama preta captura a torre, mas Qxg7 a recaptura: as brancas "
                        "ganham dama por torre.",
                source="LNYrhc",
            ),
            Example(
                fen="8/8/2p5/2k4p/p1P2p1P/P1P2P2/3K4/8 b - - 1 32",
                last_move="d3d2",
                solution=("c5c4", "d2c2", "c6c5", "c2b2", "c4d3"),
                prompt="Pretas jogam. Final de peões: o rei é a peça mais forte.",
                explain="Kxc4 ganha o peão. Depois de Kc2, c5! é o lance tranquilo que mantém a "
                        "oposição, e após Kb2 o rei preto invade por d3 e come os peões da ala do rei.",
                source="LG0JrG",
            ),
        ),
    ),
    Lesson(
        id="conversion",
        title="Converter a vantagem",
        summary="Com material a mais, troque peças, corte o contrajogo e vá para o final.",
        codes=("conversion",),
        body=(
            "Estar ganhando não é ter ganho. A vantagem escapa quando o lado melhor deixa o "
            "adversário criar contrajogo: xeques perpétuos, ataques ao rei, peões passados.",
            "A receita: trocar peças (não peões) quando se está à frente, porque cada troca "
            "deixa a vantagem relativa maior; e conhecer os finais de peões, onde um peão "
            "passado afastado ou um rei ativo decidem.",
        ),
        checklist=(
            "Estou à frente? Então posso trocar peças. Atrás? Evite trocas.",
            "Qual é o contrajogo do adversário? Corte-o antes de avançar.",
            "Se eu trocar tudo, o final de peões é ganho? Conte os lances.",
        ),
        themes=("Final de peões", "Final de torres", "Final de bispos", "Final de cavalos"),
        extra={"drills": True},
        examples=(
            Example(
                fen="8/5p2/5r1p/4kp2/PK2pRP1/8/5P1P/8 w - - 1 35",
                last_move="d5e5",
                solution=("f4f5", "f6f5", "g4f5"),
                prompt="Brancas jogam. Há uma troca que leva a um final ganho.",
                explain="Rxf5+ ganha um peão com xeque e força a troca de torres: Rxf5 gxf5. No "
                        "final de peões, o peão passado da coluna a está longe do rei preto e decide.",
                source="LuaPCN",
            ),
            Example(
                fen="5R2/8/1p2r1k1/p5p1/P1P3Pp/1P3K2/8/8 b - - 3 46",
                last_move="f5f8",
                solution=("e6f6", "f8f6", "g6f6"),
                prompt="Pretas jogam. Procure a troca de torres.",
                explain="Rf6+ oferece a troca, que as brancas não podem recusar sem perder "
                        "material. Depois de Rxf6+ Kxf6, o peão passado de h4, protegido por g5, "
                        "prende o rei branco e o rei preto entra pela ala da dama.",
                source="LhNXQz",
            ),
            Example(
                fen="8/8/4p3/1p2p2k/p1p1P1pP/P1P5/1P3K2/8 w - - 2 31",
                last_move="g6h5",
                solution=("f2g3", "h5h6", "g3g4"),
                prompt="Brancas jogam. Final de peões com os reis perto do peão de g4.",
                explain="Kg3 ataca o peão de g4. As pretas estão em zugzwang: todo lance piora a "
                        "posição (o rei sai e larga o peão, ou b4 perde outro peão). Depois de "
                        "Kh6, Kxg4 e o rei branco fica ativo.",
                source="LCHOrO",
            ),
        ),
    ),
    Lesson(
        id="calculation",
        title="Cálculo de linhas longas",
        summary="Visualize a linha inteira antes de jogar: lances forçados primeiro.",
        codes=("calculation",),
        min_plies=5,
        body=(
            "Erros de cálculo acontecem quando a primeira jogada é boa mas a linha quebra três "
            "ou quatro lances depois. O antídoto é calcular só lances forçantes (xeques, "
            "capturas, ameaças) até o fim, e conferir a posição final.",
            "Calcule as respostas do adversário com o mesmo cuidado que os seus lances: depois "
            "de cada lance seu, ele tem algum xeque ou captura?",
        ),
        checklist=(
            "Liste xeques, capturas e ameaças, nessa ordem.",
            "Para cada resposta forçada, continue até a posição se acalmar.",
            "Na posição final, conte o material e confira os xeques do adversário.",
        ),
        examples=(
            Example(
                fen="6k1/pp2rppp/8/2Qp4/P3r3/5R2/1q3PPP/4R1K1 w - - 0 26",
                last_move="e5e4",
                solution=("c5c8", "e7e8", "c8e8", "e4e8", "e1e8"),
                prompt="Brancas dão mate em 3. As duas torres pretas estão na coluna e.",
                explain="Qc8+ obriga Re8. Qxe8+! entrega a dama: Rxe8 abre a coluna e, e Rxe8# "
                        "dá mate no corredor. Foram três lances forçados até o fim.",
                source="L7fP7D",
            ),
            Example(
                fen="2r2rk1/p4q1p/b1nNR1p1/P2Q4/1P6/2P5/5PPP/R5K1 b - - 2 25",
                last_move="b5d6",
                solution=("f7f2", "g1h1", "f2f1", "a1f1", "f8f1"),
                prompt="Pretas dão mate em 3. Dama e torre na coluna f.",
                explain="Qxf2+ Kh1 e Qf1+! entrega a dama: Rxf1 tira a torre de a1 da defesa da "
                        "primeira fileira e Rxf1# é mate no corredor.",
                source="LIXqrY",
            ),
            Example(
                fen="5rk1/1Q6/2p3Bp/3r4/8/2b4P/6P1/5R1K b - - 0 33",
                last_move="b1f1",
                solution=("f8f1", "h1h2", "c3e5", "g2g3", "d5d2"),
                prompt="Pretas dão mate em 3. O rei branco está no canto.",
                explain="Rxf1+ Kh2 e Be5+ força g3, que tampa a última casa de fuga. Rd2# fecha "
                        "a segunda fileira: g1 e h1 estão cobertas pela torre de f1.",
                source="LdDjhT",
            ),
        ),
    ),
)

BY_ID = {lesson.id: lesson for lesson in LESSONS}
# Código da taxonomia -> lição.
BY_CODE = {code: lesson.id for lesson in LESSONS for code in lesson.codes}
EXAMPLE_PUZZLES = {e.source for lesson in LESSONS for e in lesson.examples if e.source}


def lesson_for(code: str | None) -> str | None:
    return BY_CODE.get(code or "")


def _matches(lesson: Lesson, p: dict) -> bool:
    if p["id"] in EXAMPLE_PUZZLES:
        return False
    if lesson.min_plies and len(p["solution"]) < lesson.min_plies:
        return False
    return not lesson.themes or bool(set(lesson.themes) & set(p["themes"]))


def practice_pool(lesson: Lesson) -> list[dict]:
    return [p for p in load_puzzles() if _matches(lesson, p)]


def pick_practice(
    lesson: Lesson, rating: float, attempted: set[str], n: int = PRACTICE_SIZE, avoid: set[str] | None = None
) -> list[str]:
    """Os `n` puzzles do tema mais perto do rating, primeiro os não tentados.

    `avoid` (o conjunto anterior) vai para o fim da fila, logo antes dos já
    tentados. Em ordem crescente de rating; empates pelo id, para a escolha ser
    estável.
    """
    avoid = avoid or set()
    pool = practice_pool(lesson)
    pool.sort(key=lambda p: (p["id"] in attempted, p["id"] in avoid, abs(puzzle_rating(p) - rating), p["id"]))
    chosen = pool[:n]
    chosen.sort(key=lambda p: (puzzle_rating(p), p["id"]))
    return [p["id"] for p in chosen]


def _attempts(s: Session, user_id: int, ids: list[str]) -> dict[str, bool]:
    rows = s.execute(
        select(PuzzleAttempt.puzzle_id, PuzzleAttempt.win)
        .where(PuzzleAttempt.user_id == user_id, PuzzleAttempt.puzzle_id.in_(ids))
    ).all()
    return {pid: win for pid, win in rows}


def _progress_dict(row: LessonProgress | None, attempts: dict[str, bool]) -> dict | None:
    if row is None:
        return None
    ids = row.puzzle_ids or []
    return {
        "total": len(ids),
        "done": sum(1 for i in ids if i in attempts),
        "wins": sum(1 for i in ids if attempts.get(i)),
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        "started_at": row.started_at.isoformat(),
    }


def _refresh_completion(row: LessonProgress, attempts: dict[str, bool], now: datetime) -> None:
    ids = row.puzzle_ids or []
    if ids and row.completed_at is None and all(i in attempts for i in ids):
        row.completed_at = now


def overview(s: Session, user_id: int, recommended: list[str] | None = None) -> list[dict]:
    rows = {r.lesson_id: r for r in s.scalars(select(LessonProgress).where(LessonProgress.user_id == user_id))}
    all_ids = [i for r in rows.values() for i in (r.puzzle_ids or [])]
    attempts = _attempts(s, user_id, all_ids) if all_ids else {}
    now = utcnow()
    out = []
    for lesson in LESSONS:
        row = rows.get(lesson.id)
        if row is not None:
            _refresh_completion(row, attempts, now)
        out.append({
            **lesson.summary_dict(),
            "progress": _progress_dict(row, attempts),
            "recommended": lesson.id in (recommended or []),
        })
    s.commit()
    return out


def _player_rating(s: Session, user_id: int) -> float:
    from .puzzle_rating import get_rating  # import tardio: evita ciclo

    return float(get_rating(s, user_id)["rating"])


def detail(s: Session, user_id: int, lesson_id: str, new_set: bool = False, now: datetime | None = None) -> dict:
    """Lição completa com o conjunto de prática (criado na primeira visita)."""
    lesson = BY_ID[lesson_id]
    now = now or utcnow()
    row = s.get(LessonProgress, (user_id, lesson_id))
    if row is None or new_set:
        done = set(s.scalars(select(PuzzleAttempt.puzzle_id).where(PuzzleAttempt.user_id == user_id)))
        previous = set(row.puzzle_ids or []) if row is not None else set()
        ids = pick_practice(lesson, _player_rating(s, user_id), done, avoid=previous)
        if row is None:
            row = LessonProgress(user_id=user_id, lesson_id=lesson_id, started_at=now)
            s.add(row)
        row.puzzle_ids = ids
        row.started_at = now
        row.completed_at = None
    ids = list(row.puzzle_ids or [])
    attempts = _attempts(s, user_id, ids)
    _refresh_completion(row, attempts, now)
    s.commit()
    by_id = {p["id"]: p for p in load_puzzles()}
    puzzles = []
    for i in ids:
        if i not in by_id:  # puzzle removido da base: some da prática
            continue
        p = public_puzzle(by_id[i])
        p["attempt"] = None if i not in attempts else ("win" if attempts[i] else "loss")
        puzzles.append(p)
    return {**lesson.to_dict(), "progress": _progress_dict(row, attempts), "puzzles": puzzles}
