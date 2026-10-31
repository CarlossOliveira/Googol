# Visão geral: partes, responsabilidades e fluxos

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
