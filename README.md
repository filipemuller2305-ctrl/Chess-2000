# ChessCheck 2000

Aplicativo de treino de xadrez adaptativo (800 → 2000 Elo), implementado a partir da
*Especificação Técnica e Guia de Implementação do ChessCheck 2000*.

Ele tem três partes:

1. **Trilhas de aprendizado.** São 6 trilhas, de 800 a 2000 Elo: foco, finais, aberturas,
   bibliografia e métricas de aprovação. Ficam em `chesscheck/curriculum.py`.
2. **Motor de classificação de lances.** Usa Stockfish, Win% e ΔXP para dar a cada lance
   um de 10 rótulos (Brilliant … Blunder). Ficam em `chesscheck/classifier.py`,
   `engine.py` e `analysis.py`.
3. **Coach.** Gera explicações em JSON, adaptadas ao Elo do jogador. O padrão é o
   **Coach offline** (`chesscheck/coach_offline.py`), gratuito e local. Ele usa o
   Stockfish e regras do tabuleiro: peça pendurada, mate permitido ou perdido, garfo,
   ataque descoberto, captura, desenvolvimento e a linha de refutação. O Coach com
   Claude (`chesscheck/coach.py`) é opcional e exige chave paga da API.

Também tem uma API HTTP (FastAPI) e uma interface web (`web/`) com cinco abas:

- **Jogar.** Partida contra a IA no tabuleiro (clique ou arraste as peças). A força da IA
  vai de 400 a 3200 Elo. Cada lance seu pode ser classificado na hora, com o melhor lance
  e um botão para pedir a explicação ao Coach. Ao fim, um botão leva a partida para a
  análise completa.
- **Exercícios.** Três tipos:
  - *Táticas*: puzzles por trilha. O acerto de primeira é medido por trilha e entra na
    métrica de aprovação (trilhas 2 e 5).
  - *Finais*: drills jogados contra o Stockfish em força máxima. Incluem mates básicos,
    regra do quadrado, oposição, Lucena, Philidor, regra de Tarrasch e Dama contra Torre.
  - *Meus erros*: os erros, capivaradas e oportunidades perdidas das suas partidas
    analisadas viram exercícios (passo 5 do método de análise).
- **Analisar partida.** Você cola um PGN, navega pelos lances classificados e pede
  explicações ao Coach.
- **Trilhas** e **Método.** O conteúdo das Seções 2 e 3 da especificação.

O progresso dos exercícios fica salvo no navegador (`localStorage`).

### Adversário IA

- Acima de 1350 Elo, usa o `UCI_LimitStrength`/`UCI_Elo` do próprio Stockfish.
- Abaixo disso, o Stockfish calcula os 5 melhores lances e a IA sorteia um deles, dando
  mais peso aos melhores. Quanto menor o Elo, mais ela erra, mas nunca deixa passar um
  mate em 1. Ver `chesscheck/play.py`.

### Puzzles

Os puzzles de `chesscheck/data/puzzles.json` são gerados por `scripts/generate_puzzles.py`:

1. O Stockfish joga partidas contra ele mesmo em força reduzida, com erros aleatórios.
2. O script guarda as posições em que o lado a jogar tem um lance **único** que dá mate
   ou ganha material. Cada uma é verificada de novo em profundidade 20.
3. A solução continua enquanto o lance seguinte também for único.
4. A trilha 1 recebe os mates em 1 e as peças penduradas. As demais trilhas são
   distribuídas por dificuldade relativa: número de lances, sacrifício, lance silencioso.

Na resolução, vale o lance da solução ou qualquer lance que dê mate. Para gerar mais:

```bash
python scripts/generate_puzzles.py --games 800 --per-track 40
```

## Instalação

```bash
pip install -r requirements.txt
sudo apt-get install stockfish        # ou defina STOCKFISH_PATH
uvicorn chesscheck.api:app --reload   # abra http://localhost:8000
```

No Windows (PowerShell), aponte para o `.exe` do Stockfish baixado de
https://stockfishchess.org/download/ e use `python -m uvicorn`:

```powershell
$env:STOCKFISH_PATH="C:\caminho\stockfish-windows-x86-64-avx2.exe"
python -m uvicorn chesscheck.api:app
```

Testes: `python -m pytest`. Os testes de integração são ignorados se o Stockfish não
estiver instalado.

### Variáveis de ambiente

| Variável | Padrão | Uso |
|---|---|---|
| `STOCKFISH_PATH` | auto (`PATH`, `/usr/games`) | binário do Stockfish |
| `CHESSCHECK_DEPTH` | `20` | profundidade padrão da engine |
| `CHESSCHECK_THREADS` | padrão do Stockfish | threads da engine |
| `CHESSCHECK_COACH` | `offline` | `offline` (grátis), `claude` (exige `ANTHROPIC_API_KEY`) ou `auto` (Claude se houver chave; senão offline) |
| `CHESSCHECK_COACH_MODEL` | `claude-opus-5-5` | modelo do Coach AI |
| `CHESSCHECK_COACH_EFFORT` | `medium` | esforço do modelo (`low` … `max`) |

## API

| Método | Rota | Descrição |
|---|---|---|
| GET | `/api/health` | status e disponibilidade da engine |
| POST | `/api/classify` | classificação pura a partir de avaliações (sem engine) |
| POST | `/api/evaluate` | avalia um FEN |
| POST | `/api/analyze-move` | classifica um lance (`fen`, `move`) |
| POST | `/api/analyze-game` | analisa um PGN inteiro: lances, CPL por lado, ponto de virada |
| POST | `/api/coach` | explicação do Coach AI (payload da Seção 6.2) |
| POST | `/api/play/state` | estado e lances legais (`start_fen` + `moves`) |
| POST | `/api/play/move` | aplica seu lance (com classificação) e devolve a resposta da IA |
| GET | `/api/exercises` | puzzles (sem a solução) e drills de finais |
| POST | `/api/exercises/puzzle/{id}/check` | confere um lance do puzzle |
| POST | `/api/exercises/puzzle/{id}/hint` | lance correto do passo atual |
| POST | `/api/exercises/drill/{id}/move` | lance no drill de final; a engine responde |
| GET | `/api/curriculum` | trilhas, protocolo CCAT, rotina diária e método de análise |
| GET | `/api/curriculum/rating/{elo}` | trilha correspondente ao rating |
| POST | `/api/progress` | verifica as métricas de aprovação de uma trilha |

A documentação interativa fica em `/docs`.

## Diferenças em relação ao pseudocódigo da especificação

A especificação tem algumas inconsistências. Elas foram resolvidas assim:

- **Ponto de vista.** O código de referência usa a avaliação do ponto de vista das Brancas.
  Com isso, os lances das Pretas seriam classificados ao contrário. Aqui todas as
  avaliações são do ponto de vista de quem jogou.
- **Great e Miss.** O código de referência nunca emitia esses rótulos. Aqui eles são emitidos:
  - `Great` vale quando o 2º melhor lance (MultiPV 2) é pelo menos 10 pontos de Win% pior,
    ou seja, quando é o único lance bom.
  - `Miss` vale quando 0,15 < ΔXP ≤ 0,30 e uma oportunidade foi perdida: o oponente
    acabou de errar (ΔXP > 0,10) ou havia mate forçado.
  - Na tabela original, as faixas de Miss e Mistake se sobrepõem. Por isso `Miss` exige
    a oportunidade perdida.
- **Best.** Exige que o lance seja o 1º lance da engine. Diferenças pequenas causadas por
  ruído de profundidade não rebaixam o lance.
- **Brilliant.** O sacrifício é detectado por troca estática (SEE) sobre os lances legais.
  Só conta material novo entregue, de pelo menos uma qualidade. Também exige
  ΔXP ≤ 0,01 e Win% ≥ 50% após o lance.
- **Permitir mate.** Um lance que permite mate forçado, quando o melhor lance o evitava,
  é sempre `Blunder`, mesmo em posição já perdida. A curva de Win% sozinha daria
  "Excellent" nesse caso.
- **Book.** Usa um livro compacto em `chesscheck/openings.py`, com as linhas de repertório
  da especificação. Para cobertura ECO completa, substitua `BOOK_LINES`.
- **CPL.** As avaliações são limitadas a ±1000 cp para que mates não distorçam a média.
- **Coach AI.** O prompt mestre foi mantido. Foram acrescentados:
  - fatos do tabuleiro calculados por código (capturas, xeques, peças vulneráveis), para
    o modelo não inventar posições;
  - saída por JSON Schema (structured outputs), para garantir o formato.
- **Métricas qualitativas.** Itens como "compreensão de planos" não podem ser medidos
  automaticamente. O endpoint `/api/progress` os retorna em `pending_qualitative`.
