"""Matriz curricular progressiva (Seção 2) e protocolos de treino (Seção 3)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class Book:
    title: str
    author: str


@dataclass(frozen=True)
class Track:
    id: int
    min_rating: int
    max_rating: int
    title: str
    focus: list[str]
    endgames: list[str]
    openings: list[str]
    bibliography: list[Book]
    approval_text: str
    # Métricas objetivas de aprovação (None = não aplicável).
    max_acpl: float
    max_blunders_per_game: float | None = None
    min_tactics_accuracy: float | None = None  # porcentagem
    qualitative_requirements: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


TRACKS: list[Track] = [
    Track(
        id=1,
        min_rating=800,
        max_rating=1000,
        title="Erradicação de Penduradas e Visão Tática Básica",
        focus=[
            "Aplicação rigorosa do protocolo CCAT (Cheques, Capturas, Ataques, Ameaças).",
            "Reconhecimento automático de peças desprotegidas e duplo ataque simples.",
        ],
        endgames=[
            "Mate de Rei e Rainha contra Rei",
            "Mate de Torre e Rei contra Rei",
            "Regra do quadrado em finais de peões (K+P vs K)",
        ],
        openings=[
            "Princípios gerais: centro com e4/d4 ou e5/d5, desenvolvimento de cavalos e bispos, roque rápido.",
            "Jogo Italiano (1.e4 e5 2.Nf3 Nc6 3.Bc4)",
            "Sistema London (1.d4 e 2.Bf4)",
        ],
        bibliography=[
            Book("Everyone's First Chess Workbook", "Peter Giannatos"),
            Book("Chess: 5334 Problems, Combinations & Games (Mates em 1 e 2)", "László Polgár"),
            Book("How to Beat Your Dad at Chess", "Murray Chandler"),
        ],
        approval_text="CPL médio abaixo de 75 e menos de 1,0 pendurada grave por partida em 15+10.",
        max_acpl=75,
        max_blunders_per_game=1.0,
    ),
    Track(
        id=2,
        min_rating=1000,
        max_rating=1200,
        title="Combinações Táticas e Lances Forçados",
        focus=[
            "Cravada, espeto, ataque descoberto, desvio e atração.",
            "Busca sistemática por lances forçados (CCAT).",
            "Ataques contra o rei retido no centro.",
        ],
        endgames=[
            "K+P vs K+P com oposição",
            "Defesa de peões passados",
            "Finais elementares de peões e rei ativo no centro",
        ],
        openings=[
            "Siciliana, Variante Aberta (1.e4 c5)",
            "Defesa Francesa (1.e4 e6)",
            "Gambito da Rainha Recusado (1.d4 d5 2.c4 e6)",
        ],
        bibliography=[
            Book("Winning Chess Tactics", "Yasser Seirawan"),
            Book("Logical Chess: Move by Move", "Irving Chernev"),
            Book("Silman's Complete Endgame Course (seção 1000–1200)", "Jeremy Silman"),
        ],
        approval_text="Acerto acima de 80% em mates em 2 e 3; CPL médio abaixo de 60.",
        max_acpl=60,
        min_tactics_accuracy=80,
    ),
    Track(
        id=3,
        min_rating=1200,
        max_rating=1400,
        title="Estruturas de Peões e Planejamento Posicional",
        focus=[
            "Fraquezas estruturais: peões isolados, atrasados, dobrados e cadeias.",
            "Planos de meio-jogo baseados na estrutura central e colunas abertas.",
        ],
        endgames=[
            "Finais de Torres elementares",
            "Corte do rei oponente na 6ª e 7ª fileiras",
            "Xeque por trás",
        ],
        openings=[
            "Repertório sólido. Brancas: 1.e4 (Espanhola ou Italiana) ou 1.d4 (Gambito da Rainha).",
            "Pretas: defesas principais contra 1.e4 e 1.d4.",
        ],
        bibliography=[
            Book("Simple Chess", "Michael Stean"),
            Book("Build Up Your Chess 1: Fundamentals", "Artur Yusupov"),
            Book("Chess Tactics for Champions", "Susan Polgar"),
        ],
        approval_text="Compreensão de planos de meio-jogo em análises; CPL médio abaixo de 50.",
        max_acpl=50,
        qualitative_requirements=["Compreensão demonstrada de planos de meio-jogo"],
    ),
    Track(
        id=4,
        min_rating=1400,
        max_rating=1600,
        title="Estratégia Avançada e Finais Teóricos",
        focus=[
            "Par de bispos, colunas abertas com torres.",
            "Casas fortes (outposts) para cavalos e troca correta de peças.",
        ],
        endgames=[
            "Posição de Lucena (construção de ponte)",
            "Posição de Philidor (defesa na 3ª fileira)",
        ],
        openings=[
            "Linhas secundárias do repertório pessoal e planos típicos de meio-jogo.",
        ],
        bibliography=[
            Book("How to Reassess Your Chess", "Jeremy Silman"),
            Book("100 Endgames You Must Know", "Jesus de la Villa"),
            Book("Winning Chess Strategies", "Yasser Seirawan"),
        ],
        approval_text="Resolver Lucena e Philidor sob pressão de tempo; CPL médio abaixo de 42.",
        max_acpl=42,
        qualitative_requirements=["Lucena e Philidor resolvidas sob pressão de tempo"],
    ),
    Track(
        id=5,
        min_rating=1600,
        max_rating=1800,
        title="Profilaxia, Dinamismo e Cálculo Estruturado",
        focus=[
            "Profilaxia de Nimzowitsch: bloquear planos adversários antes de atacar.",
            "Dinamismo versus estrutura estática.",
            "Sacrifícios posicionais de peão pela iniciativa.",
        ],
        endgames=[
            "Bispo vs Cavalo com peões nas duas alas",
            "Finais de torres com peões em ambos os lados",
            "Regra de Tarrasch: torres atrás de peões passados",
        ],
        openings=[
            "Repertório contra todas as respostas usuais.",
            "Estruturas derivadas (ex.: Karlsbad no Gambito da Rainha).",
        ],
        bibliography=[
            Book("My System (Meu Sistema)", "Aron Nimzowitsch"),
            Book("Secrets of Positional Chess", "Drazen Marovic"),
            Book("Mastering Chess Calculation", "Jacob Aagaard"),
        ],
        approval_text="Acerto acima de 75% em exercícios posicionais e de cálculo; CPL médio abaixo de 35.",
        max_acpl=35,
        min_tactics_accuracy=75,
    ),
    Track(
        id=6,
        min_rating=1800,
        max_rating=2000,
        title="Maestria Posicional e Finais Complexos",
        focus=[
            "Decisão sob incerteza; transição para finais ganhadores.",
            "Fraquezas de cor, iniciativa e ataque em posições assimétricas.",
        ],
        endgames=[
            "Finais complexos de Torres e Peças Menores",
            "Finais de Rainhas (xeque perpétuo e conversão)",
            "Zugzwang avançado",
        ],
        openings=[],
        bibliography=[
            Book("Grandmaster Preparation: Calculation", "Jacob Aagaard"),
            Book("Fundamental Chess Endgames", "Karsten Müller & Frank Lamprecht"),
            Book("Thinking Inside the Box", "Jacob Aagaard"),
        ],
        approval_text="Desempenho consistente contra ratings superiores; CPL médio abaixo de 28 em partidas lentas.",
        max_acpl=28,
        qualitative_requirements=["Desempenho consistente contra ratings superiores"],
    ),
]


def track_for_rating(rating: int) -> Track:
    """Trilha correspondente ao rating (limites inferiores inclusivos)."""
    if rating < TRACKS[0].min_rating:
        return TRACKS[0]
    for track in TRACKS:
        if track.min_rating <= rating < track.max_rating:
            return track
    return TRACKS[-1]


@dataclass
class ProgressReport:
    track_id: int
    passed: bool
    checks: dict[str, dict]
    pending_qualitative: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def evaluate_progress(
    track_id: int,
    acpl: float,
    blunders_per_game: float | None = None,
    tactics_accuracy: float | None = None,
) -> ProgressReport:
    """Verifica as métricas objetivas de aprovação de uma trilha.

    Métricas qualitativas (ex.: "compreensão de planos") não podem ser
    medidas automaticamente e são retornadas em `pending_qualitative`.
    """
    track = next((t for t in TRACKS if t.id == track_id), None)
    if track is None:
        raise ValueError(f"Trilha inexistente: {track_id}")

    checks: dict[str, dict] = {
        "acpl": {"value": acpl, "target": f"< {track.max_acpl}", "ok": acpl < track.max_acpl}
    }
    if track.max_blunders_per_game is not None:
        ok = blunders_per_game is not None and blunders_per_game < track.max_blunders_per_game
        checks["blunders_per_game"] = {
            "value": blunders_per_game,
            "target": f"< {track.max_blunders_per_game}",
            "ok": ok,
        }
    if track.min_tactics_accuracy is not None:
        ok = tactics_accuracy is not None and tactics_accuracy > track.min_tactics_accuracy
        checks["tactics_accuracy"] = {
            "value": tactics_accuracy,
            "target": f"> {track.min_tactics_accuracy}%",
            "ok": ok,
        }

    return ProgressReport(
        track_id=track.id,
        passed=all(c["ok"] for c in checks.values()),
        checks=checks,
        pending_qualitative=list(track.qualitative_requirements),
    )


CCAT_PROTOCOL = {
    "defensive": [
        "Qual é a intenção do adversário com o último lance dele?",
        "A casa para onde vou mover minha peça está protegida?",
        "Deixei alguma outra peça desprotegida ao mover?",
    ],
    "offensive": {
        "Cheques": "Existe algum cheque seguro contra o rei inimigo?",
        "Capturas": "O adversário pendurou alguma peça ou peão?",
        "Ataques": "É possível criar contato direto forçando recuo ou defesa?",
        "Ameaças": "É possível preparar uma ameaça tática direta para o próximo lance?",
    },
    "phase_priorities": {
        "Abertura": "Controlar o centro com peões, desenvolver cavalos e bispos, rocar e conectar torres.",
        "Meio-Jogo": "Ativar a última torre, avançar com lances defensivos/ofensivos de CCAT.",
        "Final": "Desativar ameaças, atacar peões fracos, promover peões passados e centralizar o rei.",
    },
}

DAILY_ROUTINE = [
    {"block": "Tática", "activity": "10 a 15 puzzles", "minutes": "10–15",
     "goal": "Calcular toda a sequência antes de jogar, focando em precisão."},
    {"block": "Partida", "activity": "1 partida rápida (15+10 ou 10+5)", "minutes": "20–30",
     "goal": "Aplicar o protocolo CCAT e gerenciar o tempo sem pressa."},
    {"block": "Análise", "activity": "Revisão pós-jogo (foco nas derrotas)", "minutes": "10–15",
     "goal": "Identificar o lance divisor de águas e extrair 2 a 3 lições."},
]

ANALYSIS_METHOD = [
    "Prioridade nas derrotas: analise onde os erros ocorreram.",
    "Identificação do ponto de virada: localize o lance em que a avaliação despencou.",
    "Verificação com engine: confirme o erro tático com o Stockfish.",
    "Extração de lições: liste 2 a 3 pontos de melhoria no diário.",
    "Rejogada de posições: pratique a posição a partir do erro contra o computador.",
    "Registro histórico: mantenha um diário de treino para monitorar padrões de erro.",
]
