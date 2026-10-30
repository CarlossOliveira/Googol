# CLAUDE.md

Guia para agentes e sessões futuras. Para instalação e execução ver [README.md](../README.md); o enunciado está em [docs/Enunciado_Meta_1.pdf](../docs/Enunciado_Meta_1.pdf).

## O que é

**Googol**: motor de pesquisa de páginas Web (Sistemas Distribuídos 2026/27, Meta 1). Crawler + índice invertido + pesquisa ordenada pelo número de ligações recebidas por cada página. Comunicação entre componentes por **RPC** (gRPC, contrato em `backend/src/stubs/proto/googol.proto`, à semelhança do tutorial `python/search` das aulas), com redundância e failover.

Estado: **Gateway**, **Downloaders** (só workers), **Index Storage Barrels** (ZODB + reliable multicast com ACK de todos + PeerSync) e **cliente** (menu de texto) feitos; a Gateway balanceia as pesquisas pelos Barrels. **Faltam**: stop words distribuídas (só grupos de 3), relatório (~1200 palavras) e o ZIP de entrega. A Meta 2 (Web em HTML/Spring + API REST externa) virá depois e vai usar a API gRPC da Gateway.

## Princípios de desenho (obrigatórios em todo o código novo)

1. **Tudo é distribuído e multi-instância.** De qualquer componente (Gateway, Downloader, Barrel, cliente) podem existir várias instâncias, em processos ou máquinas diferentes. Juntar mais uma tem de ser trivial: basta acrescentar a localização (`host:port`) da nova instância ao ficheiro de configuração, **com o sistema a correr**, e quem a usa passa a usá-la sem ser reiniciado (a configuração é relida em *runtime*). Não é preciso a instância anunciar-se sozinha, nem mexer nas outras. Nada pode assumir "só existe um" nem partilhar memória entre instâncias: o que é partilhado passa por RPC.
2. **Qualquer peça pode falhar a qualquer momento, e o sistema degrada com o menor impacto possível.** Tem de funcionar (ou esperar e recuperar sozinho) em todos os estados intermédios, incluindo **zero instâncias** de um componente (por exemplo, zero Barrels: as pesquisas falham com erro claro, os workers pausam sem perder páginas, e tudo retoma quando um Barrel volta). Nenhuma falha pode perder dados aceites nem bloquear o resto; o que fica a meio é repetido (*at-least-once*) e quem recebe ignora repetidos (idempotência). Ao desenhar cada operação, perguntar: "e se o outro lado morrer agora, antes ou depois disto?".

Exceção deliberada ao princípio 2 (decisão do autor): **consistência antes de disponibilidade na indexação**. Uma página só é pesquisável com o ACK de **todos** os Barrels (os de `BARRELS`, menos os expulsos); com um deles em baixo a indexação dos Downloaders pára (as pesquisas não). Retirá-lo deixa-a continuar, à mão (tirando-o de `BARRELS`) ou sozinho: o `Publisher` expulsa um Barrel ao fim de `MAX_RETRIES` falhas seguidas e readmite-o quando responde a uma sondagem (ver "Downloader"). Os Barrels novos ou expulsos recebem as páginas pelo PeerSync (ver "Auto-recuperação dos Barrels"); a intenção do autor é que os Barrels sejam réplicas que convergem, não partições. Não há pools nem atribuições (retirados a pedido do autor): toda a instância usa todas as do tipo com que fala.

## Stack e requisitos

- Python 3.14 (venv em `backend/.venv`, ignorado pelo git).
- `grpcio` + `grpcio-tools` (RPC; `protobuf` vem como dependência), `beautifulsoup4` (parsing de HTML, equivalente ao jsoup do enunciado), `ZODB` (o índice persistente dos Barrels, com `BTrees`/`transaction`/`persistent`). Download do HTML com `urllib` da biblioteca padrão. Ver [backend/requirements.txt](../backend/requirements.txt).
- O venv tem os scripts `pip` com um caminho antigo: usar `backend/.venv/bin/python -m pip ...`. O `ruff` não está no venv do projeto.
- Todo o código, nomes e comentários em inglês; documentação em português.

## Estrutura

```text
backend/
  googol.properties            configuração de tudo, versionada e já funcional (relida em runtime, ver "Configuração")
  data/                        índices ZODB dos Barrels (criada em execução, no .gitignore)
  mkdocs.yml                   site da documentação (MkDocs + Material + mkdocstrings), ver "Documentação"
  docs/                        build.sh, deps.py, api_pages.py, requirements.txt e as páginas à mão (pages/); _build, _diagrams e pages/api são gerados
  src/gateway.py               python src/gateway.py host:port: uma Gateway (servidor gRPC com ThreadPerTask: uma thread por chamada, até GATEWAY_MAX_THREADS)
  src/downloader.py            python src/downloader.py host:port: WORKERS threads Worker, um Publisher partilhado (não escuta: o host:port só o identifica)
  src/barrel.py                python src/barrel.py host:port: UM Barrel (índice em data/barrel-<host>-<port>.fs)
  src/client.py                python src/client.py: o cliente (menu de texto; CALL_TIMEOUT = 30 s por chamada)
  src/stubs/proto/googol.proto             contrato gRPC (serviços Gateway e Barrel); googol_pb2*.py são gerados por generate.sh e ignorados pelo git (src/stubs/proto/.gitignore)
  src/services/common/                     CAMADA 1, componentes genéricos (não sabem o que é um URL ou um Barrel), uma classe por ficheiro, uma pasta por tema:
    config/                                  config.py (Config: lê o .properties, relê-o quando a data de modificação muda; get, get_list, has),
                                             resources.py (Resources: as Gateways e Barrels listados em `GATEWAYS`/`BARRELS`; every(kind))
    rpc/                                     stubs.py (Stubs: um stub gRPC por endereço, criado no primeiro uso; recebe a classe do stub)
    url/                                     is_safe_url.py (is_safe_url(url): só http/https, sem espaços nem caracteres de controlo/CRLF, com host, sem `user:pass@`, porta válida, máx. 2048)
    text/                                    clean_text.py (clean_text(text, limit): sem caracteres de controlo/ESC, espaços juntos, cortado; título e snippet, no `web.parse` e outra vez no Barrel), words.py (words(text): palavras em minúsculas, por ordem, regex \w+; usada nas páginas E nas pesquisas), hash64.py (hash64(text): 64 bits de `blake2b`, igual em todas as máquinas e execuções, nunca o `hash()` do Python; os grupos e impressões digitais do Index)
    flow/                                    backoff.py (Backoff: pausa exponencial 1, 2, 4… s até um máximo)
    threads/                                 loop.py (Loop: a thread daemon de todo o backend; uma exceção no passo termina-a), periodic.py (Periodic: Loop que corre uma função de X em X s),
                                             thread_per_task.py (ThreadPerTask: executor com uma thread nova por tarefa, no máximo N ao mesmo tempo)
    log/                                     json_formatter.py (JsonFormatter: um registo = uma linha JSON), start_logging.py (start_logging: ficheiro rotativo `<LOG_DIR>/<tipo>-<host>-<porta>.jsonl` + consola)
    terminal/                                key_reader.py (KeyReader: lê uma tecla sem esperar pelo Enter, setas incluídas; `termios` em Linux/macOS, `msvcrt` no Windows; `is_interactive()` é falso com pipe/ficheiro), line_input.py (LineInput: `input()` com histórico em memória por tipo de linha, "url"/"search"/"menu"/"page", dado pelo `readline`; no Windows não há `readline` e vale o histórico da própria consola)
    heartbeat/                               pulse.py (Pulse: último heartbeat), registry.py (Registry: Pulse de cada emissor, quem está vivo)
  src/services/gateway/components/         CAMADA 2: barrel_info.py (BarrelInfo: stub, chamadas em curso e tempos de resposta), seen.py (Seen: URLs já aceites)
  src/services/downloader/components/      CAMADA 2: publisher.py (Publisher: reliable multicast de uma página, com expulsão e readmissão de Barrels), robots.py (Robots: o que o `robots.txt` de cada site permite, com cache de `ROBOTS_TTL` s; sem regras legíveis = site fechado, sem robots.txt = aberto; o Worker pergunta-lhe antes do `fetch`), web.py (fetch/parse, sem threads nem gRPC)
  src/services/client/components/          CAMADA 2: gateway_client.py (GatewayClient: chama a primeira Gateway que responde, `GATEWAY_ROUNDS` voltas com pausas exponenciais)
  src/services/barrel/components/          CAMADA 2: index.py (Index: o índice em ZODB, com as páginas pendentes, os grupos e as impressões digitais), peer_sync.py (PeerSync: puxa dos outros Barrels as páginas que faltam), clean_page.py (clean_page: limpa uma página vinda de fora, de um Downloader ou de outro Barrel)
  src/services/gateway/gateway.py          CAMADA 3: Gateway (servicer gRPC: pesquisa + failover dos Barrels, fila única de URLs)
  src/services/downloader/worker.py        CAMADA 3: Worker (uma thread: pede URL, descarrega, buffer, entrega)
  src/services/barrel/barrel.py            CAMADA 3: Barrel (servicer gRPC: liga Index e o heartbeat)
  src/services/client/client.py            CAMADA 3: Client (o menu: indexar, pesquisar com páginas, stats, ligações; texto em português)
docs/                          enunciado
```

Não há `__init__.py`: `services`, `stubs` e as pastas dentro deles são *namespace packages* e `src/` é a raiz dos imports (`from services.gateway.gateway import Gateway`): arranca-se com `python src/<gateway|downloader|barrel>.py` a partir de `backend/` (o Python põe `src/` no `sys.path`; o `googol.properties` fica em `backend/`).

## Arquitetura

Quatro tipos de processo (`gateway`, `downloader`, `barrel`, `client`), quantas instâncias se quiser de cada, todos falados por gRPC:

```text
Cliente --gRPC--> Gateway (fila única de URLs + Seen, em RAM) --gRPC Search--> um Barrel
                    ^
                    | NextUrl (bloqueante), AddUrls
              Downloaders (WORKERS threads, sem orquestrador) --IndexPage → ACK, depois Commit--> TODOS os Barrels
```

- **Gateway** ([gateway.py](../backend/src/services/gateway/gateway.py)): porta de entrada dos clientes e fila de trabalho dos workers. API gRPC: `IndexUrl`, `Search(query, page)` (10 por página), `Inlinks`, `Stats`, `WatchStats` (streaming), `Health` (`Struct` `{healthy, barrels, queued}`), `RegisterBarrel`, `NextUrl`, `AddUrls`, `Indexed`. Erros por `context.abort` (`UNAVAILABLE` com `no active barrels`).
  - **Fila única** (`queue.Queue`, só em memória, decisão do autor: perde-se num reinício) e `Seen`. `IndexUrl` e `AddUrls` passam por `_accept`: tira o `#fragmento`, só `http`/`https`, `Seen.add` e só então `put`. Pedidos de clientes e links encontrados vão para a mesma fila, por ordem de chegada. A `queue.Queue` entrega cada URL a um só worker (atómico e isolado). **Limite rígido** `MAX_QUEUE` (`maxsize`, `put_nowait`, nunca `put` bloqueante, que prenderia threads do gRPC): se está cheia, `_accept` esquece o URL (`_forget`: tira-o do `Seen` e do `queued_at`, para poder voltar) e levanta `queue.Full`; `AddUrls` descarta os links que sobram (aviso no log) e `IndexUrl` responde `RESOURCE_EXHAUSTED`.
  - **`NextUrl` bloqueia** em `queue.get` (sem espera ativa) em fatias de `DISCONNECT_CHECK` (1 s), até `NEXT_URL_WAIT`, e devolve `""` quando expira, para o worker voltar a pedir. A cada fatia verifica `context.is_active()`: se o worker se desligou, termina (e a thread com ele). Um URL tirado no instante em que o worker se desligou volta à fila (ao fim, `# ponytail:`).
  - **Uma thread por chamada, com limite** (pedido do autor): `src/gateway.py` dá ao `grpc.server` um `ThreadPerTask(GATEWAY_MAX_THREADS)` ([thread_per_task.py](../backend/src/services/common/threads/thread_per_task.py)), um `futures.Executor` que arranca uma thread nova em cada `submit` e a deixa terminar com a chamada (nenhuma fica parada entre chamadas, ao contrário do `ThreadPoolExecutor`), e `maximum_concurrent_rpcs=GATEWAY_MAX_THREADS`, para o gRPC recusar logo as chamadas a mais com `RESOURCE_EXHAUSTED` em vez de as pôr em espera. O gRPC Python não expõe ligações HTTP/2: a unidade é a chamada. Cada worker à espera em `NextUrl` ocupa uma thread, por isso o limite tem de ficar bem acima do número de workers. `RESOURCE_EXHAUSTED` está no `DOWN` do `GatewayClient` (passa à Gateway seguinte); os workers já passam à seguinte em qualquer erro.
  - **Pesquisa:** a query é partida com `words()` (igual às páginas). Uma palavra = páginas com ela; várias = **expressão exata** (decisão do autor), verificada no Barrel.
  - **Estatísticas** (`Stats`): top 10 pesquisas; por Barrel, tamanho e `avg_ds` (tempo médio de resposta às pesquisas = "tempo de processamento", décimas de segundo); `indexed_pages` (o maior Barrel); `avg_index_seconds` ("tempo de indexação": do URL entrar na fila até ficar pesquisável). Para este último, `_accept` guarda `queued_at[url]` e o worker chama `Indexed(url)` na Gateway de onde o URL veio depois do commit em todos.
  - **Estatísticas em tempo real** (`WatchStats`, *server streaming*, é o que o cliente usa; `Stats` unário continua a existir): envia as estatísticas atuais e depois **só uma mensagem quando mudam** (sem refrescamento periódico, como pede o enunciado). Cada pesquisa e cada `Indexed` fazem `_bump` (`version` + `notify_all` na `Condition` `changed`, que partilha o `lock`); o stream dorme na `Condition` (sem espera ativa) em fatias de `DISCONNECT_CHECK`, e a cada fatia vê se o cliente saiu e se o conjunto de Barrels usáveis mudou (um Barrel que morre não gera evento). Não envia uma mensagem igual à anterior. Ocupa uma thread da Gateway enquanto o cliente ouve (como o `NextUrl`). Páginas indexadas por workers de **outra** Gateway não a acordam (`# ponytail:`).
  - Pesquisas (**balanceamento de carga**, pedido do autor): tenta primeiro o Barrel utilizável com menos chamadas em curso (`BarrelInfo.in_flight`, contado em `_call` com `try/finally`) e os empates vão à vez (`Gateway.turn`, em `_by_load`); um Barrel lento fica mais tempo com chamadas pendentes e recebe menos. `UNAVAILABLE`/`DEADLINE_EXCEEDED` retira-o (até ao próximo heartbeat) e tenta o seguinte; um erro do Barrel é devolvido ao cliente. Estatísticas: 10 pesquisas mais comuns, Barrels ativos com tamanho do índice e tempo médio de resposta em décimas de segundo.
  - Barrels: só usa os de `BARRELS` (`barrels()`, relido a cada pesquisa) **e** enviaram heartbeat recente (`_usable`); os listados no arranque têm 3 intervalos de tolerância; 3 intervalos sem heartbeat = deixam de ser usados.
- **Downloader** ([worker.py](../backend/src/services/downloader/worker.py)): um processo com `WORKERS` threads `Worker` independentes, **sem orquestrador**. Cada passo (`step`):
  1. `_deliver`: se não está em pausa, entrega o buffer por ordem com `Publisher.deliver`; a primeira que falha põe o `Backoff` em pausa (1, 2, 4… até `BARREL_WAIT_MAX` = 30 s) e pára o envio.
  2. Se o buffer tem lugar (`BUFFER_SIZE`), `_crawl_one`: `NextUrl` a uma das suas Gateways (roda pela lista; falha = espera 1 s e passa à seguinte), `fetch` → `parse` → `AddUrls` dos links à mesma Gateway → `(gateway, página)` para o buffer. Depois de entregue, `Indexed` a essa Gateway.
  - `parse` ([web.py](../backend/src/services/downloader/components/web.py)) envia em `words` o texto **todo, por ordem, com repetições** (até `MAX_WORDS` = 20 000, para ficar longe dos 4 MB do gRPC), não as palavras únicas: é o que permite a expressão exata.
  3. Buffer cheio: `_wait_for_barrels` dorme até ao fim da pausa (não pede URLs).
  - Um worker nunca morre: `step` apanha qualquer exceção, regista-a e dorme 1 s. Link morto/HTML inválido: ignorado.
  - **Reliable multicast** ([publisher.py](../backend/src/services/downloader/components/publisher.py)): `deliver(page)` envia `IndexPage` a **todos** os Barrels de `BARRELS` que não estão expulsos (relido a cada chamada); se todos responderem (ACK), envia `Commit` a todos. `True` só se tudo correu bem; senão o estado é inconsistente e a página fica no buffer. Repetir é seguro (os dois passos são idempotentes). Lista vazia = `False` (nunca se "entrega" a ninguém).
  - **Expulsão e readmissão** (no `Publisher`, estado em dicionários atrás de um lock): `MAX_RETRIES` falhas seguidas de um Barrel tiram-no da lista efetiva (`expelled`) e `deliver` passa a ignorá-lo, por isso a indexação continua. No máximo uma falha é contada por `ROUND_GAP` (1 s, no `.properties`), porque os workers falham juntos; só um `Commit` com sucesso zera a contagem. A cada `PROBE_INTERVAL` s o primeiro `deliver` que passa depois do prazo (reserva a sondagem antes de chamar, por isso só um worker sonda) chama `Size` ao expulso e, se responder, ele volta a receber páginas. As páginas que perdeu chegam-lhe pelo PeerSync. Os testes de failover usam `max_retries=1000` para o pool nunca encolher.
- **Cliente** ([client.py](../backend/src/services/client/client.py)): menu com 1 indexar URL, 2 pesquisar (páginas de 10, setas `→` seguinte / `←` anterior), 3 estatísticas em tempo real (`WatchStats`; Ctrl+C volta ao menu), 4 ligações para um URL, 0 sair. Num terminal o menu mostra **uma opção realçada** que as setas `←`/`→` (ou `↑`/`↓`) mudam, com Enter a escolher (ou o número da opção); com entrada por pipe/ficheiro (`KeyReader.is_interactive()` falso) lê linhas como antes (`s`/`a` nas páginas). Nos prompts de texto (URL, pesquisa) `↑`/`↓` percorrem o histórico das linhas já escritas desse tipo (`LineInput`) e `←`/`→` movem o cursor; nas estatísticas só o Ctrl+C volta ao menu. `GatewayClient.watch` segue um stream sem prazo e, se a Gateway cair a meio, passa à seguinte (mesmas voltas e pausas). O `GatewayClient.call` tenta as Gateways do cliente por ordem; `UNAVAILABLE`/`DEADLINE_EXCEEDED` (Gateway em baixo ou sem Barrels) passa à seguinte, `GATEWAY_ROUNDS` (5) voltas com pausas exponenciais (1, 2, 4, 8 s, até `GATEWAY_PAUSE_MAX`), depois mostra o erro; outros erros mostram-se logo. Um `IndexUrl` de um URL que a Gateway já conhece é um erro (`ALREADY_EXISTS`; `INVALID_ARGUMENT` se o URL é inválido; `is_new` é sempre `True`): também acontece se o pedido foi repetido depois de uma falha em que o URL já tinha entrado.
- **Barrel** ([barrel.py](../backend/src/services/barrel/barrel.py)): um processo por réplica. RPCs: `Search(terms)` (só páginas com commit; uma palavra, ou várias como expressão exata; ordenado por ligações recebidas desc, empates por URL), `Inlinks`, `Size`, `IndexPage` (passo 1), `Commit` (passo 2, `NOT_FOUND` se o Barrel nunca recebeu a página: o worker reenvia tudo depois). Entre Barrels (PeerSync): `Fingerprints`, `GroupUrls(group)` (`INVALID_ARGUMENT` fora de 0..255) e `GetPages(urls)` (no máximo `SYNC_BATCH` = 10, senão `INVALID_ARGUMENT`; as desconhecidas são saltadas).
  - **Index** ([index.py](../backend/src/services/barrel/components/index.py)): ZODB (`FileStorage`) com `OOBTree`s na raiz: `pending` (url → tuplo, com ACK mas sem commit, não pesquisável), `docs` (url → tuplo `(title, snippet, words, links)`, tudo o que é preciso para reenviar a página), `index` (palavra → `OOTreeSet` de urls), `inlinks` (url → `OOTreeSet` de quem liga), `groups` (grupo → `OOTreeSet` de urls confirmados, `hash64(url) % GROUPS`, `GROUPS` = 256) e `group_prints` (grupo → impressão digital, o XOR dos `hash64` dos urls do grupo, atualizada na mesma transação do `commit`; `_register` só corre quando o URL é novo, um XOR repetido desfaz-se; um ficheiro sem estas árvores é reagrupado ao abrir). `add_pending` (passo 1) e `commit` (passo 2: move de `pending` para o índice; o índice invertido recebe `set(words)`, `docs` guarda as `words` por ordem), cada um numa **só transação** (`tm.commit()`, `abort()` em erro). Valores são tuplos (substituídos, nunca alterados: o ZODB não deteta mudanças dentro de objetos não persistentes). **Uma só ligação atrás de um lock** (sem `ConflictError`) e um `TransactionManager` explícito (o por omissão é por thread e o gRPC usa várias). `pack()` no arranque. Para o PeerSync: `fingerprints()`, `urls_in(group)`, `missing(urls)`, `pages(urls)` e `add(...)` (página já confirmada noutro Barrel: entra direto no índice, e promove-a se estava pendente).
  - **Expressão exata:** `search` interseta os conjuntos de cada palavra (`intersection` do BTrees) e, com mais de uma palavra, só fica com as páginas cujas `words` (em `docs`) têm a sequência seguida (`_has_phrase`).
  - **O URL é a identidade da página** (cada URL é descarregado uma vez): os passos ignoram um URL que já existe, por isso são idempotentes e a ordem não importa. Não há números de sequência.
  - **Heartbeat:** `RegisterBarrel` a cada uma das suas Gateways (`<host:port>.gateways`, ou todas), a cada `HEARTBEAT_INTERVAL` s, **só depois da primeira ronda do PeerSync completa** (`Barrel.ready`; logo a seguir sai um à pressa), para a Gateway não pesquisar um Barrel incompleto. **Pertença:** o `BARRELS` é a verdade sobre quem faz parte do sistema: um Barrel cujo endereço não está lá (nunca listado, ou tirado com o processo a correr) fica parado, sem heartbeats nem sync (`Barrel._is_listed`, relido a cada passo e a cada heartbeat; `ready` é limpo, por isso ao ser listado outra vez tem de completar uma ronda antes dos heartbeats). A Gateway, os Downloaders e os outros Barrels já deixam de o usar sozinhos porque releem a mesma lista (`tests/config_removal.test.py`). A comparação é do texto exato do endereço; uma lista `BARRELS` ilegível (`KeyError`) conta como listado. As tarefas periódicas apanham `Exception` (uma exceção num `Loop` mata a thread).
  - `IndexPage`/`Commit` com URL inválido são aceites e descartados (um erro faria o worker repeti-lo para sempre).

## Docstrings (obrigatório em todo o código, incluindo o novo)

Padrão **Google** completo, verificado pelo ruff (regras `D`, `convention = "google"` em `backend/ruff.toml`): o CI
falha se faltar uma docstring pública ou um argumento por documentar. O ruff não verifica os privados (`_nome`), mas
**também se documentam**. A documentação gerada (MkDocs, `--strict`) falha se uma docstring estiver mal formada.

- **Módulo:** frase de resumo (termina em ponto), linha em branco, descrição: o que é, **em que camada está**
  ("Layer 1 (common)", "Layer 2 (<serviço> component)", "Layer 3 (wiring)" ou "Entry point") e como encaixa no resto.
- **Classe:** resumo; descrição (thread-safety, quem a usa); secção `Attributes:` com **todos** os atributos de
  instância, `nome (tipo): descrição.` Os comentários `# ...` na linha do atributo passam para aqui.
- **`__init__`:** resumo do que faz ao criar (abre, arranca, começa vazio…) e `Args:`.
- **Métodos e funções:** resumo no imperativo ("Return…", "Queue…"); descrição se houver regras ou efeitos; e as
  secções que se aplicam, por esta ordem: `Args:` (todos, `nome (tipo): descrição.`, `*args (object):` e
  `**kwargs (object):` também), `Returns:` (`tipo: descrição.`, um só valor, a descrição pode continuar nas linhas
  seguintes indentadas), `Raises:` (`Exceção: quando.`, incluindo o `context.abort` dos servicers gRPC).
- **RPCs (servicers gRPC):** `Args:` com `request (googol_pb2.X): ...` e `context (grpc.ServicerContext): ...`;
  `Returns:` com o tipo `googol_pb2.Y`; `Raises:` com os códigos gRPC que aborta.
- **Constantes e variáveis de módulo:** um comentário `#: descrição.` na linha anterior (o mkdocstrings mostra-o).
- **Tipos** entre parênteses, como em Python: `str`, `list[str]`, `dict[str, float]`, `str | None`,
  `Callable[[], list[str]]` (funções passadas como argumento), `googol_pb2.Page`, nomes das classes do projeto.
- `# ponytail:` e os comentários sobre o porquê de uma linha ficam no código, não na docstring.
- Texto em inglês (como todo o código); nomes do código no meio do texto entre dois acentos graves (``` ``nome`` ```), que o mkdocstrings mostra como código.

Exemplo:

```python
def deliver(self, page):
    """Deliver one page with the two-step reliable multicast.

    Args:
        page (dict): {url, title, snippet, words, links}, as web.parse returns it.

    Returns:
        bool: True once both steps reached every barrel. False if a barrel did not ack or commit: the state is
        inconsistent and nothing new is searchable until a later call succeeds.
    """
```

## Documentação (gerada e publicada por CD)

- **Ferramenta:** MkDocs (decisão do autor) com o tema Material e o mkdocstrings (handler python, `docstring_style:
  google`, `returns_named_value: false` e `returns_multiple_items: false`, membros privados incluídos). Config em
  [backend/mkdocs.yml](../backend/mkdocs.yml); `site_url` = https://carlossoliveira.github.io/Googol/.
- **Build:** `./docs/build.sh` a partir de `backend/` (`PYTHON=` escolhe o interpretador; por omissão o `.venv`):
  gera o código gRPC, o grafo de dependências (`docs/deps.py`: `import`s com nomes completos, agrupados por camada,
  `flowchart LR`), os diagramas de classes (`pyreverse -o mmd`, um geral e um por serviço; o seu grafo de pacotes
  **não** se usa porque junta módulos com o mesmo nome curto, ex. `src/barrel.py` e `services/barrel/barrel.py`), uma
  página por módulo (`docs/api_pages.py`, `::: módulo`) e o site com `mkdocs build --strict` em `docs/_build/site`.
  Os diagramas entram nas páginas por `--8<--` (pymdownx.snippets) dentro de blocos ```` ```mermaid ````.
- **CD:** [.github/workflows/docs.yml](../.github/workflows/docs.yml), em cada push para `main` (e à mão): instala
  `requirements.txt` + `docs/requirements.txt`, corre o build e publica no GitHub Pages (`upload-pages-artifact` +
  `deploy-pages`). Precisa de **Settings → Pages → Source: GitHub Actions** no repositório (uma vez).
- **Ao acrescentar código:** docstrings no padrão acima; módulo novo em `services/` entra sozinho na API e nos
  diagramas; um ponto de entrada novo em `src/` tem de ser acrescentado à mão em `docs/pages/entry_points.md`; uma
  secção nova da API (serviço novo) em `SECTIONS` de `docs/api_pages.py`; uma biblioteca externa nova em `EXTERNAL`
  de `docs/deps.py`.
- **Armadilha:** o `build.sh` regenera o código gRPC com o `PYTHON` dado. Usar sempre um ambiente com o
  `requirements.txt` instalado (as versões fixadas): um `grpcio-tools` mais recente gera código que exige um `grpcio`
  mais recente e parte o `.venv` do projeto (voltar a correr `./src/stubs/proto/generate.sh` com o `.venv` corrige).
- O Material avisa que o MkDocs 1.x deixou de ser mantido (sucessor: Zensical, compatível com o mesmo `mkdocs.yml`);
  o aviso está silenciado no `build.sh` (`NO_MKDOCS_2_WARNING=1`).

## Configuração

Só via `backend/googol.properties` (versionado, já funcional: clonar e correr, sem copiar nada). Formato `.properties`: `chave=valor`, comentários `#`/`!`. Lido pela `Config` ([config.py](../backend/src/services/common/config/config.py)), que o relê quando a data de modificação muda (se o ficheiro desaparecer a meio de uma gravação, mantém a última versão). Sem variáveis de ambiente.

**Instâncias por localização na rede, nunca por nome** (decisão do autor). Cada Gateway, Downloader e Barrel arranca com o seu `host:port` (o cliente arranca sem argumentos). Chaves (lidas pela `Resources`, [resources.py](../backend/src/services/common/config/resources.py)): `GATEWAYS` e `BARRELS` (todas as instâncias de cada tipo). Toda a instância usa todas as do tipo com que fala: o Downloader tira URLs de todas as Gateways e escreve em todos os Barrels (ACK de todos), a Gateway pesquisa em todos os Barrels, o Barrel envia heartbeats a todas as Gateways e o cliente usa todas as Gateways. Não há pools nem atribuições `<host:port>.gateways`/`.barrels` (retirados a pedido do autor).

Definições lidas no arranque: `BARREL_DATA` (pasta dos índices), `LOG_DIR` (pasta dos logs), `WORKERS` (por Downloader), `BUFFER_SIZE` (páginas por worker), `GATEWAY_MAX_THREADS` (chamadas em simultâneo por Gateway), `MAX_QUEUE` (URLs à espera na fila de uma Gateway), `NEXT_URL_WAIT` (s), `HEARTBEAT_INTERVAL` (s), `BARREL_TIMEOUT` (s, chamadas gRPC a Barrels e Gateways), `FETCH_TIMEOUT` (s, download das páginas), `SYNC_INTERVAL` (s entre rondas do PeerSync), `MAX_RETRIES` (falhas seguidas que expulsam um Barrel de um Downloader), `PROBE_INTERVAL` (s entre sondagens a um Barrel expulso), `PAGE_SIZE` (Gateway e cliente, o mesmo valor), `MAX_QUERY_LENGTH`, `DISCONNECT_CHECK` (s), `BARREL_WAIT_MAX` (s) e `GATEWAY_RETRY` (s) do Worker, `MAX_WORDS`, `FETCH_RETRY_PAUSES` (lista de s) do `web`, `ROBOTS_TTL` (s) do `Robots`, `CALL_TIMEOUT` (s), `GATEWAY_ROUNDS`, `GATEWAY_PAUSE_MAX` (s), `ESCAPE_WAIT` (s) e `OPTION_LINE_WIDTH` do cliente, e ainda `MAX_TITLE`, `MAX_SNIPPET`, `USER_AGENT` e `FETCH_RETRY_CODES` do `web`, `MAX_TEXT` e `SYNC_BATCH` do Barrel, `MAX_URL_LENGTH` (Gateway, Downloader e Barrel, o mesmo valor em todos), `ROUND_GAP` (s) do `Publisher` e `LOG_MAX_BYTES`/`LOG_BACKUPS` do `start_logging`. Chegam às peças por argumento do construtor (`Gateway`, `Worker`, `Client`, `Publisher`, `PeerSync`, `KeyReader`, `clean_page`, `is_safe_url`, `start_logging`, `web.fetch`/`web.parse`), com o valor antigo por omissão (as constantes dos módulos, como `MAX_WORDS`, `BATCH` ou `ROUND_GAP`, são só esse valor por omissão: a verdade é o `.properties`).
  - **Regra do autor: TODAS as definições estão no `googol.properties`.** Qualquer número, tempo, limite ou texto que se possa afinar entra lá, não fica só como constante no código. Só ficam no código os valores que são o formato dos dados ou do protocolo, ou tabelas técnicas: `GROUPS` (256, o formato do índice e das impressões digitais), `DOWN` (conjuntos de códigos gRPC), `ASCII_PUNCTUATION` (como se escrevem os URLs), as tabelas de teclas do `KeyReader`, `STANDARD_FIELDS` do `JsonFormatter` e o texto do menu.
  - Faltar uma chave dá `KeyError`. Ao acrescentar uma, atualizar `googol.properties` e o README. Os testes que arrancam Barrels escrevem a configuração por `helpers.write_config`, que acrescenta as chaves do Barrel que nenhum teste varia (`BARREL_SETTINGS`): uma chave nova lida pelo `Barrel` entra aí.

**Listas relidas em runtime** (princípio 1): quem precisa de uma lista recebe uma função que a devolve no momento (`barrels`/`gateways` de `src/downloader.py` para o `Publisher` e os `Worker`, `barrels` de `src/gateway.py` para a `Gateway`, `gateways` de `src/client.py` para o `GatewayClient`; todas por `Resources`), nunca a lista. Os outros valores são lidos no arranque de cada processo.

## Convenções e armadilhas

- Só os RPCs declarados no `.proto` ficam acessíveis. Os Downloaders **não** são servidores (só clientes da Gateway e dos Barrels): nada remoto consegue mandá-los descarregar um URL arbitrário (SSRF) a não ser pela fila da Gateway.
- Canais/stubs gRPC são thread-safe: um stub por endereço (em `Gateway.barrels[addr].stub`, e via `Stubs` no `Publisher`, no `Worker` e no heartbeat do `Barrel`), partilhado pelas threads. Toda a chamada a outro processo leva `timeout`.
- Depois de editar `googol.proto`, correr `./src/stubs/proto/generate.sh` a partir de `backend/` (os `googol_pb2*.py` não vão para o git e o ruff ignora-os). Num clone novo é preciso corrê-lo antes de arrancar qualquer processo. Os imports gerados são `from stubs.proto import ...` (gerado com `-Isrc`).
- **Código por camadas** (preferência do autor), de baixo para cima: (1) componentes genéricos em `common/` que não sabem nada do domínio (config, stubs, backoff, threads, heartbeats); (2) a peça de negócio de cada serviço em `<serviço>/components/` (`Seen`, `BarrelInfo`, `Publisher`, `web.py`, `Index`); (3) `Gateway`/`Worker`/`Barrel`/`Client`, que só ligam as peças e guardam a política. Ao acrescentar código novo: se não sabe o que é um URL ou um Barrel, vai para `common/`; se sabe, para `components/`; a camada 3 não leva lógica que caiba numa peça. Uma classe por ficheiro. As dependências só apontam para baixo (a camada 1 nunca importa as 2 e 3; o que precisa de cima recebe-o por argumento: a classe do stub em `Stubs`, as funções de listas). O diagrama de dependências está no [README.md](../README.md).
- **Código simples e direto** (preferência do autor): sem `lambda`s, abstrações ou truques para encurtar. Preferir `if/else`, ciclos `while` e variáveis com nome claras, mesmo que fiquem mais linhas.
- Atalhos deliberados estão marcados com `# ponytail:` e o limite conhecido. Procurar com `grep -rn "ponytail:" backend --include="*.py"` antes de mexer.
- Validar URLs com `is_safe_url` em qualquer entrada: `Gateway._accept`, `IndexPage`/`Commit` nos Barrels, `web.fetch` (o worker não confia no que a Gateway lhe dá) e o filtro dos links em `web.parse`. O texto de páginas é guardado como **texto simples** (o `get_text` já tira as tags; `clean_text` tira caracteres de controlo): **não** se escapa HTML na entrada, escapa-se na saída (a Meta 2 tem de usar escape do template, sem `th:utext`/`innerHTML`). Limites gRPC: `Search` recusa queries com mais de `MAX_QUERY_LENGTH` (200) com `INVALID_ARGUMENT`; `Inlinks` ignora URLs inseguros; o Barrel descarta links inseguros e corta título/snippet a 300. Não bloqueia hosts privados/`localhost` (os testes usam páginas locais): SSRF para a rede interna não está tratado.
- **Logs:** nunca `print` no backend (só o `usage:` e o menu do cliente). Cada módulo faz `log = logging.getLogger(__name__)` e regista com os dados em `extra={...}` (`url`, `barrel`, `error`…; nunca chaves reservadas como `name`); só os pontos de entrada chamam `start_logging`. `log.exception` só para bugs (traceback); falhas esperadas são `warning`/`info`.
- **Shutdown com Ctrl+C:** os três pontos de entrada apanham `KeyboardInterrupt`. Gateway e Barrel fazem `server.stop(BARREL_TIMEOUT).wait()` (as chamadas em curso acabam; `NextUrl`/`WatchStats` são cortados); o Barrel fecha depois o `Index` (`Index.close()`, ZODB). O Downloader chama `Worker.stop()` em todos: cada worker acaba a ronda, tenta uma última entrega do buffer e regista `pages lost on shutdown` se sobrar alguma (perdem-se com o processo, como na limitação já conhecida). Ordem aconselhada ao parar tudo: Downloaders, Gateways, Barrels.
- **Sem espera ativa:** quem espera por trabalho bloqueia (`NextUrl` na `queue.Queue`) ou dorme até um instante conhecido (fim da pausa do `Backoff`). Nunca ciclos a perguntar sem dormir.
- **CI** ([.github/workflows/CI.yml](../.github/workflows/CI.yml)): em cada push para `main` corre `ruff check backend` e `ruff format --check backend` (regras em `backend/ruff.toml`, incluindo as docstrings). Um segundo job, `tests`, corre os testes (ver "Testes"). A documentação tem o seu próprio workflow (ver "Documentação"). Depois de mexer no código, correr `ruff format backend` e `ruff check backend` para não partir o build.
- **Testes** (pedido do autor): `backend/tests/<nome>.test.py`, `unittest` da biblioteca padrão (sem pytest), um ficheiro por componente ou requisito do enunciado (índice invertido, ordenação por ligações recebidas, páginas de 10, reliable multicast com ACK de todos, failover de Barrels e Gateways, estatísticas, URLs seguros, config relida em runtime…). `helpers.py` tem as fakes (stubs, `FakeContext`) e arranca Barrels reais em portas efémeras e um servidor Web local. **Correm sempre no CI** (job `tests` do [CI.yml](../.github/workflows/CI.yml)): um teste a falhar parte o build. Correr todos: `sh tests/run_all.sh` a partir de `backend/` (põe `PYTHONPATH=src`); um só: `PYTHONPATH=src .venv/bin/python tests/<nome>.test.py`. O nome tem pontos, por isso o `unittest discover` não os encontra: o `run_all.sh` corre um processo por ficheiro. Ao acrescentar um requisito ou componente, acrescentar o teste. Os testes seguem o padrão de docstrings (um resumo por teste).
- **Nunca fazer commits** (nem push): o autor faz os seus.
- Com um Barrel em baixo, os workers pausam os envios, enchem o buffer e depois deixam de pedir URLs (a fila da Gateway cresce): é o comportamento esperado, não um bug.

## Limitações conhecidas

- Um Barrel em baixo pára a indexação dos Downloaders até ser expulso (`MAX_RETRIES` falhas seguidas; ver a exceção ao princípio 2). Um Barrel atrasado (novo, reposto de um ficheiro antigo, expulso e de volta) só converge na ronda seguinte do PeerSync (até `SYNC_INTERVAL` s), e até lá uma pesquisa nele devolve menos resultados; só um que ainda não completou a primeira ronda é poupado (não envia heartbeats).
- A fila de URLs e o `Seen` vivem só na memória da Gateway (decisão do autor): perdem-se se ela reiniciar. Com várias Gateways, cada uma tem a sua fila e o seu `Seen`, por isso um URL pode ser descarregado uma vez por Gateway (os Barrels ignoram o repetido).
- Os URLs no buffer de um worker, ou a ser processados, perdem-se se o processo Downloader morrer (já saíram da fila e estão no `Seen`). Os links de uma página perdem-se se o `AddUrls` falhar nesse instante (`# ponytail:` no `Worker`).
- Uma página que um Barrel rejeita **sempre** com erro (um defeito do Barrel) bloqueia o buffer desse worker: fica a ser tentada a cada 30 s.
- Cada Barrel faz uma operação de cada vez (lock à volta da ligação ZODB): uma pesquisa espera por um `IndexPage`/`Commit`. `size()` e a contagem de inlinks percorrem as árvores (O(n)).
- Uma Gateway só usa um Barrel de `BARRELS` que lhe envie heartbeats (os Barrels enviam a todas as Gateways de `GATEWAYS`).
- Com a fila cheia (`MAX_QUEUE`) os links encontrados perdem-se: o crawl pode ficar incompleto. O `Seen` não tem limite. Falhas de rede ao descarregar (timeout, 403, 404…) são ignoradas como links mortos, não repetidas; só 502/503/504 são repetidos (`RETRY_PAUSES` em `web.py`: 2 repetições, após 1 s e 2 s).
- Uma expressão só é encontrada nas primeiras `MAX_WORDS` palavras de uma página. O tempo de indexação é por Gateway (só os URLs da sua fila) e um URL cujo worker morre fica em `queued_at` para sempre (`# ponytail:`).
- Não há cache de resultados na Gateway. O balanceamento é pelas chamadas em curso de cada Gateway: com várias Gateways, cada uma só conhece a sua própria carga.

## Auto-recuperação dos Barrels (PeerSync)

Reintroduzida a pedido do autor (tinha sido retirada para ser opcional). Como funciona e onde está:

- **Objetivo:** pôr iguais os Barrels que não receberam as páginas pelo reliable multicast (os novos, os repostos de um ficheiro antigo e os expulsos), sem números de sequência (o URL é a identidade da página). Faz dos Barrels réplicas que convergem.
- **Peça:** `PeerSync` em `barrel/components/peer_sync.py` (camada 2), arrancada pelo `Barrel` num `Loop` (`_sync_step`: uma ronda logo no arranque, depois a cada `SYNC_INTERVAL` s; a primeira ronda completa põe `Barrel.ready` e envia o primeiro heartbeat). `run()` devolve `True` se cada vizinho foi sincronizado ou não respondeu de todo (saltado até à ronda seguinte; um Barrel sozinho fica logo pronto) e `False` se a lista de vizinhos não se lê ou um vizinho falhou a meio. Sincroniza sempre com **todos** os de `BARRELS` (`Resources.every("barrels")`); puxa o que lhe falta, e como todos fazem o mesmo, ficam iguais. Um Barrel que não responde é saltado até à ronda seguinte; `run()` apanha `Exception` (uma exceção num `Loop` mata a thread).
- **Impressões digitais (anti-entropy, versão simples de uma Merkle tree):** os URLs **confirmados** dividem-se em `GROUPS` (256) grupos por `hash64(url) % 256`, com `hash64` = `blake2b` de 64 bits (`common/text/hash64.py`; igual em todas as máquinas; **nunca** o `hash()` do Python, que muda a cada arranque). A impressão digital de um grupo é o XOR dos hashes dos seus URLs, atualizada na mesma transação do `commit` (só quando o URL é novo: um XOR repetido desfaz-se). No `Index`: `groups` (grupo → `OOTreeSet` de urls) e `group_prints` (grupo → número), criados no arranque (e reconstruídos de `docs` num ficheiro antigo); métodos `fingerprints()`, `urls_in(group)`, `missing(urls)`, `pages(urls)` e `add(...)` (página já confirmada noutro Barrel: entra direto no índice, saltando o pendente).
- **RPCs no serviço `Barrel`:** `Fingerprints(Empty) → FingerprintsResponse{repeated uint64 groups}`, `GroupUrls(GroupRequest{int32 group}) → UrlList`, `GetPages(UrlList) → PageList{repeated Page pages}`.
- **Ronda contra outro Barrel:** pede as 256 impressões digitais; só nos grupos diferentes pede os URLs, filtra os que faltam (`missing`) e pede as páginas em lotes de `SYNC_BATCH` = 10 (`GetPages`; uma página pode ter 20 000 palavras, por isso 100 passaria os 4 MB do gRPC); cada uma passa por `clean_page` (um Barrel é alcançável por qualquer um) e entra com `add`.
- **Custo aceite:** um Barrel atrasado só converge na ronda seguinte (até `SYNC_INTERVAL` s), e até lá uma pesquisa nele devolve menos resultados. Uma caixa de saída por Barrel vizinho (*hinted handoff*) encurtaria o atraso.

## Entrega (enunciado)

ZIP no InforEstudante com o código, o relatório (MD/HTML/Javadoc/Sphinx/Docstrings, estrutura do enunciado §5.2) e um README com instruções de instalação/execução sem a presença dos alunos. Projetos que não compilem ou não executem não são avaliados.
