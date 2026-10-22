# CLAUDE.md

Guia para agentes e sessões futuras. Para instalação e execução ver [README.md](../README.md); o enunciado está em [docs/Enunciado_Meta_1.pdf](../docs/Enunciado_Meta_1.pdf).

## O que é

**Googol**: motor de pesquisa de páginas Web (Sistemas Distribuídos 2026/27, Meta 1). Crawler + índice invertido + pesquisa ordenada pelo número de ligações recebidas por cada página. Comunicação entre componentes por **RPC** (gRPC, contrato em `backend/src/stubs/proto/googol.proto`, à semelhança do tutorial `python/search` das aulas), com redundância e failover.

Estado: **Gateway** e **Downloaders** feitos. **Faltam**: Index Storage Barrels (com reliable multicast), cliente gRPC, stop words distribuídas (só grupos de 3), relatório (~1200 palavras) e o ZIP de entrega. A Meta 2 (Web em HTML/Spring + API REST externa) virá depois e vai usar a API gRPC do Gateway.

## Stack e requisitos

- Python 3.14 (venv em `backend/.venv`, ignorado pelo git).
- `grpcio` + `grpcio-tools` (RPC; `protobuf` vem como dependência), `beautifulsoup4` (parsing de HTML, equivalente ao jsoup do enunciado). Download do HTML com `urllib` da biblioteca padrão. Ver [backend/requirements.txt](../backend/requirements.txt).
- O venv tem os scripts `pip` com um caminho antigo: usar `backend/.venv/bin/python -m pip ...`.
- Todo o código, nomes e comentários em inglês; documentação em português.

## Estrutura

```text
backend/
  src/crawler.py               único ponto de entrada: lê o .env, cria Downloaders + Gateway, serve o Gateway por gRPC
  .env / .env.example          configuração (.env é ignorado pelo git; .env.example é o modelo)
  src/stubs/proto/googol.proto             contrato gRPC (serviços Gateway e Barrel); googol_pb2*.py são gerados por generate.sh e ignorados pelo git (src/stubs/proto/.gitignore)
  src/services/gateway/gateway.py          Gateway (servicer gRPC)
  src/services/common/                     CAMADA 1, componentes genéricos (não sabem o que é um URL ou um Barrel), uma classe por ficheiro, uma pasta por tema:
    flow/                                    level_queue.py (LevelQueue: fila thread-safe por níveis), backoff.py (Backoff: pausa exponencial)
    threads/                                 loop.py (Loop: a thread daemon de todo o backend), periodic.py (Periodic: Loop que corre uma função de X em X s),
                                             worker_pool.py (WorkerPool: pool elástica + recuperação), pool_worker.py (PoolWorker: a thread, process() por implementar)
    heartbeat/                               beat.py (Beat: quem envia), pulse.py (Pulse: último heartbeat), registry.py (Registry: Pulse de cada emissor, quem está vivo)
  src/services/downloader/components/      CAMADA 2: seen.py (Seen), url_queue.py (UrlQueue: LevelQueue que fala em URLs), publisher.py (Publisher: envia páginas aos Barrels),
                                             web.py (fetch/parse, sem threads nem gRPC), crawl_worker.py (CrawlWorker: PoolWorker, o que se faz a um URL)
  src/services/gateway/components/         CAMADA 2: barrel_info.py (BarrelInfo: stub + tempos de resposta; quem está vivo é do Registry)
  src/services/downloader/downloader.py    CAMADA 3: Downloader (a orquestradora: liga fila, pool, backoff e publisher; política de crawl), NÃO exposto por gRPC
  src/services/gateway/gateway.py          CAMADA 3: Gateway (liga dois Registry, os Barrels e o failover)
docs/                          enunciado
```

Não há `__init__.py`: `services`, `stubs` e as pastas dentro deles são *namespace packages* e `src/` é a raiz dos imports (`from services.gateway.gateway import Gateway`): arranca-se com `python src/crawler.py` a partir de `backend/` (o Python põe `src/` no `sys.path`; o `.env` fica em `backend/`).

## Arquitetura

Um só processo (`src/crawler.py`) com tudo o que é lógica própria. Os Barrels são processos externos, falados por gRPC.

```text
Cliente --gRPC--> Gateway --gRPC--> Barrels (réplicas do índice)
                    |                 ^
                    | objeto Python   | gRPC IndexPage
                    v                 |
              Downloaders (N orquestradoras, cada uma com workers) --> Web
```

- **Gateway** ([gateway.py](../backend/src/services/gateway/gateway.py)): única porta de entrada dos clientes, sem dados próprios. API gRPC: `Search(query, page)` (10 por página), `Inlinks(url)`, `IndexUrl(url)`, `Stats()`, `Health()` (devolve um `Struct`), `RegisterBarrel(address)`. Erros por `context.abort` (`UNAVAILABLE` com `no active barrels`).
  - Escolhe um Barrel começando num aleatório; se der `UNAVAILABLE`/`DEADLINE_EXCEEDED` (timeout de 5 s) retira-o da lista e tenta o seguinte; sem Barrels, `RuntimeError("no active barrels")`. Um Barrel retirado só volta com `register_barrel`.
  - Recolhe estatísticas: 10 pesquisas mais comuns, Barrels ativos com tamanho do índice e tempo médio de resposta em décimas de segundo.
  - **Heartbeats, não polling:** cada orquestradora chama `gateway.heartbeat(self, self.health())` a cada `HEARTBEAT_INTERVAL` s a partir do seu próprio ciclo (se morre ou bloqueia, fica em silêncio); o Gateway regista-as ao receber o primeiro (não recebe a lista no construtor, por isso o `Gateway` é criado antes dos `Downloader`) e dá uma por morta após 3 intervalos sem heartbeat (`silence_limit`) ou se reporta `healthy: False`. Os Barrels fazem o mesmo chamando `RegisterBarrel` (quem ainda não tiver enviado ao fim de 3 intervalos deixa de ser usado, também os de `BARRELS`). Uma thread `failover` só move filas: `index_url` só encaminha para as saudáveis e a fila de uma não saudável/silenciosa é movida para as outras (`drain()` → `requeue()`, que mantém o nível e ignora o dedupe, porque esses URLs já estão no `Seen`).
- **Downloader** ([downloader.py](../backend/src/services/downloader/downloader.py)): **um objeto = uma orquestradora**; N orquestradoras = N objetos (`ORCHESTRATORS`).
  - **Duas filas** por orquestradora, embrulhadas numa `UrlQueue` (`urls`, [url_queue.py](../backend/src/services/downloader/components/url_queue.py)), que por sua vez embrulha a `LevelQueue` genérica ([level_queue.py](../backend/src/services/common/flow/level_queue.py)) thread-safe (`put`/`get`/`drain`/`len`, quem a usa não toma lock nenhum; por dentro são `deque`s e usa a `Condition` `cond` do Downloader, que é re-entrante): a dos pedidos por utilizadores (`index_url` → `add_urls(..., user=True)`) é sempre esvaziada antes da dos links encontrados nas páginas; cada uma por ordem de chegada. A orquestradora espera por "worker livre **e** URL disponível" e tira o URL no mesmo lock (partilhar a `cond` é o que o torna atómico). `drain()`/`requeue()` trocam pares `(url, pedido_por_utilizador)`. Todas as orquestradoras partilham um `Seen` (criado no `crawler.py`) para um URL ser rastreado uma só vez; `#fragmento` é ignorado.
  - A thread orquestradora (um `Loop` cujo passo é `_dispatch`) é dona da fila de URLs (`urls`) e entrega cada URL a um worker do `WorkerPool` (`pool.submit`), e só tira o URL da fila quando já há um worker disponível (senão um pedido do utilizador ficava atrás de um URL já retido). O `WorkerPool` mantém pelo menos `MIN_WORKERS` workers, cria mais até `MAX_WORKERS` quando há URLs à espera e todos estão ocupados, e os workers acima do mínimo terminam após 5 s parados (`idle_timeout`). O Downloader só liga peças: `urls` (`UrlQueue`), `pool` (`WorkerPool` com `CrawlWorker`s: `workers`, `attempts`, `live`, `idle`; `recover()` devolve os URLs de workers mortos), `backoff` (`Backoff`: `wait`, `retry_at`, o recuo dos Barrels), `publisher` (`Publisher`: um stub por Barrel, `publish(page)`) e `beat` (`Beat.send_if_due`); `pool` e `backoff` são protegidos pela `Condition` `cond`; `idle` conta workers livres e ainda não prometidos a um URL.
  - O worker faz `fetch` → `parse` (BeautifulSoup) → `_publish` aos Barrels (`index_page`) → `add_urls` com os links encontrados, que voltam à fila da sua orquestradora (crawl recursivo). Auto-ligações (`#âncora`, link para a própria página) são descartadas em `parse`: só contam ligações vindas de *outras* páginas. Link morto: ignora. Nenhum Barrel aceita a página (inalcançável **ou a responder com erro**): ver "Falhas dos Barrels" abaixo.
  - **Falhas dos Barrels não são falhas do worker:** qualquer exceção ao falar com um Barrel (`_publish` apanha `Exception`) conta só como "não entregue". Se nenhum aceitar, o URL volta à frente da sua fila **sem contar tentativa**, o worker fica livre logo (não dorme) e a orquestradora pausa o despacho com recuo exponencial (`barrels_wait`: 1, 2, 4… até `BARREL_WAIT_MAX` = 30 s); acabada a pausa envia **um só** URL de teste (só quando todos os workers estão livres) e a primeira página aceite por um Barrel termina a pausa. Evita matar workers, perder URLs e voltar a descarregar páginas do site em ciclo. Enquanto está em pausa o Downloader continua `healthy`; `health()["barrels_wait"] > 0` indica-o.
  - **Recuperação de workers:** a orquestradora guarda em `current` o URL que cada worker está a processar. Se um worker morrer ou falhar (uma exceção inesperada termina a thread), a orquestradora nota-o em até `CHECK_EVERY` s (acorda de 1 em 1 s), devolve o URL à frente da fila de onde veio (`put(..., front=True)`, mantendo a prioridade) e repõe workers até `MIN_WORKERS`. Um URL que mata o worker `MAX_ATTEMPTS` (3) vezes é largado (`attempts`). Link morto e HTML inválido não são falhas: são ignorados (`skip`).
  - `health()` devolve o estado da orquestradora e de cada worker (`idle`/`busy`/`stuck`/`dead`). Não saudável se a orquestradora morreu, há um worker morto (só até ser recuperado) ou todos os workers estão presos já no `MAX_WORKERS`.
- **Contrato dos Barrels** (ainda por implementar, é o que Gateway e Downloader chamam):
  - `search(terms: list[str]) -> list[dict]`: `{url, title, snippet}`, já ordenado por ligações recebidas (desc), todos os termos presentes.
  - `inlinks(url) -> list[str]`, `size() -> int`.
  - `index_page(page: dict)`: `{url, title, snippet, words, links}` (`words` = palavras únicas em minúsculas).

## Configuração

Só via `.env` (variáveis de ambiente reais têm prioridade): `GATEWAY_HOST`, `GATEWAY_PORT`, `BARRELS` (`host:port` separados por vírgula), `ORCHESTRATORS`, `MIN_WORKERS`, `MAX_WORKERS`, `STUCK_AFTER` (s), `HEARTBEAT_INTERVAL` (s, heartbeats de orquestradoras e Barrels), `BARREL_TIMEOUT` (s, chamadas gRPC aos Barrels, no Gateway e nos workers), `FETCH_TIMEOUT` (s, download das páginas). Faltar uma chave dá `KeyError`. Ao acrescentar uma, atualizar `.env`, `.env.example` e `crawler.py`.

## Convenções e armadilhas

- Só os RPCs declarados no `.proto` ficam acessíveis; o resto é Python interno. O `Downloader` não é servido de propósito (o `_fetch` seria um SSRF remoto): fala-se com ele por objeto, dentro do processo.
- Canais/stubs gRPC são thread-safe: um `BarrelStub` por Barrel (em `Gateway.barrels[addr].stub` e no `Downloader.publisher.stubs`), partilhado pelas threads. Toda a chamada a um Barrel leva `timeout=BARREL_TIMEOUT`.
- Depois de editar `googol.proto`, correr `./src/stubs/proto/generate.sh` a partir de `backend/` (os `googol_pb2*.py` não vão para o git e o ruff ignora-os). Num clone novo é preciso corrê-lo antes de arrancar o `src/crawler.py`. Os imports gerados são `from stubs.proto import ...` (gerado com `-Isrc`).
- **Código por camadas** (preferência do autor), de baixo para cima: (1) componentes genéricos em `common/` que não sabem nada do domínio (filas, threads, pool, backoff, heartbeats); (2) a peça de negócio de cada serviço em `<serviço>/components/`, que embrulha a de baixo (`UrlQueue` sobre `LevelQueue`, `CrawlWorker` sobre `PoolWorker`, `Publisher`, `web.py`); (3) `Downloader`/`Gateway`, que só ligam as peças e guardam a política. Ao acrescentar código novo: se não sabe o que é um URL ou um Barrel, vai para `common/`; se sabe, para `components/`; o `Downloader`/`Gateway` não leva lógica que caiba numa peça. Uma classe por ficheiro. As dependências só apontam para baixo (a camada 1 nunca importa as 2 e 3; o que precisa de cima recebe-o por argumento: a fábrica do `WorkerPool`, o `callback` do `Beat`). O diagrama de dependências está no [README.md](../README.md). Os Barrels (por fazer) devem seguir o mesmo: `barrel/components/` por cima do que já existe em `common/`.
- **Código simples e direto** (preferência do autor): sem `lambda`s, abstrações ou truques para encurtar. Preferir `if/else`, ciclos `while` e variáveis com nome claras, mesmo que fiquem mais linhas.
- Atalhos deliberados estão marcados com `# ponytail:` e o limite conhecido. Procurar com `grep -rn "ponytail:" backend --include="*.py"` antes de mexer.
- Validar URLs (só `http`/`https`) em qualquer entrada: Gateway e `Downloader.add_urls`.
- **CI** ([.github/workflows/CI.yml](../.github/workflows/CI.yml)): em cada push para `main` corre `ruff check backend` e `ruff format --check backend` (regras em `backend/ruff.toml`). Antes de fazer commit, correr `ruff format backend` e `ruff check backend` para não partir o build.
- **Sem testes de unidade no repo**, por decisão do autor (foram removidos). Não os voltar a criar sem pedido. Para verificar, usar scripts descartáveis fora do repo (scratchpad) ou arrancar o `src/crawler.py` e chamar o Gateway com `googol_pb2_grpc.GatewayStub(grpc.insecure_channel("localhost:9090"))`.
- Sem Barrels acessíveis (ou só com erros), os Downloaders pausam e testam com um URL de cada vez, com recuo até 30 s: é o comportamento esperado, não um bug. As falhas externas nunca matam workers nem contam como tentativa; **não reintroduzir `sleep` + novo download no worker**, é o que fazia as falhas dos Barrels virarem um ciclo de pedidos ao site.

## Limitações conhecidas

- Envio dos Downloaders aos Barrels é um *one-to-many* simples: se só alguns Barrels estiverem ativos, as réplicas divergem. O reliable multicast do enunciado substitui isto.
- O `Seen` (dedupe) vive em memória e não tem limite. Um URL já em fila como `FOUND` não sobe de nível se um utilizador o pedir depois: `index_url` devolve `False`.
- Se a thread **orquestradora** morre perde-se o URL que já tinha retirado da fila (só o Gateway a deteta, por `health()`). Um worker **preso** mas vivo não tem o URL recuperado (podia acabar mais tarde e duplicar); só é sinalizado `stuck`. Falhas de rede ao descarregar (timeout, 5xx) são ignoradas como links mortos, não repetidas. Até 3 intervalos depois de uma orquestradora falhar, o Gateway pode ainda enviar-lhe URLs; são recuperados quando a sua fila é movida (`failover`). Lock: o `heartbeat` corre com o `cond` da orquestradora tomado, por isso o `Gateway.lock` nunca pode ser mantido enquanto se chama um Downloader.
- Os Barrels ainda não existem, logo ainda ninguém envia o seu heartbeat (`RegisterBarrel` periódico): o Barrel tem de o fazer, senão o Gateway deixa de o usar 3 intervalos após o arranque. Os Downloaders têm a lista de Barrels fixa (`BARRELS`) e não usam os heartbeats.
- Uma página que os Barrels rejeitam **sempre** com erro (um defeito do Barrel) bloqueia o despacho dessa orquestradora, porque os erros dos Barrels não contam tentativas: fica a ser testada a cada 30 s até o Barrel ser corrigido. É o preço de nunca perder URLs; um limite de tentativas só para erros dos Barrels resolveria.
- Estatísticas são pedidas pelo cliente (*pull*); o enunciado quer atualização só quando há alterações (exigiria callbacks).
- Não há cache de resultados no Gateway.
- As filas dos Downloaders e o `Seen` vivem só em memória: se o processo morre perde-se o crawl em curso (o failover só cobre threads, não o processo).

## Ideia opcional (futuro, ainda não decidida): persistir filas e estados

Só implementar se o autor pedir. Discutido e decidido até aqui:

- **Objetivo:** filas e estados sobreviverem a um reinício, serem carregados no arranque e limpos/gravados com finalização graciosa (`SIGINT`/`SIGTERM`).
- **Escolha recomendada: snapshot em JSON** de um ficheiro, não sqlite nem mmap. Uma peça nova (`Snapshot`, `save()`/`load()`, ~40 linhas); `LevelQueue`, `UrlQueue` e `Seen` ficam, só ganham exportar/repor estado.
  - Arranque: `load()` se o ficheiro existir. Um `Periodic` (já existe em `common/threads/`) grava de X em X s (`SNAPSHOT_INTERVAL`, ~15 s, mais o caminho do ficheiro no `.env`). Encerramento: parar o despacho, esperar pelos workers, gravar uma última vez (o `Loop` precisa de um `stop()`).
  - Escrita atómica: ficheiro temporário + `os.replace`. JSON e não pickle (os URLs são strings; `pickle.load` executa código).
  - Os URLs em curso nos workers (`pool.current`) gravam-se como `queued` à frente da fila (*at-least-once*).
  - **Consistência:** copiar o `Seen` **primeiro** e as filas depois, sob lock, e escrever fora dele. O pior caso é um URL na fila e não no `Seen` (download repetido); o inverso perdia-o para sempre.
  - Custos aceites: um crash perde no máximo X s de descobertas (voltam a ser encontradas); cada gravação é O(n) no tamanho do `Seen`.
- **Porque não sqlite:** obrigava a reescrever `Seen`/`UrlQueue`/`LevelQueue` em SQL, a escolher entre `check_same_thread=False` + lock próprio (um segundo lock ao lado do `cond`, e o `heartbeat` já corre com o `cond` tomado) ou uma ligação por thread, a tornar o "worker livre e tirar o URL" numa transação dentro do `cond`, e a lidar com esquema, `front=True` (`MIN(seq) - 1`) e ficheiros `-wal`/`-shm`. Só compensa com milhões de URLs ou se perder X s de descobertas custar caro; nessa altura migrar (deixar um `# ponytail:` no `Snapshot`).
- **Porque não mmap:** ficheiro de tamanho fixo, registos de tamanho variável, registos truncados num crash (checksums), remover do meio (`drain`/`requeue`) e várias threads; o desempenho não é o gargalo (é a rede).
- **Por decidir:** no encerramento gracioso, **(a)** manter o ficheiro e retomar no próximo arranque (recomendado) ou **(b)** apagá-lo (só um crash deixaria estado). E o valor de `SNAPSHOT_INTERVAL`.
- **Efeito nos Barrels:** um URL em curso num crash é descarregado e publicado outra vez, por isso `index_page` tem de ser idempotente (substituir a página, não duplicar).

## Entrega (enunciado)

ZIP no InforEstudante com o código, o relatório (MD/HTML/Javadoc/Sphinx/Docstrings, estrutura do enunciado §5.2) e um README com instruções de instalação/execução sem a presença dos alunos. Projetos que não compilem ou não executem não são avaliados.
