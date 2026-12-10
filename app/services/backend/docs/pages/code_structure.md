# Estrutura do código

```text
app/services/backend/   (dentro de app/services/; ver o README para o resto do repo)
├── resources/
│   ├── googol.properties                  # configuração (relida em runtime)
│   └── scripts/                           # build_docs.sh, deps.py, api_pages.py: geram a documentação (o CI chama-os)
├── scripts/setup.sh                       # instalação à mão: venv, dependências, código gRPC e git hooks
├── mkdocs.yml                             # site da documentação (MkDocs)
├── docs/                                  # as páginas (pages/); as ferramentas que as geram estão em resources/scripts/
├── docs/entrega/                          # enunciado, checklist e relatório (PDF)
├── requirements.txt
├── requirements.dev.txt
├── tests/                                 # *.test.py (unittest) e run_all.sh
├── data/                                  # índices dos Barrels e logs em data/logs (criada em execução, fora do git)
└── src/
    ├── gateway.py                        # arranque de uma Gateway
    ├── downloader.py                     # arranque de um Downloader (WORKERS threads)
    ├── barrel.py                         # arranque de um Barrel: python src/barrel.py host:port
    ├── client.py                         # arranque do cliente (menu de texto)
    ├── services/
    │   ├── common/                        # camada 1: componentes genéricos
    │   │   ├── config/                    #   (em app/shared/src) Config (lê o .properties e relê-o quando muda), split_config_flag (a flag `--config`), Resources (as Gateways e Barrels listados)
    │   │   ├── flow/                      #   Backoff
    │   │   ├── rpc/                       #   (em app/shared/src) Stubs (um stub gRPC por endereço), channel_options (a pausa fixa de reconexão, `RECONNECT_BACKOFF`), CallContext (o contexto de uma chamada, para os servicers)
    │   │   ├── log/                       #   (em app/shared/src) JsonFormatter, start_logging
    │   │   ├── url/                       #   (em app/shared/src) is_safe_url, site_of
    │   │   ├── terminal/                  #   KeyReader (lê uma tecla, setas incluídas), LineInput (lê uma linha; ↑/↓ voltam às linhas anteriores)
    │   │   ├── text/                      #   clean_text, words (como se separa um texto em palavras), hash64 (hash de 64 bits igual em todas as máquinas)
    │   │   ├── threads/                   #   (em app/shared/src) Loop, Periodic, ThreadPerTask
    │   │   └── heartbeat/                 #   Pulse, Registry
    │   ├── gateway/
    │   │   ├── gateway.py                 # camada 3: Gateway (gRPC)
    │   │   └── components/                # camada 2: BarrelInfo (carga e tempos de cada Barrel), Consistency (os Barrels estão iguais?), Seen (últimos URLs aceites, FIFO com teto), Robots (regras do `robots.txt` publicadas pelos Downloaders)
    │   ├── downloader/
    │   │   ├── worker.py                  # camada 3: Worker (uma thread)
    │   │   ├── types/                     # ParsedPage (a página já analisada)
    │   │   └── components/                # camada 2: Outbox (buffer de páginas, threads Publisher que o esvaziam, reliable multicast, expulsão e readmissão de Barrels), RobotsCheck (a cache de regras partilhada pelos workers; pergunta à Gateway e publica o `robots.txt`), web (fetch/parse)
    │   ├── barrel/
    │   │   ├── barrel.py                  # camada 3: Barrel (gRPC)
    │   │   ├── types/                     # PageData, SearchHit
    │   │   └── components/                # camada 2: Index (ZODB), PeerSync (sincronização entre Barrels), SearchStats (estatísticas de pesquisa), clean_page
    │   └── client/
    │       ├── client.py                  # camada 3: Client (o menu)
    │       └── components/                # vazia aqui: o GatewayClient (failover e retry entre Gateways) está em app/shared/src
    (o googol.proto, o generate.sh e o código gerado estão em app/shared/src/stubs/proto/; o resto de app/shared/src junta-se a esta árvore, ver CLAUDE.md)
```

## Camadas de abstração

O código tem três camadas, de baixo para cima:

1. **Camada 1** (`common/`): componentes genéricos que não sabem o que é um URL ou um Barrel.
2. **Camada 2** (`components/`): as peças de negócio de cada serviço.
3. **Camada 3** (`Gateway`, `Worker`, `Barrel`, `Client`): só ligam as peças e guardam a política.

Uma peça só conhece as camadas inferiores.

Uma seta cheia é "usa" (import ou herança). Uma seta tracejada é uma ligação em execução, sem import: a camada de baixo recebe-a por argumento.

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
        Consistency["Consistency"]
        SearchStats["SearchStats"]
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
        CallContext["CallContext"]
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
    Gateway --> Consistency
    Gateway --> Loop
    Gateway --> CallContext
    Gateway --> Stubs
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
    Barrel --> SearchStats
    Barrel --> CallContext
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
    class BarrelInfo,Seen,Consistency,SearchStats,Outbox,Web,Robots,RobotsCheck,Index,PeerSync,CleanPage,GatewayClient l2
    class Config,Resources,Stubs,Words,Registry,Pulse,Periodic,ThreadPerTask,Loop,Backoff,Hash64,CallContext l1
    class GrpcStubs,BS4,ZODB ext
```

Os atalhos deliberados levam um comentário `ponytail:` com o limite conhecido.

---

<!-- navegação entre páginas -->
[← Anterior: Contrato gRPC](contract.md) · [Seguinte: Arquitetura e dependências →](architecture.md)
