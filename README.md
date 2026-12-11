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
- **Exercícios.** Seis tipos:
  - *Táticas*: puzzles por trilha. O acerto de primeira é medido por trilha e entra na
    métrica de aprovação (trilhas 2 e 5).
  - *Lições*: uma por tema da taxonomia de erros, com explicação, 3 exemplos e 10
    puzzles. Ver [Lições temáticas](#lições-temáticas).
  - *CCAT*: treino da checagem defensiva antes de cada lance (modos Ameaças e Blunder
    check). Ver [Treino CCAT](#treino-ccat).
  - *Finais*: currículo de drills jogados contra o Stockfish em força máxima. Ver
    [Finais como currículo](#finais-como-currículo).
  - *Aberturas*: seu repertório, treinado lance a lance com repetição espaçada. Ver
    [Repertório de aberturas](#repertório-de-aberturas).
  - *Revisão*: os erros, capivaradas e oportunidades perdidas das suas partidas
    analisadas viram cards de repetição espaçada (passo 5 do método de análise).
    Ver [Revisão espaçada](#revisão-espaçada).
- **Analisar partida.** Você cola um PGN, navega pelos lances classificados e pede
  explicações ao Coach.
- **Trilhas** e **Método.** O conteúdo das Seções 2 e 3 da especificação.

O progresso fica salvo no servidor (banco SQLite, ver [Persistência](#persistência)).
O navegador guarda só uma cópia em cache. Na primeira abertura depois da atualização,
o progresso antigo do `localStorage` é migrado para o servidor, incluindo a lista
"Meus erros", que vira cards de revisão.

### Revisão espaçada

Implementada em `chesscheck/review.py`, com o agendador FSRS (pacote `fsrs`).

- **Origem dos cards.** Ao fim de cada análise, os lances do jogador rotulados
  Mistake, Blunder ou Miss viram cards. Puzzles errados na primeira tentativa
  também. A mesma partida analisada de novo não gera nada. O mesmo erro (mesma
  posição e mesmo lance) em outra partida não cria card novo: conta como lapso do
  card existente, que volta para a fila.
- **Acertar = lance + continuação.** O jogador acha o lance e continua a linha:
  2 lances seus, ou menos se a linha termina em mate. Nos cards de erro vale
  qualquer lance que a engine aceite: perda de Win% de até 5 pontos, o limite do
  rótulo `Good`. Se o jogador sai da linha salva com um lance aceito, a engine
  responde ao vivo. Nos cards de puzzle vale o lance da solução ou qualquer mate.
- **Nota automática:**

  | Resultado | Nota FSRS |
  |---|---|
  | Errou o 1º lance ou pediu a solução | Again |
  | Acertou o 1º e errou a continuação, ou usou dica | Hard |
  | Tudo certo | Good |
  | Tudo certo em menos de 10 s por lance | Easy |

- **Limites diários:** até 10 cards novos e 50 revisões por dia. O "dia" segue o
  fuso do navegador (cabeçalho `X-Timezone`).
- **Pontos cegos:** um card com 6 lapsos é suspenso e sai da fila. Ele pode ser
  reativado na lista.
- **Treino livre:** abrir um card que não está vencido não altera o agendamento.
- **Depois de cada revisão,** o Coach explica o erro original e a solução completa
  fica clicável no tabuleiro.
- **Filtro de "lance único"** (`REQUIRE_ONLY_MOVE`): desligado. Se ligado, só viram
  card os erros em que o melhor lance supera o 2º em pelo menos 10 pontos de Win%.
  Numa amostra de 6 partidas, ele descartou 64% dos erros, inclusive metade das
  capivaradas.

### Taxonomia de erros

Implementada em `chesscheck/taxonomy.py`. Cada lance seu rotulado Mistake, Blunder
ou Miss recebe:

- **fase:**
  - *final*: até 6 peças (cavalos, bispos, torres e damas);
  - *abertura*: mais de 10 peças, fileiras de trás ainda cheias e até o lance 15;
  - *meio-jogo*: o resto.
- **tipo** (o primeiro que se aplica):
  - *permitiu uma tática*: mate ou perda de material forçada para o adversário;
  - *perdeu uma tática*: mate ou ganho de material que você não viu;
  - *deixou escapar a vantagem*: de ganho (Win% ≥ 80) para não ganho (< 75), sem tática;
  - *erro de cálculo*: perda de 2 peões ou mais sem tática em 6 meios-lances, ou seja,
    a consequência vem numa linha mais longa;
  - *posicional*: perda menor, sem tática.
- **motivos:** mate, peça pendurada, garfo/duplo ataque, ataque descoberto,
  promoção, peça desprotegida, combinação de material.

A tática é medida pela diferença de material entre a linha jogada (seu lance +
refutação) e a linha da engine, nos primeiros 6 meios-lances. Ela conta a recaptura
pendente quando a linha para no meio de uma troca. Linhas que o Stockfish devolve
truncadas são completadas antes da classificação (`Analyzer.extend_line`).

Os códigos gravados nos cards são estáveis. Os rótulos em português ficam à parte.
Ao mudar uma regra, aumente `TAXONOMY_VERSION`: os cards antigos aparecem como "sem
classificação", e o painel oferece reclassificá-los (`POST /api/review/retag`).

O painel **Seus pontos fracos** (Início) mostra a distribuição por motivo, tipo e
fase. Um erro repetido em outra partida conta de novo. Com 5 erros ou mais, o painel
aponta a tendência principal, por exemplo "40% das suas capivaradas envolvem peça
pendurada no meio-jogo". Ele também oferece botões de treino que abrem as táticas
filtradas pelo tema.

### Persistência

Usa SQLAlchemy com migrações do Alembic (`chesscheck/migrations`), aplicadas
automaticamente na primeira conexão. Tabelas: `users`, `games`, `cards`, `reviews`
(log bruto de cada revisão) e `user_state`.

Todas as tabelas têm `user_id`. Hoje existe só o usuário padrão, sem autenticação.
Para hospedar, basta trocar a dependência `current_user` em `chesscheck/api.py` e
apontar `CHESSCHECK_DB_URL` para o Postgres.

Para criar uma migração depois de mudar os modelos em `chesscheck/db.py`:

```bash
alembic revision --autogenerate -m "descrição"
alembic upgrade head
```

### Adversário IA

- Acima de 1350 Elo, usa o `UCI_LimitStrength`/`UCI_Elo` do próprio Stockfish.
- Abaixo disso, o Stockfish calcula os 5 melhores lances e a IA sorteia um deles, dando
  mais peso aos melhores. Quanto menor o Elo, mais ela erra, mas nunca deixa passar um
  mate em 1. Ver `chesscheck/play.py`.

### Lições temáticas

São 11 lições curtas (`chesscheck/lessons.py`): padrões de mate, peças penduradas,
garfo, ataque descoberto, cravada e espeto, promoção, combinações, defesa, lance
tranquilo, conversão da vantagem e cálculo. Cada uma tem:

1. **Explicação** em uma tela, com uma lista de perguntas para fazer na partida;
2. **3 exemplos** jogáveis: o aluno tenta o lance (o servidor confere com a mesma regra
   dos puzzles, inclusive aceitando qualquer mate) ou pede a solução, que é mostrada
   lance a lance com a explicação;
3. **10 puzzles** do tema, perto do rating tático, primeiro os ainda não tentados e
   nunca os dos exemplos. O conjunto fica salvo até o jogador pedir outro, e cada
   puzzle conta para o rating como qualquer outro.

Cada código da taxonomia leva a uma lição. O painel de fraquezas da home mostra
botões "📖 Lição" para a manchete, os treinos recomendados e o tipo de erro mais comum,
e a lista marca essas lições com ★.

Os exemplos feitos à mão foram conferidos pelo Stockfish: em cada lance do aluno, o
lance da solução é o melhor e o segundo fica pelo menos 150 cp atrás (num mate
forçado, o lance tem de ser o do mate mais curto). Os outros vêm da base de puzzles do
Lichess, e o script confere que continuam iguais ao puzzle original:

```bash
python scripts/verify_lessons.py
```

### Treino CCAT

O protocolo CCAT (Cheques, Capturas, Ataques, Ameaças) da especificação tem uma parte
ofensiva, que os puzzles já treinam, e uma checagem defensiva, que é onde o jogador até
1600 mais erra. A aba *Exercícios › CCAT* (`chesscheck/ccat.py`) treina essa parte em
dois modos:

- **Ameaças.** Numa posição de partida, logo depois do lance do adversário, você marca
  no tabuleiro as suas peças (não peões) que ele ganharia se fosse a vez dele, e diz se
  ele ameaça mate em 1. A correção é calculada sem engine: lance nulo, troca estática
  (SEE, que respeita cravadas) em cada peça e procura de mate em 1. O resultado mostra
  as peças esquecidas, as marcadas sem motivo e quem captura cada uma. As posições
  variam entre nenhuma, uma e várias ameaças, para a resposta não seguir um padrão.
- **Blunder check.** O app mostra um lance candidato e pergunta se ele é seguro. Se não
  for, você ainda tem de achar a resposta do adversário que castiga. Os itens
  (`chesscheck/data/blunder_checks.json`) vêm da base do Lichess, na posição *antes* do
  erro que originou cada puzzle: o candidato inseguro é o erro real da partida, e o
  seguro é um dos melhores lances da engine (de preferência uma captura ou um xeque, para
  "capturar é perigoso" não virar pista). Todos foram conferidos pelo Stockfish:
  inseguro perde pelo menos 200 cp em relação ao melhor lance; seguro perde no máximo
  40 cp. Os itens são escolhidos perto do seu rating tático.

Só a primeira resposta a cada item conta. As estatísticas separam os dois erros do
blunder check: deixar passar um lance ruim e dar alarme falso. Quando mais de 30% dos
erros das suas partidas são "permitiu uma tática", o painel de fraquezas recomenda o
blunder check. Para gerar de novo a base (precisa do CSV do Lichess; a base atual, com
720 itens, levou ~25 minutos com 3 processos):

```bash
python scripts/generate_blunder_checks.py lichess_db_puzzle.csv.zst --per-track 60
```

### Finais como currículo

Os drills de finais (`chesscheck/endgames.py`) são organizados em 5 unidades: mates
básicos, rei e peão, torre e peão contra torre, bispos e cavalos, e finais de dama.
Cada unidade tem etapas em ordem:

1. **Posição-chave:** a posição teórica (Lucena, Philidor, oposição...). A primeira
   etapa mostra a lição da unidade.
2. **Variação:** o mesmo tema com outra peça ou lado, como Lucena com peão do bispo,
   peão de torre ou dama contra peão do bispo.
3. **Aplicação:** o tema numa posição mais próxima da partida, como peão passado
   afastado, bispo bom contra bispo mau, cavalo contra bispo mau ou dama contra torre.

Cada etapa abre depois da anterior. O objetivo pode ser dar mate, promover, empatar,
ganhar todo o material ou ganhar material sem perder a vantagem. Depois de cada
resposta da engine, a avaliação do Stockfish (profundidade 14) encerra o drill cedo
quando a vitória escapa ou a defesa cai.

Cada posição é conferida por `scripts/verify_drills.py`, que joga com o Stockfish dos
dois lados (o objetivo tem de ser alcançável no limite de lances) e com lances
aleatórios (que não podem bastar):

```bash
python scripts/verify_drills.py
```

### Repertório de aberturas

O livro de aberturas é o do Lichess (`lichess-org/chess-openings`, CC0), com 3.865
aberturas ECO em `chesscheck/data/openings/`. Os nomes são traduzidos para o
português por `openings.translate` (famílias, variações e termos comuns; o nome em
inglês fica em `name_en`). O nome de uma partida é o da posição nomeada mais funda da
sequência, comparando posições (EPD), e por isso o mesmo nome sai em transposições.
Um lance só recebe o rótulo `Book` se a posição está no livro e o lance não perde
mais que um lance `Good`.

Na aba *Exercícios › Aberturas* você monta o repertório:

- busca uma abertura por nome (em português ou inglês) ou código ECO, ou digita uma
  linha própria (SAN, com ou sem números de lance);
- escolhe a cor e adiciona. Os seus lances viram nós de repetição espaçada (FSRS),
  um por posição, compartilhados entre linhas que passam pela mesma posição;
- duas linhas com lances diferentes seus na mesma posição são recusadas (o servidor
  responde 409 e diz em que lance está o conflito).

No treino, o app joga os lances do adversário e cobra os seus. Acerto de primeira,
sem dica, é nota Good; erro ou dica é Again, e o lance volta logo. A próxima linha é a
que tem mais lances vencidos; sem nada vencido, a menos treinada recentemente vira
treino livre (sem nota).

Ao analisar uma partida sua, a análise compara a abertura com o repertório da cor que
você jogou. Ela aponta o primeiro lance em que você saiu dele e marca esse nó como
Again, só na primeira vez que a partida é salva. Se o adversário saiu primeiro, ou a
linha acabou, nada é cobrado.

Para atualizar o livro (valida cabeçalho, códigos ECO e a legalidade de todos os
lances antes de gravar):

```bash
python scripts/update_openings.py               # último commit de master
python scripts/update_openings.py --commit <sha>
```

### Puzzles

Os puzzles de `chesscheck/data/puzzles.json` são gerados por `scripts/generate_puzzles.py`:

1. O Stockfish joga partidas contra ele mesmo em força reduzida, com erros aleatórios.
2. O script guarda as posições em que o lado a jogar tem um lance **único** que dá mate
   ou ganha material. Cada uma é verificada de novo em profundidade 20.
3. A solução continua enquanto o lance seguinte também for único.
4. A trilha 1 recebe os mates em 1 e as peças penduradas. As demais trilhas são
   distribuídas por dificuldade relativa: número de lances, sacrifício, lance silencioso.

#### Puzzles do Lichess (opcional)

A base pública do Lichess (licença CC0) pode ser somada aos puzzles locais. Os
puzzles dela têm rating, temas padronizados (cravada, espeto, desvio, lance
tranquilo...) e objetivo: dar mate, ganhar vantagem ou salvar a posição.

1. Baixe `lichess_db_puzzle.csv.zst` em https://database.lichess.org/#puzzles (~250 MB).
2. Gere o subconjunto filtrado. Ele fica em `chesscheck/data/lichess_puzzles.json`, com
   cerca de 1 a 2 MB, e deve ir para o repositório:

   ```bash
   pip install zstandard
   python scripts/import_lichess_puzzles.py lichess_db_puzzle.csv.zst
   ```

Critérios da seleção (`chesscheck/lichess.py`):
- popularidade ≥ 85, pelo menos 500 jogadas e desvio de rating ≤ 80;
- rating entre 600 e 2400, com a trilha definida pelo rating;
- até 800 puzzles por trilha (`--per-track`), intercalando grupos de temas: mate,
  garfo, cravada/espeto, descoberto, peça pendurada, promoção, combinação, lance
  tranquilo e final.

Cada linha é validada lance a lance. Um puzzle de mate que não termina em mate é
descartado. Sem o arquivo, o app usa só os puzzles locais.

Na resolução, vale o lance da solução ou qualquer lance que dê mate. Para gerar mais:

```bash
python scripts/generate_puzzles.py --games 800 --per-track 40
```

#### Puzzles "sem tática"

Treinam o contrário dos puzzles táticos: resistir ao lance forçante (captura,
xeque) que parece ativo mas perde, e achar um bom lance tranquilo. Ficam em
`chesscheck/data/quiet_puzzles.json` e são gerados da mesma base do Lichess:

```bash
python scripts/generate_quiet_puzzles.py lichess_db_puzzle.csv.zst
```

Cada puzzle tático do Lichess começa com o erro humano que o armou. A posição
**antes** desse erro é candidata, e o lance da partida vira a armadilha. O
Stockfish avalia todos os lances legais (profundidade 12; os que decidem o
puzzle são reavaliados em profundidade 18). A posição serve se
(`chesscheck/quiet.py`):

- está equilibrada (|avaliação| ≤ 2,5 peões) e o lado a jogar não está em xeque;
- o melhor lance é tranquilo e a linha principal não muda o material em 6
  meios-lances: não há tática;
- no máximo metade dos lances é boa (perde ≤ 5 pontos de % de vitória);
- o lance da partida e ao menos um lance forçante perdem ≥ 15 pontos.

Vale qualquer lance bom. Errando, o app mostra por que o lance perde, sem
entregar a resposta. Acertando, mostra o melhor lance, as alternativas e o que
foi jogado na partida original. No modo "Para você", táticas e posições sem
tática vêm misturadas e os temas só aparecem depois de resolver, como numa
partida, em que ninguém avisa se há tática. O rating desses puzzles é o do
puzzle de origem, com desvio 150 (estimativa).

#### Rating tático (Glicko-2)

Cada jogador tem um rating de puzzles calculado com o Glicko-2 (`chesscheck/glicko.py`,
algoritmo de Glickman, 2013), como no Lichess:

- Só a **primeira tentativa** de cada puzzle conta. Quem decide o resultado é o servidor.
- Vitória: resolver sem errar e sem dica. Derrota: errar um lance ou pedir dica.
- O adversário é o puzzle. Os do Lichess usam o rating deles (desvio 80). Os locais
  usam o meio da trilha (desvio 150).
- O rating inicial é o Elo informado pelo jogador, com desvio 250. Acima de 110 de
  desvio, o rating aparece como provisório (`1180?`).
- Cada dia sem jogar aumenta o desvio (um período do Glicko-2 = 1 dia). O desvio
  fica entre 45 e 350.

Em Exercícios › Táticas, a opção **Para você** do seletor mostra puzzles ainda não
tentados perto do seu rating. A janela começa em ±100 e cresce até ter puzzles
suficientes. O treino por motivo (painel de pontos fracos) usa a mesma seleção,
filtrada pelos temas. As trilhas fixas continuam disponíveis no seletor.

## Instalação

```bash
pip install -r requirements.txt
sudo apt-get install stockfish        # ou defina STOCKFISH_PATH
uvicorn chesscheck.api:app --reload   # abra http://localhost:8000
```

No Windows, baixe o Stockfish em https://stockfishchess.org/download/ e descompacte
o zip na pasta `engines/` do projeto (ela fica fora do git). O app procura o `.exe`
lá dentro, inclusive em subpastas. Depois rode, no PowerShell:

```powershell
python -m uvicorn chesscheck.api:app
```

Também dá para apontar `STOCKFISH_PATH` para o `.exe` ou para a pasta que o contém.
A variável vale só para a janela do PowerShell em que foi definida:

```powershell
$env:STOCKFISH_PATH="C:\caminho\stockfish"
```

Ordem de busca: `STOCKFISH_PATH`, `PATH`, `engines/`, `/usr/games` e `/usr/local/bin`.

Testes: `python -m pytest`. Os testes de integração são ignorados se o Stockfish não
estiver instalado.

### Variáveis de ambiente

| Variável | Padrão | Uso |
|---|---|---|
| `STOCKFISH_PATH` | auto (`PATH`, `engines/`, `/usr/games`) | binário do Stockfish ou pasta que o contém |
| `CHESSCHECK_DEPTH` | `20` | profundidade padrão da engine |
| `CHESSCHECK_THREADS` | padrão do Stockfish | threads da engine |
| `CHESSCHECK_COACH` | `offline` | `offline` (grátis), `claude` (exige `ANTHROPIC_API_KEY`) ou `auto` (Claude se houver chave; senão offline) |
| `CHESSCHECK_COACH_MODEL` | `claude-opus-5-5` | modelo do Coach AI |
| `CHESSCHECK_COACH_EFFORT` | `medium` | esforço do modelo (`low` … `max`) |
| `CHESSCHECK_DB_URL` | `sqlite:///chesscheck.db` | banco de dados (URL do SQLAlchemy) |

## API

| Método | Rota | Descrição |
|---|---|---|
| GET | `/api/health` | status e disponibilidade da engine |
| POST | `/api/classify` | classificação pura a partir de avaliações (sem engine) |
| POST | `/api/evaluate` | avalia um FEN |
| POST | `/api/analyze-move` | classifica um lance (`fen`, `move`) |
| POST | `/api/analyze-game` | analisa um PGN inteiro: lances, CPL por lado, ponto de virada. Com `user_color`, salva a partida e cria os cards de revisão e compara a abertura com o repertório (`repertoire`) |
| POST | `/api/coach` | explicação do Coach AI (payload da Seção 6.2) |
| POST | `/api/play/state` | estado e lances legais (`start_fen` + `moves`) |
| POST | `/api/play/move` | aplica seu lance (com classificação) e devolve a resposta da IA |
| GET | `/api/exercises` | puzzles (sem a solução), drills de finais e unidades do currículo de finais |
| POST | `/api/exercises/puzzle/{id}/check` | confere um lance do puzzle; na 1ª tentativa, atualiza o rating tático |
| POST | `/api/exercises/puzzle/{id}/hint` | lance correto do passo atual (na 1ª tentativa, conta como derrota) |
| GET | `/api/puzzles/rating` | rating tático (Glicko-2): rating, desvio, nº de puzzles, provisório |
| GET | `/api/puzzles/suggested` | puzzles não tentados perto do rating (`limit`, `theme` repetível) |
| GET | `/api/puzzles/history` | últimas tentativas e rating depois de cada uma |
| POST | `/api/exercises/drill/{id}/move` | lance no drill de final; a engine responde e a avaliação julga o resultado |
| GET | `/api/openings/search` | busca no livro ECO por nome ou código (`q`, `limit`); sem `q`, as linhas das trilhas |
| GET | `/api/openings/name` | nome ECO de uma sequência (`moves`, SAN separados por espaço) |
| GET | `/api/repertoire` | linhas do repertório e estatísticas por cor |
| POST | `/api/repertoire/lines` | adiciona uma linha (`color`, `moves`, `name`); 409 se conflita com o repertório |
| DELETE | `/api/repertoire/lines/{id}` | remove a linha e os nós que só ela usava |
| GET | `/api/repertoire/next` | próxima linha a treinar (`color` opcional) |
| POST | `/api/repertoire/lines/{id}/answer` | confere seu lance no ply `ply` e dá a nota FSRS do nó |
| GET | `/api/lessons` | lições com o progresso da prática e as recomendadas pelos seus erros |
| GET | `/api/lessons/{id}` | explicação, exemplos (com solução) e os 10 puzzles da prática (sem solução) |
| POST | `/api/lessons/{id}/examples/{i}/check` | confere um lance num exemplo (não mexe no rating) |
| POST | `/api/lessons/{id}/new-set` | sorteia outro conjunto de prática |
| GET | `/api/ccat/threats/next` | posição para o modo Ameaças (sem a resposta) |
| POST | `/api/ccat/threats/check` | confere as peças marcadas (`marked`) e a ameaça de mate (`mate`) |
| GET | `/api/ccat/blunder/next` | posição e lance candidato perto do rating tático |
| POST | `/api/ccat/blunder/{id}/answer` | "é seguro?" (`safe`); se acertou que não é, abre a etapa da refutação |
| POST | `/api/ccat/blunder/{id}/refute` | confere a resposta do adversário que castiga o candidato |
| GET | `/api/ccat/stats` | acertos por modo, lances ruins deixados passar e alarmes falsos |
| GET | `/api/review/queue` | cards de hoje (sem a solução) e estatísticas |
| GET | `/api/review/stats` | fila, feitos hoje, retenção em 30 dias, pontos cegos |
| GET | `/api/review/cards` | todos os cards |
| POST | `/api/review/cards/puzzle/{id}` | cria o card de um puzzle errado |
| POST | `/api/review/{card_id}/move` | confere um lance da revisão; ao terminar, registra a nota |
| POST | `/api/review/{card_id}/hint` | casa da peça que deve ser movida |
| POST | `/api/review/{card_id}/give-up` | mostra a solução (nota Again) |
| POST | `/api/review/{card_id}/unsuspend` | reativa um ponto cego |
| POST | `/api/review/retag` | classifica pela taxonomia os cards sem tags ou de versão antiga |
| GET | `/api/weaknesses` | perfil de fraquezas, treinos e lições recomendados |
| GET | `/api/taxonomy` | rótulos em português dos códigos da taxonomia |
| GET/PUT | `/api/user/state[/{key}]` | progresso do front (resultados, sequência, rating, log) |
| POST | `/api/import` | migra o `localStorage` antigo |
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
- **Book.** Usa o livro ECO completo do Lichess (ver
  [Repertório de aberturas](#repertório-de-aberturas)). As linhas da especificação
  (`BOOK_LINES`) ficam como sugestões e nome de reserva.
- **CPL.** As avaliações são limitadas a ±1000 cp para que mates não distorçam a média.
- **Coach AI.** O prompt mestre foi mantido. Foram acrescentados:
  - fatos do tabuleiro calculados por código (capturas, xeques, peças vulneráveis), para
    o modelo não inventar posições;
  - saída por JSON Schema (structured outputs), para garantir o formato.
- **Métricas qualitativas.** Itens como "compreensão de planos" não podem ser medidos
  automaticamente. O endpoint `/api/progress` os retorna em `pending_qualitative`.
