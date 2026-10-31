# Googol: motor de pesquisa de páginas Web

[![CI](https://github.com/CarlossOliveira/Googol/actions/workflows/CI.yml/badge.svg)](https://github.com/CarlossOliveira/Googol/actions/workflows/CI.yml)
[![Docs](https://github.com/CarlossOliveira/Googol/actions/workflows/docs.yml/badge.svg)](https://carlossoliveira.github.io/Googol/)
[![Python 3.14](https://img.shields.io/badge/python-3.14-blue.svg)](https://www.python.org/)

Projeto de Sistemas Distribuídos 2026/27, Meta 1. Um motor de pesquisa com crawler automático e pesquisa sobre um índice invertido, em arquitetura distribuída com RPC (gRPC), redundância e failover. O enunciado está em [docs/Enunciado_Meta_1.pdf](docs/Enunciado_Meta_1.pdf).

> **Estado:** Gateway (com balanceamento de carga entre Barrels), Downloaders, Index Storage Barrels (persistentes, com reliable multicast e sincronização entre réplicas) e cliente implementados. Em falta: stop words distribuídas.

## Arquitetura

```mermaid
flowchart LR
    C["Cliente<br/>src/client.py<br/>menu de texto"]
    subgraph GW["Gateways · src/gateway.py"]
        G["Gateway<br/>fila única de URLs + Seen (FIFO com teto)<br/>cache de robots.txt (não descarrega nada)<br/>uma thread por chamada"]
    end
    subgraph DL["Downloaders · src/downloader.py"]
        W["Workers (threads)<br/>download + parse<br/>Outbox: buffer · threads Publisher entregam"]
    end
    subgraph BR["Barrels · src/barrel.py"]
        B["Barrel<br/>índice invertido em ZODB<br/>pendentes → commit"]
    end
    WEB[("Web")]
    CFG[/"googol.properties<br/>Gateways e Barrels por host:port<br/>(relido em runtime)"/]

    C -- "gRPC: IndexUrl, Search,<br/>Inlinks, WatchStats" --> G
    G -- "gRPC: Search, Inlinks, Size, Known<br/>(o Barrel menos ocupado, failover)<br/>SearchStats, Size (a todos, para as estatísticas)" --> B
    B -- "gRPC: RegisterBarrel<br/>(heartbeat)" --> G
    B -- "gRPC: Fingerprints, GroupUrls,<br/>GetPages (PeerSync)" --> B
    W -- "gRPC: NextUrl (bloqueante), AddUrls, Indexed,<br/>GetRobots e PublishRobots (robots.txt)" --> G
    W -- "gRPC: 1. IndexPages → ACK de todos<br/>2. CommitPages a todos (em lote)" --> B
    W -- "HTTP GET (páginas e robots.txt)" --> WEB
    CFG -. "lido por todos" .-> GW
    CFG -.-> DL
    CFG -.-> BR
```

| De → para                | Chamadas                                                          | Para quê                                                                                          |
| ------------------------- | ----------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| Cliente → Gateway        | `IndexUrl`, `Search`, `Inlinks`, `WatchStats`             | As opções do menu; failover para a Gateway seguinte (também a meio do stream das estatísticas) |
| Worker → Gateway         | `NextUrl` (bloqueia com a fila vazia), `GetRobots`, `PublishRobots`, `AddUrls`, `Indexed` | Ir buscar trabalho, ler o `robots.txt` do site à Gateway (e publicá-lo se o site é novo), devolver os links encontrados, avisar que uma página ficou pesquisável |
| Worker → Barrels         | `IndexPages` → ACK, depois `CommitPages` (várias páginas por chamada, a todos os Barrels ao mesmo tempo) | Reliable multicast: as páginas só ficam pesquisáveis com o ACK de todos                             |
| Gateway → um Barrel      | `Search`, `Inlinks`, `Size`, `Known`                                 | Responder ao cliente: o Barrel menos ocupado primeiro, com failover para outro; `Known` diz quais dos URLs que o `Seen` esqueceu já estão indexados                                               |
| Gateway → todos os Barrels | `Size`, `SearchStats`                                              | Montar as estatísticas: os Barrels guardam as pesquisas que serviram e o tempo que levaram; a Gateway pergunta a todos e soma                       |
| Barrel → Gateways        | `RegisterBarrel`                                                | Heartbeat (só depois do primeiro sync): sem ele durante 3 intervalos, o Barrel deixa de ser usado                               |
| Worker → Web             | HTTP `GET`                                                      | Descarregar as páginas e, para um site novo, o seu `robots.txt`                                  |

Quatro tipos de processo, cada um com quantas instâncias se quiser: `src/gateway.py`, `src/downloader.py`, `src/barrel.py` e `src/client.py`.

| Componente                     | Função                                                                                                                                                                                                                                                                             |
| ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Gateway**              | Porta de entrada dos clientes. Faz o **balanceamento de carga** das pesquisas: escolhe o Barrel com menos chamadas em curso (empates pelo menor tempo médio de resposta) e faz failover para outro se falhar. Tem a **fila única de URLs** dos Downloaders (em memória) e o registo dos últimos URLs aceites (`Seen`, um FIFO com teto `MAX_SEEN`); um URL que já esqueceu é perguntado a um Barrel (`Known`), para nenhum ser descarregado duas vezes.                                |
| **Downloader**           | Um processo com `WORKERS` threads independentes, sem orquestrador. Cada worker pede um URL à Gateway, descarrega e analisa a página (BeautifulSoup), lê o `robots.txt` do site (primeiro a cache do Downloader, partilhada por todos os seus workers, depois a Gateway; se o site é novo, descarrega o `robots.txt` e publica-o na Gateway, que o guarda para todos os Downloaders), devolve à Gateway os links encontrados e põe a página no buffer da `Outbox`, que a entrega a todos os Barrels, em lotes e com threads próprias: o worker não espera pelos ACKs.            |
| **Index Storage Barrel** | Uma réplica do índice invertido, num processo próprio, guardada num ficheiro ZODB: cada passo entra numa só transação, por isso um crash nunca deixa uma página a meio. Só responde às pesquisas com páginas confirmadas (com commit), ordenadas por ligações recebidas. **Guarda as estatísticas das pesquisas que serviu** (cada pesquisa e o tempo que levou) no mesmo ficheiro, por isso sobrevivem a um reinício e todas as Gateways veem os mesmos números. Sincroniza-se com os outros Barrels (PeerSync) para ficar igual a eles. |
| **Cliente**              | Menu de texto (`src/client.py`): indexar um URL, pesquisar (10 resultados por página, várias páginas de cada vez), estatísticas e ligações para um URL. Usa a primeira das suas Gateways que responder e repete o pedido quando nenhuma responde.                                                          |

### Vista geral: partes, responsabilidades e fluxos

Cada cor é um fluxo; a legenda está a seguir ao diagrama. As **caixas tracejadas são threads**: o que está dentro de uma corre nessa thread (ou nessas threads, se houver vários exemplares). Os retângulos de um processo **fora** de uma caixa tracejada são objetos partilhados por essas threads, protegidos por locks.

```mermaid
flowchart LR
    subgraph CLIENTE["Processo Cliente (N instâncias)"]
        subgraph T_CL["thread do menu (1)"]
            CL["Client<br/>menu: indexar, pesquisar,<br/>estatísticas, ligações<br/>+ GatewayClient: failover entre Gateways"]
        end
    end

    subgraph GATEWAY["Processo Gateway (N instâncias)"]
        subgraph T_GW["threads gRPC: 1 por chamada, até GATEWAY_MAX_THREADS<br/>(cada NextUrl e cada WatchStats prende uma)"]
            GW["Gateway<br/>porta de entrada gRPC<br/>pesquisa + failover dos Barrels"]
        end
        SEEN["Seen<br/>últimos MAX_SEEN URLs aceites<br/>(FIFO com teto)"]
        Q["Fila única de URLs<br/>só em RAM, limite MAX_QUEUE"]
        BI["BarrelInfo<br/>carga e tempos de cada Barrel<br/>balanceamento"]
        HB["Registry<br/>heartbeats: Barrels vivos"]
        RB["Robots<br/>robots.txt publicados pelos Downloaders<br/>cache ROBOTS_TTL, a Gateway não descarrega nem lê nada"]
    end

    subgraph DOWNLOADER["Processo Downloader (N instâncias)"]
        subgraph T_WK["threads Worker × WORKERS"]
            WK["Worker<br/>pede URL, vê o robots.txt,<br/>descarrega, entrega a página à Outbox"]
            WEB["web.py<br/>fetch e parse do HTML<br/>(funções, na thread do Worker)"]
        end
        RC["RobotsCheck<br/>regras do robots.txt, uma cache para todos os workers<br/>ROBOTS_LOCAL_TTL, uma trava por site"]
        OUT["Outbox<br/>buffer de páginas, Backoff partilhado,<br/>expulsão e readmissão de Barrels"]
        subgraph T_PUB["threads Publisher × PUBLISHERS<br/>(+ 1 thread curta por Barrel em cada passo)"]
            PUB["Publisher<br/>tira um lote da Outbox, reliable multicast,<br/>chama os callbacks"]
        end
    end

    subgraph BARREL["Processo Barrel (N réplicas)"]
        subgraph T_RPC["threads gRPC: até 10, 1 por chamada"]
            BR["Barrel<br/>servicer gRPC"]
        end
        IDX["Index<br/>ZODB: índice invertido, inlinks, grupos, impressões digitais<br/>escritas: 1 ligação + lock · leituras: 1 ligação por chamada"]
        subgraph T_SYNC["thread sync (1)"]
            PS["PeerSync<br/>puxa as páginas em falta"]
        end
        subgraph T_HEART["thread heartbeat (1)"]
            HBT["heartbeat<br/>a cada HEARTBEAT_INTERVAL"]
        end
    end

    BR2["Outros Barrels<br/>réplicas que convergem"]
    SITE[("Sites Web<br/>páginas e robots.txt")]
    CFG["googol.properties<br/>Config relida em runtime<br/>GATEWAYS e BARRELS"]

    %% azul: indexar e descarregar
    CL -->|"IndexUrl"| GW
    GW -->|"_accept: valida, deduplica"| SEEN
    GW -->|"put_nowait"| Q
    WK -->|"NextUrl (bloqueia)"| GW
    WK -->|"allowed(url)"| RC
    RC -->|"GetRobots(url), só se o Downloader não conhece o site"| GW
    GW -->|"robots.txt do site"| RB
    RC -->|"site novo: GET /robots.txt"| SITE
    RC -->|"PublishRobots"| GW
    WK -->|"fetch · parse"| WEB
    WEB -->|"GET página"| SITE
    WK -->|"AddUrls: links novos"| GW
    GW -->|"URL que o Seen não conhece: Known"| BR

    %% verde: entrega com ACK de todos
    WK -->|"submit(página, callback)"| OUT
    PUB -->|"tira lotes"| OUT
    PUB -->|"1. IndexPages → ACK de TODOS (em paralelo)"| BR
    PUB -->|"2. CommitPages"| BR
    BR -->|"clean_page, add_pending, commit"| IDX
    PUB -->|"Indexed (callback, página pesquisável)"| GW

    %% laranja: pesquisa
    CL -->|"Search(query, página, nº de páginas)"| GW
    GW -->|"menos chamadas em curso"| BI
    BI -->|"Search"| BR
    BR -->|"interseção, ordem por inlinks"| IDX
    GW -.->|"as páginas pedidas, 10 resultados cada"| CL

    %% roxo: auto-recuperação
    BR -->|"arranca uma ronda a cada SYNC_INTERVAL"| PS
    PS -->|"Fingerprints, GroupUrls, GetPages"| BR2
    PS -->|"add das páginas em falta"| IDX

    %% vermelho: heartbeat e estatísticas
    HBT -->|"RegisterBarrel (heartbeat)"| GW
    GW -->|"quem está vivo"| HB
    CL -->|"WatchStats (stream)"| GW
    GW -->|"Size, SearchStats (as estatísticas de pesquisa vivem nos Barrels)"| BR

    %% cinzento: configuração
    CFG -.-> GW
    CFG -.-> WK
    CFG -.-> BR
    CFG -.-> CL

    %% cores dos fluxos (o número é a ordem da seta no texto acima)
    linkStyle 0,1,2,3,4,5,6,7,8,9,10,11,12 stroke:#1f77b4,stroke-width:2px
    linkStyle 13,14,15,16,17,18 stroke:#2ca02c,stroke-width:2px
    linkStyle 19,20,21,22,23 stroke:#ff7f0e,stroke-width:2px
    linkStyle 24,25,26 stroke:#9467bd,stroke-width:2px
    linkStyle 27,28,29,30 stroke:#d62728,stroke-width:2px
    linkStyle 31,32,33,34 stroke:#888888,stroke-width:1px,stroke-dasharray:4 3

    %% as threads: caixas tracejadas
    style T_CL fill:none,stroke:#555,stroke-width:2px,stroke-dasharray:6 4
    style T_GW fill:none,stroke:#555,stroke-width:2px,stroke-dasharray:6 4
    style T_WK fill:none,stroke:#555,stroke-width:2px,stroke-dasharray:6 4
    style T_PUB fill:none,stroke:#555,stroke-width:2px,stroke-dasharray:6 4
    style T_RPC fill:none,stroke:#555,stroke-width:2px,stroke-dasharray:6 4
    style T_SYNC fill:none,stroke:#555,stroke-width:2px,stroke-dasharray:6 4
    style T_HEART fill:none,stroke:#555,stroke-width:2px,stroke-dasharray:6 4
```

Legenda:

| Cor | Fluxo | O que acontece |
| --- | ----- | -------------- |
| 🔵 Azul | Indexar e descarregar | O cliente pede um URL, a Gateway valida-o, vê se já o conhece (no `Seen` e, se o esqueceu, num Barrel, com `Known`) e põe-no na fila, o Worker pede-o, o Worker lê o `robots.txt` do site (da cache do Downloader ou da Gateway, `GetRobots`; se o site é novo, é o próprio Worker que o descarrega e o publica na Gateway, `PublishRobots`), o Worker descarrega a página e devolve os links encontrados |
| 🟢 Verde | Entrega com ACK de todos | O Worker põe a página no buffer da Outbox e continua a descarregar; as threads Publisher tiram lotes da Outbox e entregam-nos aos Barrels, em lote (`IndexPages` e depois `CommitPages`, todos os Barrels ao mesmo tempo) e avisam a Gateway de que ficou indexada |
| 🟠 Laranja | Pesquisa | A Gateway escolhe o Barrel menos ocupado, que consulta o índice e devolve os resultados ordenados por ligações recebidas, uma ou várias páginas de uma só vez |
| 🟣 Roxo | Auto-recuperação (PeerSync) | Cada Barrel compara-se com os outros e puxa as páginas que lhe faltam |
| 🔴 Vermelho | Heartbeat e estatísticas | Os Barrels avisam a Gateway de que estão vivos; o cliente segue as estatísticas em tempo real, que a Gateway monta perguntando aos Barrels (são eles que guardam as pesquisas e os tempos) |
| ⚪ Cinzento tracejado | Configuração | Todos leem o `googol.properties`, relido em runtime |
| ▭ Caixa tracejada | Thread(s) | Uma thread, ou várias do mesmo tipo (`× WORKERS`, `× PUBLISHERS`, uma por chamada gRPC) |

### Pesquisa

As palavras de uma página e de uma pesquisa são separadas da mesma forma (letras, dígitos e `_`, em minúsculas). Uma pesquisa devolve as páginas que têm **todas** as palavras, em qualquer ordem e em qualquer sítio: `carlos OLIVEIRA` devolve páginas com `carlos` e `oliveira`, seguidas ou não. O índice invertido dá essas páginas pela interseção dos conjuntos de cada palavra (só contam as primeiras 20 000 palavras da página). Os resultados vêm ordenados pelo número de ligações recebidas de outras páginas, 10 por página.

Para haver menos chamadas, um pedido `Search` pode trazer várias páginas de uma vez (`page_count`) ou todas a partir de uma (`all`), numa lista só e com um único RPC ao Barrel; a Gateway corta o pedido a `MAX_SEARCH_PAGES` páginas, para a resposta ficar longe dos 4 MB do gRPC. O cliente pede `SEARCH_FETCH_PAGES` páginas de cada vez e guarda-as em memória: as setas só voltam a chamar a Gateway quando chegam a uma página que não tem.

### Fila de URLs e workers

- Os URLs pedidos pelos clientes (`IndexUrl`) e os links encontrados pelos workers (`AddUrls`) vão para o fim da mesma fila, se a Gateway ainda não os conhece: nem no `Seen` (os últimos `MAX_SEEN` URLs aceites; o mais antigo é esquecido quando enche) nem num Barrel (`Known`: um URL esquecido que já está indexado não volta à fila). Sem Barrel utilizável aceita-se tudo, porque um URL repetido é ignorado pelos Barrels. A fila entrega cada URL a um só worker. Tem um limite (`MAX_QUEUE`): cheia, os links encontrados são descartados (e esquecidos, por isso podem voltar a ser aceites mais tarde) e o `IndexUrl` de um cliente responde `RESOURCE_EXHAUSTED`.
- `NextUrl` **bloqueia** na Gateway enquanto a fila está vazia (sem espera ativa) e responde `""` ao fim de `NEXT_URL_WAIT` segundos, para o worker voltar a pedir.
- Um worker nunca morre por causa de um URL: um link morto ou um erro é registado e o worker passa ao seguinte.

### Reliable multicast (todos os ACKs)

Cada página passa por dois passos, enviados pelo worker a **todos** os Barrels (os de `BARRELS`):

1. `IndexPages`: o Barrel guarda as páginas como **pendentes** (não pesquisáveis), numa só transação; a resposta é o ACK.
2. Só se **todos** responderam, `CommitPages`: as páginas passam a ser pesquisáveis em todos.

Os Barrels são chamados ao mesmo tempo em cada passo (a entrega demora o tempo do mais lento, não a soma) e cada chamada leva até `PUBLISH_BATCH` páginas (e `PUBLISH_BATCH_BYTES`), o que poupa idas à rede e escritas no disco.

Se faltar um ACK (ou um commit), o estado é inconsistente e nada de novo fica pesquisável. A página fica no buffer da `Outbox` (partilhado pelos workers do Downloader) e as suas threads `PUBLISHERS` tentam outra vez, com pausas crescentes (1 s, 2 s, 4 s… até 30 s) que todas respeitam. Entretanto os workers continuam a descarregar para o buffer; quando enche (`BUFFER_SIZE` por worker), deixam de pedir URLs e dormem até uma página sair. Com os Barrels saudáveis o buffer também deixa os workers descarregar enquanto os ACKs chegam. Um lote que falha repete-se inteiro. Os dois passos podem ser repetidos sem efeito (uma página é identificada pelo seu URL), por isso tentar de novo é sempre seguro.

**Um Barrel em baixo pára a indexação dos Downloaders** (as pesquisas continuam, sobre o que já tem commit), mas só durante algum tempo: ao fim de `MAX_RETRIES` falhas seguidas (no máximo uma contada por `ROUND_GAP`, para os workers que falham juntos contarem como uma) o Downloader **expulsa** o Barrel e a indexação continua com os restantes. A cada `PROBE_INTERVAL` segundos pergunta-lhe o tamanho (`Size`) e, quando responde, o Barrel volta a receber páginas. Também se pode tirar o endereço de `BARRELS` à mão, com o sistema a correr. As páginas que o Barrel perdeu entretanto chegam-lhe pelo PeerSync.

### Recuperação e sincronização entre Barrels (PeerSync)

Um Barrel novo, reposto de um ficheiro antigo ou expulso por um Downloader não tem as páginas que os outros têm. Por isso cada Barrel faz, no arranque e a cada `SYNC_INTERVAL` segundos, uma ronda com cada um dos outros Barrels (todos os de `BARRELS`):

1. Os URLs confirmados dividem-se em 256 grupos (`hash64(url) % 256`, um hash de 64 bits igual em todas as máquinas, o `blake2b`). Cada grupo tem uma **impressão digital**, o XOR dos hashes dos seus URLs, guardada no ZODB na mesma transação do `commit`.
2. O Barrel pede as 256 impressões do vizinho (`Fingerprints`) e só nos grupos diferentes pede os URLs (`GroupUrls`). Filtra os que lhe faltam e pede essas páginas, 10 de cada vez (`GetPages`). Cada página entra com `Index.add`, que também promove uma página que ficou só pendente (ACK dado, `Commit` nunca recebido).
3. Como cada Barrel puxa dos outros o que lhe falta, todos convergem. O URL é a identidade da página e as páginas não mudam, por isso uma ronda pode ser repetida ou interrompida sem estragar nada. O que vem de outro Barrel é limpo como o que vem de um Downloader (URL seguro, texto sem caracteres de controlo, só links seguros).

O heartbeat de um Barrel só começa depois da primeira ronda completa (um vizinho que não responde conta como saltado até à ronda seguinte), por isso a Gateway não lhe manda pesquisas enquanto ele está a pôr-se em dia. Depois disso, se um Barrel vivo volta a ficar atrás dos outros (um que foi expulso e regressou, por exemplo), a Gateway **recusa as pesquisas e as ligações** com *"o sistema está a recuperar"* até os Barrels ficarem iguais (ver "Failover e heartbeats").

### Entrada e saída de Barrels

O `BARRELS` do `googol.properties` diz quem faz parte do sistema, e é relido em runtime:

- **Acrescentar** um endereço: as Gateways usam o Barrel a partir do primeiro heartbeat (que só sai depois de ele se sincronizar), os Downloaders passam a escrever nele e os outros Barrels passam a sincronizar com ele. Pode-se acrescentar o endereço antes ou depois de arrancar o processo.
- **Tirar** um endereço, com o Barrel ainda a correr: as Gateways deixam de lhe mandar pesquisas, os Downloaders deixam de lhe escrever, os outros Barrels deixam de sincronizar com ele, e o próprio Barrel **fica parado** (não envia heartbeats nem sincroniza). Se o listarem outra vez, tem de completar uma ronda de sync antes de voltar a ser usado.
- Um Barrel arrancado com um endereço que não está em `BARRELS` fica parado do mesmo modo.

O endereço compara-se como texto (`localhost:8001` e `127.0.0.1:8001` são diferentes): tem de ser igual ao que se passa a `src/barrel.py`. Se a lista `BARRELS` não se consegue ler, o Barrel não se desliga.

### Failover e heartbeats

- **Barrels:** a Gateway reparte as pesquisas pelos Barrels de `BARRELS` com heartbeat recente (**balanceamento de carga**): escolhe o que tem menos chamadas em curso e os empates vão ao de menor tempo médio de resposta, que começa a 0 para cada Barrel novo receber logo uma pesquisa (um Barrel lento tem chamadas pendentes mais tempo, por isso recebe menos). Se falhar a ligação, retira o Barrel e repete o pedido no seguinte. Os Barrels enviam um *heartbeat* a todas as Gateways (chamam `RegisterBarrel`) a cada `HEARTBEAT_INTERVAL` segundos; sem heartbeat durante 3 intervalos deixam de ser usados, e um Barrel retirado ou reiniciado volta com o heartbeat seguinte.
- **Sistema a recuperar:** a cada `CONSISTENCY_INTERVAL` s a Gateway compara as impressões digitais (`Fingerprints`) dos Barrels vivos. Uma diferença isolada é ignorada (os Barrels diferem por milissegundos sempre que uma página é confirmada); se duas verificações seguidas os encontram diferentes, `Search` e `Inlinks` respondem `UNAVAILABLE "system recovering"` até ficarem iguais. O cliente tenta as outras Gateways e repete (`GATEWAY_ROUNDS` voltas) e, se continuar assim, mostra "O sistema está a recuperar". As estatísticas continuam a funcionar, para se ver a recuperação.
- **Gateways:** um worker que não consegue falar com uma Gateway espera 1 s e passa à seguinte das suas.
- **Gateway:** `Health()` devolve `{healthy, barrels, queued}`.
- **Threads da Gateway:** cada chamada recebida tem uma thread nova, que termina quando a chamada acaba: respondida, ou porque quem chamou se desligou (um `NextUrl` à espera repara nisso em até 1 s). Nenhuma thread fica parada entre chamadas. No máximo `GATEWAY_MAX_THREADS` ao mesmo tempo; acima disso a chamada é recusada logo (`RESOURCE_EXHAUSTED`) e o cliente ou o worker passa à Gateway seguinte. Cada worker à espera de um URL ocupa uma thread, por isso o limite deve ficar bem acima do número de workers.
- **Cliente:** se uma Gateway não responde (ou não tem Barrels), passa à seguinte das suas; ao fim de `GATEWAY_ROUNDS` voltas, com pausas exponenciais (1 s, 2 s, 4 s… até `GATEWAY_PAUSE_MAX`), mostra o erro e volta ao menu. **Ctrl+C** no menu sai do cliente; dentro de uma opção (incluindo as estatísticas) volta ao menu.

### Timelines dos pedidos

A ordem dos pedidos gRPC nos três fluxos mais complexos. O tempo corre de cima para baixo; `par` são chamadas ao mesmo tempo.

#### Reliable multicast (um lote de páginas)

O worker entrega a página à `Outbox` e volta logo a descarregar; é uma thread de entrega (`PUBLISHERS`) que fala com os Barrels. As páginas só saem do buffer, e o `Indexed` só é dito, depois do commit em **todos**.

```mermaid
sequenceDiagram
    autonumber
    participant W as Worker
    participant G as Gateway
    participant O as Outbox (thread de entrega)
    participant B1 as Barrel 1
    participant B2 as Barrel 2

    W->>G: NextUrl (bloqueia até haver URL)
    G-->>W: url
    W->>W: robots.txt, fetch, parse
    W->>G: AddUrls (links da página)
    W->>O: submit(página, callback)
    Note over W,O: o worker volta a pedir URLs sem esperar pelos ACKs

    O->>O: tira até PUBLISH_BATCH páginas do buffer
    par passo 1 (a todos os Barrels de BARRELS, menos os expulsos)
        O->>B1: IndexPages (guarda como pendentes)
        B1-->>O: ACK
    and
        O->>B2: IndexPages (guarda como pendentes)
        B2-->>O: ACK
    end
    Note over O,B2: só com o ACK de todos se passa ao commit
    par passo 2
        O->>B1: CommitPages (passam a pesquisáveis)
        B1-->>O: OK
    and
        O->>B2: CommitPages (passam a pesquisáveis)
        B2-->>O: OK
    end
    O->>O: tira as páginas do buffer, acorda os workers
    O->>G: Indexed(url) (acorda os WatchStats da Gateway)

    rect rgb(255, 235, 235)
    Note over O,B2: se um Barrel não dá ACK ou commit
    O->>B2: IndexPages (sem resposta ou erro)
    O->>O: Backoff 1 s, 2 s, 4 s... até BARREL_WAIT_MAX
    O->>B1: IndexPages (o lote inteiro repete-se, é idempotente)
    O->>B2: IndexPages
    Note over O,B2: MAX_RETRIES falhas seguidas expulsam o Barrel, PROBE_INTERVAL depois a Outbox pergunta Size e readmite-o
    end
```

#### PeerSync (um Barrel a pôr-se em dia)

Corre no arranque e a cada `SYNC_INTERVAL` s, contra cada um dos outros Barrels. O primeiro heartbeat só sai depois da primeira ronda completa.

```mermaid
sequenceDiagram
    autonumber
    participant N as Barrel novo ou atrasado
    participant P as Barrel vizinho
    participant G as Gateway

    Note over N: _sync_step, só se o seu endereço está em BARRELS
    N->>P: Fingerprints
    P-->>N: 256 impressões digitais (XOR dos hash64 de cada grupo)
    N->>N: compara com as suas, 256 grupos

    loop só nos grupos diferentes
        N->>P: GroupUrls(grupo)
        P-->>N: URLs confirmados do grupo
        N->>N: missing(urls), is_safe_url
        loop lotes de SYNC_BATCH (10) páginas
            N->>P: GetPages(urls)
            P-->>N: páginas
            N->>N: clean_page, Index.add (uma transação por página)
        end
    end

    Note over N: um vizinho que não responde é saltado até à ronda seguinte
    N->>N: primeira ronda completa, ready
    N->>G: RegisterBarrel (heartbeat logo a seguir)
    Note over N,G: daí em diante, um heartbeat a cada HEARTBEAT_INTERVAL
    Note over N: dorme SYNC_INTERVAL e repete a ronda
```

#### Estatísticas em tempo real (`WatchStats`)

O stream ocupa uma thread da Gateway enquanto o cliente ouve. Só se envia uma mensagem quando as estatísticas mudam.

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente
    participant G as Gateway
    participant B1 as Barrel 1
    participant B2 as Barrel 2
    participant X as Pesquisa ou Indexed (esta Gateway)

    C->>G: WatchStats (stream, sem prazo)
    par estado atual
        G->>B1: Size, SearchStats
        B1-->>G: tamanho, pesquisas e tempos
    and
        G->>B2: Size, SearchStats
        B2-->>G: tamanho, pesquisas e tempos
    end
    G-->>C: mensagem 1 (soma dos Barrels)

    loop enquanto o cliente está ligado (is_active)
        G->>G: espera na Condition até DISCONNECT_CHECK (1 s)
        opt uma pesquisa ou um Indexed desta Gateway
            X->>G: _bump (version + notify_all, acorda logo)
        end
        G->>G: pausa até passarem STATS_INTERVAL s desde a última
        par pergunta aos Barrels (reaproveita respostas com menos de STATS_INTERVAL s)
            G->>B1: Size, SearchStats
            B1-->>G: resposta
        and
            G->>B2: Size, SearchStats
            B2-->>G: resposta
        end
        alt diferente da última mensagem
            G-->>C: nova mensagem
        else igual
            Note over G,C: nada é enviado
        end
    end

    rect rgb(255, 235, 235)
    Note over C,G: se a Gateway morre a meio
    G--xC: UNAVAILABLE
    C->>C: GatewayClient.watch passa à Gateway seguinte
    C->>G: WatchStats (outra Gateway, primeira mensagem é o estado completo)
    end
    C->>G: Ctrl+C, call.cancel() (a thread da Gateway termina em até 1 s)
```

## Requisitos

- Python 3.14 (outras versões 3.x recentes devem servir)
- Dependências em [backend/requirements.txt](backend/requirements.txt): `grpcio`, `grpcio-tools`, `protobuf`, `beautifulsoup4`, `ZODB` (e as suas dependências)

## Instalação

```bash
cd backend
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./src/stubs/proto/generate.sh      # gera o código gRPC a partir de src/stubs/proto/googol.proto
git config core.hooksPath .githooks   # (uma vez) volta a gerar o código gRPC sozinho depois de um pull ou commit que mude o .proto
```

### Automação (hooks e CI)

Os hooks de `.githooks/` e os workflows de `.github/workflows/` ligam-se e desligam-se **só** em [automation.config.yml](automation.config.yml), na raiz. Cada item é `{ enabled, config }` (um workflow é `{ enabled, jobs: { <id>: { enabled } } }`) e o leitor [scripts/automation_config.py](scripts/automation_config.py) valida o esquema: todas as chaves são obrigatórias, chave desconhecida é erro e `enabled` tem de ser `true`/`false` (`yes`/`no` não valem). Um ficheiro inválido faz o hook abortar e o CI falhar. O leitor precisa do PyYAML ([scripts/requirements.txt](scripts/requirements.txt)): o hook instala-o sozinho, com o Python do venv do projeto (ou o do sistema, se não houver venv), da primeira vez que falta; se a instalação falhar, diz o comando a correr à mão. Desligar um job salta também os que dependem dele por `needs`. `SKIP_GITHOOKS=1 git commit ...` salta os hooks uma vez. Os testes estão em `tests/automation_config.test.py` (`python tests/automation_config.test.py` a partir da raiz) e falham se um workflow tiver um job sem interruptor.

## Configuração (`backend/googol.properties`)

Um só ficheiro, já com valores que funcionam numa máquina: não é preciso configurar nada para arrancar. Formato `chave=valor`, comentários com `#` ou `!`. É relido enquanto o sistema corre: acrescentar, tirar ou mudar uma instância de sítio passa a contar sem reiniciar nada. As definições do fim são lidas quando cada processo arranca.

**Cada instância é identificada pela sua localização na rede, `host:port`**, e arranca com ela (ver "Execução"). A configuração diz que Gateways e Barrels existem, e cada instância usa sempre todas as do tipo com que fala:

```properties
# Instâncias: todas as Gateways e todos os Barrels
GATEWAYS=localhost:9090,localhost:9091
BARRELS=localhost:9101,localhost:9102,localhost:9105
```

| Quem        | Usa                                                                              |
| ----------- | -------------------------------------------------------------------------------- |
| Downloader  | Todas as Gateways (de onde tira URLs) e todos os Barrels (onde escreve, com ACK de todos) |
| Gateway     | Todos os Barrels onde pesquisa que lhe enviem heartbeats                         |
| Barrel      | Todas as Gateways (para onde envia heartbeats) e todos os outros Barrels (PeerSync) |
| Cliente     | Todas as Gateways                                                                |

| Definição             | Significado                                                                                                                                  | Exemplo  |
| ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- | -------- |
| `BARREL_DATA`         | Pasta (dentro de `backend/`) com um ficheiro de índice por Barrel                                                                         | `data` |
| `LOG_DIR`             | Pasta (dentro de `backend/`) com um ficheiro de logs JSON (uma linha por evento) por processo: `<tipo>-<host>-<porta>.jsonl`                | `logs` |
| `LOG_MAX_BYTES`       | Bytes de um ficheiro de logs antes de ser rodado                                                                                             | `10000000` |
| `LOG_BACKUPS`         | Ficheiros de logs rodados que se guardam ao lado do atual                                                                                    | `3`    |
| `WORKERS`             | Threads worker por processo Downloader                                                                                                       | `8`    |
| `BUFFER_SIZE`         | Páginas por worker que o Downloader guarda no buffer da `Outbox` (partilhado: `BUFFER_SIZE` × `WORKERS`) à espera de entrega; cheio, os workers deixam de pedir URLs | `20`   |
| `PUBLISHERS`          | Threads Publisher por Downloader que entregam as páginas da Outbox aos Barrels (a espera pelos ACKs não pára o crawl)                              | `4`    |
| `GATEWAY_MAX_THREADS` | Máximo de chamadas que uma Gateway atende ao mesmo tempo (uma thread cada); acima disso recusa e o cliente/worker passa à Gateway seguinte | `200`  |
| `MAX_QUEUE`           | Máximo de URLs à espera na fila de uma Gateway (limite rígido de memória); cheia, os links encontrados são descartados e o `IndexUrl` responde `RESOURCE_EXHAUSTED` | `100000` |
| `NEXT_URL_WAIT`       | Segundos que a Gateway segura um pedido de URL com a fila vazia                                                                              | `10`   |
| `HEARTBEAT_INTERVAL`  | Segundos entre heartbeats dos Barrels; 3 em falta = morto                                                                                    | `5`    |
| `BARREL_TIMEOUT`      | Segundos até uma chamada gRPC a um Barrel ou Gateway contar como falhada                                                                    | `5`    |
| `FETCH_TIMEOUT`       | Segundos até um servidor Web que não responde contar como link morto                                                                       | `10`   |

Limites e pausas (lidos no arranque de cada processo). Todas as definições estão no `googol.properties`; no código ficam só os valores que são o formato dos dados ou do protocolo (por exemplo, os 256 grupos do PeerSync):

| Definição              | Quem                | Significado                                                                                                              | Exemplo |
| ---------------------- | ------------------- | ------------------------------------------------------------------------------------------------------------------------ | ------- |
| `PAGE_SIZE`          | Gateway, cliente    | Resultados por página de uma pesquisa (a Gateway e o cliente têm de usar o mesmo valor)                                  | `10`  |
| `MAX_SEARCH_PAGES`   | Gateway             | Mais páginas que um `Search` devolve de uma vez (um pedido de mais páginas, ou de `all`, é cortado a este valor)         | `50`  |
| `MAX_SEEN`           | Gateway             | URLs que a Gateway se lembra de ter aceitado (FIFO: esquece os mais antigos). Um URL esquecido que volta é perguntado a um Barrel | `1000000` |
| `KNOWN_BATCH`        | Gateway, Barrel     | Mais URLs numa chamada `Known` da Gateway a um Barrel (o Barrel recusa mais com `INVALID_ARGUMENT`)                      | `500` |
| `SEARCH_FETCH_PAGES` | cliente             | Páginas que o cliente pede em cada chamada `Search` e guarda em memória (as setas só chamam a Gateway ao passar do que tem) | `5`   |
| `MAX_QUERY_LENGTH`   | Gateway             | Maior pesquisa aceite, em caracteres (uma maior é recusada com `INVALID_ARGUMENT`)                                       | `200` |
| `MAX_URL_LENGTH`     | Gateway, Downloader, Barrel | Maior URL aceite, em caracteres (todos os processos têm de usar o mesmo valor)                                   | `2048` |
| `DISCONNECT_CHECK`   | Gateway             | Segundos entre as verificações de que o worker (`NextUrl`) ou o cliente (`WatchStats`) ainda está ligado                | `1`   |
| `BARREL_WAIT_MAX`    | Downloader          | Maior pausa, em segundos, entre tentativas de entrega enquanto um Barrel não responde                                  | `30`  |
| `GATEWAY_RETRY`      | Downloader          | Segundos que um worker espera depois de uma Gateway não responder (ou de um erro inesperado)                            | `1`   |
| `MAX_WORDS`          | Downloader          | Palavras de uma página que se guardam (e onde uma pesquisa as encontra); mantém a página abaixo dos 4 MB do gRPC      | `20000` |
| `FETCH_RETRY_PAUSES` | Downloader          | Pausas, em segundos, entre as tentativas de um download com erro temporário do servidor (502/503/504); vazio = sem repetições | `1,2` |
| `MAX_TITLE`          | Downloader          | Caracteres do título de uma página que se guardam                                                                        | `200` |
| `MAX_SNIPPET`        | Downloader          | Caracteres da citação (snippet) de uma página que se guardam                                                             | `200` |
| `MAX_TEXT`           | Barrel              | Caracteres de título e de snippet que um Barrel guarda, venha a página de um Downloader ou de outro Barrel              | `300` |
| `FETCH_RETRY_CODES`  | Downloader          | Códigos de erro HTTP tratados como temporários (repetidos segundo `FETCH_RETRY_PAUSES`); os outros são link morto         | `502,503,504` |
| `USER_AGENT`         | Downloader          | `User-Agent` enviado aos servidores Web (e o que as regras do `robots.txt` são lidas para)                               | `Mozilla/5.0 (...)` |
| `ROBOTS_TTL`         | Gateway             | Segundos que a Gateway guarda o `robots.txt` de um site (publicado pelos Downloaders); passado o prazo, um worker descarrega-o e publica-o outra vez | `3600` |
| `ROBOTS_LOCAL_TTL`   | Downloader          | Segundos que o Downloader (todos os seus workers partilham a cache) guarda as regras do `robots.txt` de um site antes de voltar a perguntar à Gateway (menor que `ROBOTS_TTL`) | `300` |
| `STATS_INTERVAL`     | Gateway             | Segundos mínimos entre duas mensagens das estatísticas em tempo real (`WatchStats`) e durante quanto tempo se reaproveitam o tamanho e as estatísticas de pesquisa de um Barrel; 0 = sem limite | `1` |
| `CONSISTENCY_INTERVAL` | Gateway           | Segundos entre duas verificações de que os Barrels vivos têm as mesmas páginas; duas seguidas com diferenças recusam `Search` e `Inlinks` com "sistema a recuperar"; 0 = verifica em cada pedido | `2` |
| `SEARCH_STATS_TOP`   | Barrel              | Quantas das pesquisas mais comuns um Barrel devolve em `SearchStats` (a Gateway soma as de todos e mostra as 10 primeiras) | `100` |
| `SEARCH_STATS_FLUSH` | Barrel              | Segundos entre as gravações das estatísticas de pesquisa no ficheiro do Barrel (também gravam ao parar com Ctrl+C; só escreve se mudaram) | `10`  |
| `PUBLISH_BATCH`      | Downloader          | Máximo de páginas por chamada de entrega aos Barrels (`IndexPages`/`CommitPages`)                                         | `10` |
| `PUBLISH_BATCH_BYTES` | Downloader         | Máximo de bytes de páginas (aproximado) por chamada de entrega; abaixo dos 4 MB do gRPC. Uma página maior vai sozinha       | `2000000` |
| `CALL_TIMEOUT`       | Cliente             | Segundos por chamada de um cliente a uma Gateway (uma pesquisa pode tentar vários Barrels)                              | `30`  |
| `GATEWAY_ROUNDS`     | Cliente             | Vezes que o cliente tenta todas as suas Gateways antes de mostrar o erro (pausas exponenciais: 1 s, 2 s, 4 s…)         | `5`   |
| `GATEWAY_PAUSE_MAX`  | Cliente             | Maior pausa, em segundos, entre duas voltas do cliente às suas Gateways                                                | `10`  |
| `ESCAPE_WAIT`        | Cliente             | Segundos que o cliente espera depois de um ESC pelo resto de uma seta; se não vier nada, foi a tecla Esc (aumentar em ssh lento) | `0.05` |

Definições da recuperação de Barrels (lidas no arranque de cada processo):

| Definição          | Significado                                                                                                                  | Exemplo |
| ------------------ | ---------------------------------------------------------------------------------------------------------------------------- | ------- |
| `SYNC_INTERVAL`  | Segundos entre as rondas em que um Barrel vai buscar aos outros as páginas que lhe faltam (PeerSync)                         | `30`  |
| `SYNC_BATCH`     | Páginas que um Barrel pede a outro de cada vez (e que responde de cada vez); todos os Barrels têm de usar o mesmo valor    | `10`  |
| `SYNC_PROBE_TIMEOUT` | Segundos que um Barrel espera pela primeira pergunta de uma ronda (`Fingerprints`): um vizinho em baixo custa isto, não o `BARREL_TIMEOUT` | `2`   |
| `RECONNECT_BACKOFF` | Segundos entre tentativas de religar a um processo em baixo (todos os tipos). Sem isto o gRPC espera cada vez mais, até 120 s | `1`   |
| `MAX_RETRIES`    | Falhas seguidas (no máximo uma contada por `ROUND_GAP`) ao fim das quais um Downloader expulsa um Barrel                    | `5`   |
| `ROUND_GAP`      | Segundos: falhas de um Barrel mais juntas do que isto contam como uma (os workers de um Downloader falham juntos)           | `1`   |
| `PROBE_INTERVAL` | Segundos entre as sondagens com que um Downloader vê se um Barrel expulso já voltou                                         | `30`  |

## Execução

A partir de `backend/`, cada comando no seu terminal (a ordem não importa):

```bash
.venv/bin/python src/barrel.py localhost:9101
```

```bash
.venv/bin/python src/barrel.py localhost:9102
```

```bash
.venv/bin/python src/gateway.py localhost:9090
```

```bash
.venv/bin/python src/downloader.py localhost:9301
```

```bash
.venv/bin/python src/client.py
```

O `host:port` de cada processo é a sua localização na rede e a forma como a configuração o identifica. Gateways e Barrels ficam à escuta nessa porta em todas as interfaces e têm de estar em `GATEWAYS`/`BARRELS`. Os Downloaders não ficam à escuta: o endereço só os identifica (no nome do ficheiro de logs). O cliente arranca sem argumentos e usa todas as Gateways. O índice de cada Barrel fica em `backend/data/` (fora do git) e é recuperado quando o Barrel volta a arrancar. Podem correr vários `src/downloader.py`, em várias máquinas: partilham a fila da Gateway.

## Documentação

A documentação do código é gerada a partir das docstrings (padrão Google, obrigatório: o CI falha se faltar alguma) e
publicada no GitHub Pages a cada push para `main`: **https://carlossoliveira.github.io/Googol/**. Tem a API de cada
módulo, o contrato gRPC, o grafo de dependências entre módulos (por camada) e os diagramas de classes, todos gerados
do código atual.

Para a gerar localmente (a partir de `backend/`, com o venv do projeto):

```bash
.venv/bin/python -m pip install -r docs/requirements.txt
```

```bash
./docs/build.sh
```

O site fica em `backend/docs/_build/site/index.html`. Para a ver com pesquisa e navegação a funcionar, servi-lo com `.venv/bin/python -m http.server -d docs/_build/site`.

| Ficheiro                       | O que é                                                                                   |
| ------------------------------ | ------------------------------------------------------------------------------------------ |
| `backend/mkdocs.yml`         | Configuração do MkDocs (tema Material, mkdocstrings com docstrings Google, Mermaid)      |
| `backend/docs/build.sh`      | Gera o código gRPC, as páginas da API, os diagramas e o site (`mkdocs build --strict`) |
| `backend/docs/deps.py`       | O grafo de `import`s entre módulos, agrupado por camada (Mermaid)                       |
| `backend/docs/api_pages.py`  | Uma página por módulo, mais o índice da API                                             |
| `backend/docs/pages/`        | As páginas escritas à mão (início, arquitetura, pontos de entrada, contrato)           |
| `.github/workflows/docs.yml` | O CD: gera o site e publica-o no GitHub Pages                                              |

Configuração única no GitHub: **Settings → Pages → Build and deployment → Source: GitHub Actions**.

## API da Gateway (gRPC)

O contrato está em [backend/src/stubs/proto/googol.proto](backend/src/stubs/proto/googol.proto) (serviços `Gateway` e `Barrel`). O código Python gerado (`googol_pb2*.py`) **não** é versionado (está no `backend/src/stubs/proto/.gitignore`): é gerado por `./src/stubs/proto/generate.sh`, a correr a partir de `backend/` depois da instalação e sempre que o `.proto` mudar.

```python
import grpc
from google.protobuf import empty_pb2

from stubs.proto import googol_pb2, googol_pb2_grpc

gateway = googol_pb2_grpc.GatewayStub(grpc.insecure_channel("localhost:9090"))
gateway.IndexUrl(googol_pb2.UrlRequest(url="https://www.uc.pt")).is_new        # True; ALREADY_EXISTS se o URL já é conhecido
gateway.Search(googol_pb2.SearchRequest(query="universidade", page=0)).results  # 10 resultados, mais ligações recebidas primeiro
gateway.Search(googol_pb2.SearchRequest(query="universidade", page=0, page_count=5)).results  # as 5 primeiras páginas (até 50 resultados) numa só chamada
gateway.Search(googol_pb2.SearchRequest(query="universidade", page=2, all=True)).results      # tudo a partir da página 2 (até MAX_SEARCH_PAGES páginas)
gateway.Inlinks(googol_pb2.UrlRequest(url="https://www.uc.pt")).urls           # páginas que ligam para este URL
gateway.Stats(empty_pb2.Empty())                                               # pesquisas mais comuns, Barrels e tempos
for s in gateway.WatchStats(empty_pb2.Empty()):                                # estatísticas: agora e a cada mudança
    print(s.indexed_pages)
gateway.Health(empty_pb2.Empty())                                              # estado de saúde
```

| Método                     | Devolve                                                                                                                                                                                                                                                           |
| --------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IndexUrl(url)`           | `is_new` (sempre `true`); erro `INVALID_ARGUMENT` se o URL é inválido (só `http`/`https`) e `ALREADY_EXISTS` se já é conhecido                                                                                                                         |
| `Search(query, page, page_count, all)` | `results`: lista de `{url, title, snippet}`, 10 por página, numa lista só: `page_count` páginas a partir de `page` (0 = só uma), ou todas a partir de `page` com `all`, até `MAX_SEARCH_PAGES`; uma lista mais curta que o pedido quer dizer que os resultados acabaram; páginas com todas as palavras, em qualquer ordem                                                                                                                                                    |
| `Inlinks(url)`            | `urls`: lista de URLs que ligam para `url`                                                                                                                                                                                                                    |
| `Stats()`                 | `{top_searches, barrels: [{address, size, avg_ds}], indexed_pages}`: `top_searches` soma as contagens de todos os Barrels (a Gateway não conta pesquisas), `avg_ds` é o tempo médio de resposta às pesquisas que o próprio Barrel mediu (décimas de segundo) |
| `WatchStats()`            | *stream* de `Stats`: as atuais de imediato e depois uma mensagem **só quando mudam** (uma pesquisa, uma página que fica pesquisável, um Barrel que entra ou sai, mesmo se a mudança veio de outra Gateway: a Gateway volta a perguntar aos Barrels a cada `DISCONNECT_CHECK` s e só envia se a resposta mudou), até o cliente cancelar                                                            |
| `Health()`                | `Struct` com `{healthy, barrels, queued}`                                                                                                                                                                                                                     |
| `RegisterBarrel(address)` | registo e heartbeat de um Barrel (chamar a cada `HEARTBEAT_INTERVAL` s)                                                                                                                                                                                         |
| `NextUrl()`               | o próximo URL da fila (para os workers); bloqueia até haver um, ou `""` ao fim de `NEXT_URL_WAIT` s                                                                                                                                                         |
| `GetRobots(url)`          | o `robots.txt` publicado para o site do URL (`known`, estado HTTP e texto); `known=false` se ninguém o publicou (ou expirou); a Gateway não o lê, quem aplica as regras é o worker; `INVALID_ARGUMENT` se o URL não é seguro |
| `PublishRobots(site, status, text)` | um worker publica o `robots.txt` que descarregou (estado HTTP e texto), para todos os Downloaders; um `5xx` não se guarda; `INVALID_ARGUMENT` para um site que não é `esquema://host[:porta]`, um estado fora de 100..599 ou um texto com mais de 500 KiB |
| `AddUrls(urls)`           | junta à fila os links encontrados que ainda não foram aceites (nem estão no `Seen` nem já indexados num Barrel)                                                                                                                                                                                                   |
| `Indexed(url)`            | um worker avisa que a página desse URL já é pesquisável (acorda os `WatchStats` da Gateway)                                                                                                                                                                         |

## API dos Index Storage Barrels (gRPC)

| Método             | Descrição                                                                                                                                                                |
| ------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Search(terms, offset, limit)` | páginas confirmadas com todas as palavras, em qualquer ordem, `{url, title, snippet}`, ordenadas por ligações recebidas (decrescente; empates por URL); só as `limit` a partir de `offset` (`limit` 0 = todas) |
| `Inlinks(url)`    | lista de URLs que ligam para `url`                                                                                                                                       |
| `Size()`          | número de páginas confirmadas                                                                                                                                            |
| `SearchStats()`   | as pesquisas que este Barrel serviu: `top_queries` (`{query, count}`, as `SEARCH_STATS_TOP` mais comuns), `search_seconds` (tempo total) e `searches` (quantas); a Gateway usa-os nas estatísticas |
| `Known(urls)`     | os desses URLs que já estão confirmados (a Gateway não os volta a pôr na fila); uma página só pendente não conta; `INVALID_ARGUMENT` se pedir mais de `KNOWN_BATCH` de uma vez |
| `IndexPage(Page)` | passo 1: guarda a página como pendente; responder é o ACK (também para uma página que já tem)                                                                         |
| `Commit(url)`     | passo 2: a página pendente fica pesquisável; `NOT_FOUND` se o Barrel nunca a recebeu                                                                                   |
| `IndexPages(PageList)` | passo 1 para várias páginas, numa só transação (o que os Downloaders usam)                                                                                           |
| `CommitPages(urls)` | passo 2 para várias páginas, tudo ou nada: `NOT_FOUND` (e nada fica pesquisável) se o Barrel nunca recebeu uma delas                                                      |

Entre Barrels (PeerSync, não são para os clientes):

| Método               | Descrição                                                                                                          |
| -------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `Fingerprints()`   | as 256 impressões digitais dos grupos de URLs confirmados (iguais = grupos iguais)                                 |
| `GroupUrls(group)` | os URLs confirmados de um grupo; `INVALID_ARGUMENT` se o grupo não está entre 0 e 255                              |
| `GetPages(urls)`   | as páginas inteiras desses URLs (as que não conhece são saltadas); `INVALID_ARGUMENT` se pedir mais de 10 de uma vez |

## Estrutura do código

```text
backend/
├── googol.properties                      # configuração (relida em runtime)
├── mkdocs.yml                             # site da documentação (MkDocs)
├── docs/                                  # build.sh, deps.py, api_pages.py e as páginas (pages/)
├── requirements.txt
├── data/                                  # índices dos Barrels (criada em execução, fora do git)
└── src/
    ├── gateway.py                        # arranque de uma Gateway
    ├── downloader.py                     # arranque de um Downloader (WORKERS threads)
    ├── barrel.py                         # arranque de um Barrel: python src/barrel.py host:port
    ├── client.py                         # arranque do cliente (menu de texto)
    ├── services/
    │   ├── common/                        # camada 1: componentes genéricos
    │   │   ├── config/                    #   Config (lê o .properties e relê-o quando muda), Resources (as Gateways e Barrels listados)
    │   │   ├── flow/                      #   Backoff
    │   │   ├── rpc/                       #   Stubs (um stub gRPC por endereço)
    │   │   ├── terminal/                  #   KeyReader (lê uma tecla, setas incluídas), LineInput (lê uma linha; ↑/↓ voltam às linhas anteriores)
    │   │   ├── text/                      #   words (como se separa um texto em palavras), hash64 (hash de 64 bits igual em todas as máquinas)
    │   │   ├── threads/                   #   Loop, Periodic, ThreadPerTask
    │   │   └── heartbeat/                 #   Pulse, Registry
    │   ├── gateway/
    │   │   ├── gateway.py                 # camada 3: Gateway (gRPC)
    │   │   └── components/                # camada 2: BarrelInfo (carga e tempos de cada Barrel), Seen (últimos URLs aceites, FIFO com teto), Robots (regras do `robots.txt` publicadas pelos Downloaders)
    │   ├── downloader/
    │   │   ├── worker.py                  # camada 3: Worker (uma thread)
    │   │   └── components/                # camada 2: Outbox (buffer de páginas, threads Publisher que o esvaziam, reliable multicast, expulsão e readmissão de Barrels), RobotsCheck (a cache de regras partilhada pelos workers; pergunta à Gateway e publica o `robots.txt`), web (fetch/parse)
    │   ├── barrel/
    │   │   ├── barrel.py                  # camada 3: Barrel (gRPC)
    │   │   └── components/                # camada 2: Index (ZODB), PeerSync (sincronização entre Barrels), clean_page
    │   └── client/
    │       ├── client.py                  # camada 3: Client (o menu)
    │       └── components/                # camada 2: GatewayClient (failover e retry entre Gateways)
    └── stubs/proto/                       # googol.proto, generate.sh e o código gerado (fora do git)
```

### Camadas de abstração

O código está organizado em camadas, de baixo para cima: **componentes genéricos** (camada 1, em `common/`, não sabem o que é um URL ou um Barrel) → **peças de negócio** de cada serviço (camada 2, em `components/`) → **acoplamento** (camada 3, `Gateway`, `Worker`, `Barrel` e `Client`, que só ligam as peças e guardam a política). Uma peça só conhece as de camadas inferiores.

Setas cheias = "usa" (import ou herança); setas a tracejado = ligação em execução, sem import (a camada de baixo recebe-a por argumento).

```mermaid
flowchart TB
    gatewaypy["gateway.py<br/>arranque"]
    downloaderpy["downloader.py<br/>arranque"]
    barrelpy["barrel.py<br/>arranque"]
    clientpy["client.py<br/>arranque"]

    subgraph L3["CAMADA 3 · acoplamento e política"]
        Gateway["Gateway<br/>gateway/gateway.py"]
        Worker["Worker<br/>downloader/worker.py"]
        Barrel["Barrel<br/>barrel/barrel.py"]
        Client["Client<br/>client/client.py"]
    end

    subgraph L2["CAMADA 2 · peças de negócio (components/)"]
        BarrelInfo["BarrelInfo"]
        Seen["Seen"]
        Outbox["Outbox"]
        Web["web.py<br/>fetch · parse"]
        Robots["Robots"]
        RobotsCheck["RobotsCheck"]
        Index["Index"]
        PeerSync["PeerSync"]
        CleanPage["clean_page"]
        GatewayClient["GatewayClient"]
    end

    subgraph L1["CAMADA 1 · componentes genéricos (common/)"]
        Config["Config"]
        Resources["Resources"]
        Stubs["Stubs"]
        Words["words"]
        Registry["Registry"]
        Pulse["Pulse"]
        Periodic["Periodic"]
        ThreadPerTask["ThreadPerTask"]
        Loop["Loop"]
        Backoff["Backoff"]
        Hash64["hash64"]
    end

    subgraph EXT["Bibliotecas externas"]
        GrpcStubs["BarrelStub, GatewayStub<br/>gRPC gerado"]
        BS4["BeautifulSoup"]
        ZODB["ZODB"]
    end

    gatewaypy --> Gateway
    gatewaypy --> Config
    downloaderpy --> Worker
    downloaderpy --> Outbox
    downloaderpy --> RobotsCheck
    downloaderpy --> Config
    barrelpy --> Barrel
    barrelpy --> Config
    clientpy --> Client
    clientpy --> Config
    Client --> GatewayClient
    GatewayClient --> Stubs
    Gateway --> Words
    Web --> Words

    Gateway --> Registry
    Gateway --> BarrelInfo
    Gateway --> Seen
    Gateway --> GrpcStubs

    Worker -->|herda| Loop
    Worker --> Stubs
    Worker --> Web
    Worker --> RobotsCheck
    Worker --> Outbox
    RobotsCheck --> Web
    Outbox --> Stubs
    Outbox --> Backoff
    Outbox --> Loop
    Gateway --> Robots
    Web --> BS4

    Barrel --> Index
    Barrel --> PeerSync
    Barrel --> CleanPage
    Barrel --> Periodic
    Barrel --> Loop
    Barrel --> Stubs
    PeerSync --> Index
    PeerSync --> CleanPage
    PeerSync --> Stubs
    Index --> Hash64
    Index --> ZODB

    Registry --> Pulse
    Resources --> Config
    gatewaypy --> Resources
    gatewaypy --> ThreadPerTask
    downloaderpy --> Resources
    clientpy --> Resources
    Barrel --> Resources
    Periodic -->|herda| Loop
    Stubs -. "classe do stub" .-> GrpcStubs
    Outbox -. "barrels(): lista atual" .-> Config
    Worker -. "gateways(): lista atual" .-> Config

    classDef l3 fill:#fde2e4,stroke:#c0392b,color:#222
    classDef l2 fill:#fff3cd,stroke:#b8860b,color:#222
    classDef l1 fill:#d4edda,stroke:#2e7d32,color:#222
    classDef ext fill:#e8e8e8,stroke:#777,color:#222
    class Gateway,Worker,Barrel,Client l3
    class BarrelInfo,Seen,Outbox,Web,Robots,RobotsCheck,Index,PeerSync,CleanPage,GatewayClient l2
    class Config,Resources,Stubs,Words,Registry,Pulse,Periodic,ThreadPerTask,Loop,Backoff,Hash64 l1
    class GrpcStubs,BS4,ZODB ext
```

Os atalhos deliberados estão assinalados no código com comentários `ponytail:`, que indicam o limite e quando vale a pena melhorar.

## Limitações conhecidas

- **Um Barrel em baixo pára a indexação dos Downloaders** até ser expulso por eles, ao fim de `MAX_RETRIES` falhas (escolha deliberada: consistência antes de disponibilidade durante esse tempo; depois, consistência eventual com o PeerSync). As pesquisas continuam. Um Barrel atrasado só converge na ronda seguinte (até `SYNC_INTERVAL` s); até lá as pesquisas e as ligações são recusadas com "sistema a recuperar" (o cliente repete sozinho e explica o que se passa), em vez de devolverem resultados incompletos. Um Barrel em baixo não conta como atrasado: as pesquisas continuam com os outros.
- A fila de URLs tem um limite (`MAX_QUEUE`): com ela cheia perdem-se links, por isso o crawl pode ficar incompleto. Os URLs já aceites ficam num FIFO com teto (`MAX_SEEN`): um que a Gateway esqueceu e volta é perguntado a um Barrel (`Known`), por isso só um URL ainda sem commit (em trânsito) ou que falhou no descarregamento pode ser descarregado outra vez.
- A fila de URLs e os URLs já aceites vivem só na memória da Gateway: perdem-se se ela reiniciar. Com várias Gateways, cada uma tem a sua fila.
- Os URLs que um worker está a processar, e as páginas no buffer da `Outbox` ainda não entregues, perdem-se se o processo Downloader morrer (já saíram da fila e já estão marcados como aceites).
- Num Barrel, as escritas (`IndexPages`, `CommitPages`, PeerSync) correm uma de cada vez, mas as leituras (pesquisas, `Size`, PeerSync) têm ligações ZODB próprias e não esperam por elas. Uma pesquisa continua a ordenar todas as páginas encontradas (só devolve a página pedida), e `Size` e a contagem de ligações recebidas percorrem as árvores (O(n)).
- Uma Gateway pode mandar uma pesquisa a um Barrel que ainda não convergiu (entre duas rondas do PeerSync). Só um Barrel que nunca completou a primeira ronda é poupado, porque ainda não envia heartbeats.
- O PeerSync tem um custo de O(256) impressões por vizinho em cada ronda, e uma lista de URLs por grupo diferente; para um índice muito grande, uma caixa de saída por Barrel vizinho encurtaria o atraso.
- Só as primeiras 20 000 palavras de uma página são pesquisáveis.
