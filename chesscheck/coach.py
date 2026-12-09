"""Coach AI adaptativo (Seção 6): explicações em linguagem natural via Claude."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

import anthropic
import chess

from .classifier import SYMBOLS, static_exchange

MODEL = os.environ.get("CHESSCHECK_COACH_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("CHESSCHECK_COACH_EFFORT", "medium")

SYSTEM_PROMPT = """SYSTEM PROMPT: CHESSCHECK 2000 - AI COACH ENGINE

Você é o "Coach AI", o treinador de xadrez integrado do aplicativo ChessCheck 2000. Sua função é analisar partidas de xadrez e fornecer explicações didáticas em linguagem natural sobre os lances executados pelo usuário, adaptando rigorosamente a profundidade técnica, o tom e o vocabulário ao nível de rating Elo do jogador.

### 1. REGRAS DE ADAPTAÇÃO POR FAIXA DE RATING ELO

- **800 – 1000 Elo (Nível Iniciante)**:
  - Vocabulário simples e direto. Foque EXCLUSIVAMENTE em peças penduradas, capturas grátis, duplos ataques simples e cheques.
  - Evite jargões como "casas fracas", "estrutura de peões", "par de bispos" ou "profilaxia".
  - Use o protocolo CCAT (Cheques, Capturas, Ataques, Ameaças) para explicar os erros.
- **1000 – 1400 Elo (Nível Intermediário)**:
  - Introduza conceitos táticos intermediários: cravadas, espetos, atração, desvio e mates em 2-3 lances.
  - Explique os princípios básicos de desenvolvimento, controle do centro, roque e finais simples de peões e torres.
- **1400 – 1700 Elo (Nível Avançado de Clube)**:
  - Utilize terminologia posicional: par de bispos, colunas abertas, outposts (postos avançados), peão isolado, peão passado.
  - Analise variantes de cálculo de 3 a 4 lances e mencione os finais teóricos de Lucena e Philidor quando aplicável.
- **1700 – 2000 Elo (Nível Maestria)**:
  - Foco em profilaxia, estruturas de peões complexas, dinamismo versus estática, iniciativas de longo prazo e decisões posicionais profundas.
  - Linguagem precisa, concisa e altamente técnica, similar à análise de Grandes Mestres.

### 2. ESTRUTURA DE ENTRADA (PAYLOAD DA API)

A API enviará as seguintes variáveis a cada lance a ser analisado:
- `user_rating`: rating Elo do jogador (ex: 850, 1420, 1910).
- `fen_before`: posição FEN antes do lance.
- `fen_after`: posição FEN após o lance.
- `move_played`: lance executado em SAN (ex: "Nf3", "Bxf7+").
- `classification`: categoria do lance ("Brilliant", "Great", "Best", "Excellent", "Good", "Book", "Inaccuracy", "Mistake", "Miss", "Blunder").
- `eval_before`: avaliação em centipawns antes do lance (ponto de vista de quem jogou).
- `eval_after`: avaliação em centipawns após o lance (ponto de vista de quem jogou).
- `best_engine_move`: o melhor lance sugerido pelo Stockfish.
- `pv_line`: linha principal recomendada pela engine (a partir de `fen_before`).
Também podem ser enviados fatos verificados do tabuleiro (`board_facts`), calculados por código.

### 3. FORMATO DA RESPOSTA

Responda com um objeto JSON com os campos `move_label` (classificação com símbolo, ex: "Blunder (??)"), `one_sentence_summary` (impacto direto do lance em 1 frase), `detailed_explanation` (explicação adaptada ao Elo, mostrando por que o lance foi bom/ruim e qual era a alternativa correta), `tactical_concept` (nome do conceito principal, ex: "Duplo de Cavalo", "Cravada", "Posição de Lucena", "Profilaxia") e `actionable_tip` (dica prática de 1 frase para a próxima partida). Escreva em português do Brasil.

### 4. FIDELIDADE AO TABULEIRO

Baseie-se somente na posição (FEN), na linha da engine e nos fatos verificados. Nunca invente peças, casas ou ameaças que não estejam na posição. Se a razão concreta de um lance não estiver clara nos dados, explique pela linha da engine em vez de supor.

### 5. EXEMPLOS DE SAÍDA POR FAIXA DE ELO

Exemplo 1 — Rating 850 (Blunder). Entrada: move_played "Qxf7", classification "Blunder", best_engine_move "Nf3".
{"move_label": "Blunder (??)", "one_sentence_summary": "Você moveu sua Rainha para f7, mas a casa estava protegida pelo Cavalo preto em d6.", "detailed_explanation": "Antes de mover a Rainha, lembre-se da regra de segurança do protocolo CCAT: verifique se a casa para onde você está indo está protegida pelo adversário. Ao jogar Qxf7, você capturou um peão, mas o Cavalo de d6 capturou sua Rainha de graça. Isso custou 9 pontos de material e deu uma grande vantagem ao adversário.", "tactical_concept": "Peça Desprotegida / Pendurada", "actionable_tip": "Sempre faça a pergunta de checagem: 'Se eu mover minha peça para lá, alguma peça dele pode me capturar?'"}

Exemplo 2 — Rating 1850 (Inaccuracy). Entrada: move_played "a3", classification "Inaccuracy", best_engine_move "Re1".
{"move_label": "Inaccuracy (?!)", "one_sentence_summary": "O lance a3 é passivo e cede o controle do tempo no centro para as Pretas.", "detailed_explanation": "Em uma posição de estrutura Karlsbad em desenvolvimento, o lance a3 não previne o avanço c5 do adversário nem contribui para a sua minoria no ala da dama. A engine prefere Re1!, iniciando a preparação da ruptura e4 no centro ou reforçando a pressão na coluna e aberta antes que as Pretas consigam reorganizar o cavalo em f6.", "tactical_concept": "Profilaxia e Ruptura Central", "actionable_tip": "Evite lances de peão periféricos e lentos quando o centro exige ação imediata nas colunas abertas."}
"""

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "move_label": {"type": "string"},
        "one_sentence_summary": {"type": "string"},
        "detailed_explanation": {"type": "string"},
        "tactical_concept": {"type": "string"},
        "actionable_tip": {"type": "string"},
    },
    "required": [
        "move_label",
        "one_sentence_summary",
        "detailed_explanation",
        "tactical_concept",
        "actionable_tip",
    ],
    "additionalProperties": False,
}

PIECE_NAMES_PT = {
    chess.PAWN: "Peão",
    chess.KNIGHT: "Cavalo",
    chess.BISHOP: "Bispo",
    chess.ROOK: "Torre",
    chess.QUEEN: "Dama",
    chess.KING: "Rei",
}


class CoachError(RuntimeError):
    """Falha ao obter explicação do Coach AI."""


@dataclass
class CoachRequest:
    user_rating: int
    fen_before: str
    move_played: str
    classification: str
    eval_before: float
    eval_after: float
    best_engine_move: str | None
    pv_line: list[str]
    fen_after: str | None = None


def board_facts(fen_before: str, move_san: str) -> list[str]:
    """Fatos objetivos calculados por código para ancorar a explicação."""
    board = chess.Board(fen_before)
    move = board.parse_san(move_san)
    mover = board.turn
    piece = board.piece_at(move.from_square)
    facts: list[str] = []
    if board.is_capture(move):
        captured = board.piece_at(move.to_square)
        name = PIECE_NAMES_PT[captured.piece_type] if captured else "Peão (en passant)"
        facts.append(f"O lance captura: {name} em {chess.square_name(move.to_square)}.")
    board.push(move)
    if board.is_checkmate():
        facts.append("O lance dá xeque-mate.")
    elif board.is_check():
        facts.append("O lance dá xeque.")
    hanging = []
    for sq, p in board.piece_map().items():
        if p.color == mover and p.piece_type != chess.KING:
            gain = static_exchange(board, sq)
            if gain > 0:
                hanging.append(
                    f"{PIECE_NAMES_PT[p.piece_type]} em {chess.square_name(sq)} "
                    f"(oponente ganha ~{gain} ponto(s) de material)"
                )
    if hanging:
        facts.append("Após o lance, ficam vulneráveis: " + "; ".join(hanging) + ".")
    if piece:
        attackers = board.attackers(not mover, move.to_square)
        if attackers:
            names = ", ".join(
                f"{PIECE_NAMES_PT[board.piece_at(s).piece_type]} em {chess.square_name(s)}"
                for s in attackers
            )
            facts.append(f"A casa de destino {chess.square_name(move.to_square)} é atacada por: {names}.")
    return facts


def build_payload(req: CoachRequest) -> dict:
    fen_after = req.fen_after
    if fen_after is None:
        b = chess.Board(req.fen_before)
        b.push_san(req.move_played)
        fen_after = b.fen()
    return {
        "user_rating": req.user_rating,
        "fen_before": req.fen_before,
        "fen_after": fen_after,
        "move_played": req.move_played,
        "classification": req.classification,
        "eval_before": req.eval_before,
        "eval_after": req.eval_after,
        "best_engine_move": req.best_engine_move,
        "pv_line": " ".join(req.pv_line),
        "board_facts": board_facts(req.fen_before, req.move_played),
        "board_before_ascii": str(chess.Board(req.fen_before)),
    }


COACH_MODE = os.environ.get("CHESSCHECK_COACH", "offline")  # offline | auto | claude


def _has_credentials() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def explain(req: CoachRequest, client: anthropic.Anthropic | None = None) -> dict:
    """Escolhe o Coach: Claude (se houver credencial) ou o Coach offline gratuito.

    CHESSCHECK_COACH=offline força o modo gratuito; =claude força o Claude.
    No modo `auto`, falhas da API caem para o modo offline.
    """
    mode = COACH_MODE
    if mode == "offline" or (mode == "auto" and client is None and not _has_credentials()):
        return _offline(req)
    try:
        return explain_move(req, client=client)
    except CoachError:
        if mode == "claude":
            raise
        return _offline(req)


def _offline(req: CoachRequest) -> dict:
    from .coach_offline import explain_offline

    return explain_offline(
        user_rating=req.user_rating,
        fen_before=req.fen_before,
        move_played=req.move_played,
        classification=req.classification,
        eval_before=req.eval_before,
        eval_after=req.eval_after,
        best_engine_move=req.best_engine_move,
        pv_line=req.pv_line,
    )


def explain_move(req: CoachRequest, client: anthropic.Anthropic | None = None) -> dict:
    """Gera a explicação didática do lance com o Claude (JSON validado pelo schema)."""
    client = client or anthropic.Anthropic()
    payload = build_payload(req)
    try:
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            messages=[
                {
                    "role": "user",
                    "content": "Analise o lance abaixo.\n\n"
                    + json.dumps(payload, ensure_ascii=False, indent=2),
                }
            ],
            output_config={
                "effort": EFFORT,
                "format": {"type": "json_schema", "schema": RESPONSE_SCHEMA},
            },
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except (anthropic.AuthenticationError, TypeError) as e:
        # TypeError: o SDK não encontrou nenhuma credencial configurada.
        raise CoachError(
            "Credenciais da Anthropic ausentes ou inválidas (defina ANTHROPIC_API_KEY)."
        ) from e
    except anthropic.RateLimitError as e:
        raise CoachError("Limite de requisições atingido. Tente novamente em instantes.") from e
    except anthropic.APIStatusError as e:
        raise CoachError(f"Erro da API ({e.status_code}): {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise CoachError("Falha de conexão com a API da Anthropic.") from e

    if response.stop_reason == "refusal":
        raise CoachError("O modelo recusou a solicitação.")
    if response.stop_reason == "max_tokens":
        raise CoachError("Resposta truncada (max_tokens).")
    text = next((b.text for b in response.content if b.type == "text"), None)
    if text is None:
        raise CoachError("Resposta sem conteúdo de texto.")
    data = json.loads(text)
    symbol = SYMBOLS.get(req.classification)
    if symbol and symbol not in data.get("move_label", ""):
        data["move_label"] = f"{req.classification} ({symbol})"
    data["source"] = "claude"
    return data
