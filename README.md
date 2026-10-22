# Googol: motor de pesquisa de páginas Web

[![CI](https://github.com/CarlossOliveira/Googol/actions/workflows/CI.yml/badge.svg)](https://github.com/CarlossOliveira/Googol/actions/workflows/CI.yml)
[![Python 3.14](https://img.shields.io/badge/python-3.14-blue.svg)](https://www.python.org/)

Projeto de Sistemas Distribuídos 2026/27, Meta 1. Um motor de pesquisa com crawler automático e pesquisa sobre um índice invertido, em arquitetura distribuída com RPC (gRPC), redundância e failover. O enunciado está em [docs/Enunciado_Meta_1.pdf](docs/Enunciado_Meta_1.pdf).

> **Estado:** Gateway e Downloaders implementados. Em falta: Index Storage Barrels (com reliable multicast), cliente gRPC e stop words distribuídas.

## Arquitetura

```text
Cliente --gRPC--> Gateway --gRPC--> Index Storage Barrels (réplicas do índice)
                    |                    ^
                    | (objetos Python)   | gRPC: IndexPage
                    v                    |
             Downloaders (N orquestradoras, cada uma com workers) ---> Web
```

| Componente                     | Função                                                                                                                                                                                                                                                                                                                                                                                             |
| ------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Gateway**              | Única porta de entrada dos clientes, sem dados próprios. Escolhe um Barrel para cada pesquisa e faz failover para outro se falhar. Entrega os URLs sugeridos aos Downloaders e verifica a saúde das orquestradoras.                                                                                                                                                                               |
| **Downloader**           | Uma orquestradora com a sua fila de URLs de dois níveis (primeiro os pedidos dos utilizadores, depois os links encontrados nas páginas). Cria threads *worker* conforme chegam URLs (entre um mínimo e um máximo) e remove-as quando ficam paradas. Cada worker descarrega a página, analisa-a com BeautifulSoup, envia-a aos Barrels e junta os links encontrados à fila (crawl recursivo). |
| **Index Storage Barrel** | *(por fazer)* Réplicas do índice invertido, persistentes.                                                                                                                                                                                                                                                                                                                                        |
| **Cliente gRPC**         | *(por fazer)* Interface simples que invoca o Gateway.                                                                                                                                                                                                                                                                                                                                              |

Os Downloaders e o Gateway correm no mesmo processo, arrancado por `backend/src/crawler.py`. Um `Downloader` corresponde a uma orquestradora, e o número de orquestradoras é configurável.

### Failover e heartbeats

- **Barrels:** o Gateway tenta um Barrel (escolhido aleatoriamente); se falhar a ligação, retira-o e repete o pedido noutro. Os Barrels enviam um *heartbeat* ao Gateway (chamam `RegisterBarrel`) a cada `HEARTBEAT_INTERVAL` segundos; sem heartbeat durante 3 intervalos deixam de ser usados, e um Barrel retirado ou reiniciado volta com o heartbeat seguinte.
- **Workers que morrem ou falham:** a orquestradora sabe qual URL cada worker está a processar. Se o worker morrer, devolve o URL à fila de onde veio (pedidos de utilizadores continuam com prioridade), arranca outro worker e tenta de novo, até 3 vezes por URL.
- **Orquestradoras e workers:** cada orquestradora envia ao Gateway, a cada `HEARTBEAT_INTERVAL` segundos, um heartbeat com o seu estado e o de cada worker (`idle`, `busy`, `stuck` se passar de `STUCK_AFTER` segundos num URL, `dead`). Uma orquestradora que morre ou bloqueia deixa de enviar; sem heartbeat durante 3 intervalos (ou a reportar-se não saudável) o Gateway deixa de lhe encaminhar URLs e passa a sua fila para as outras.
- **Gateway:** `Health()` devolve o estado do conjunto (Barrels ativos e último relatório recebido de cada orquestradora).

## Requisitos

- Python 3.14 (outras versões 3.x recentes devem servir)
- Dependências em [backend/requirements.txt](backend/requirements.txt): `grpcio`, `grpcio-tools`, `protobuf`, `beautifulsoup4` (e as suas dependências)

## Instalação

```bash
cd backend
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env     # ajustar se necessário
./src/stubs/proto/generate.sh      # gera o código gRPC a partir de src/stubs/proto/googol.proto
```

## Configuração (`backend/.env`)

| Variável                           | Significado                                                                       | Exemplo                           |
| ----------------------------------- | --------------------------------------------------------------------------------- | --------------------------------- |
| `GATEWAY_HOST` / `GATEWAY_PORT` | Onde o Gateway fica à escuta                                                     | `localhost` / `9090`          |
| `BARRELS`                         | Endereços `host:port` dos Barrels, separados por vírgula                      | `localhost:9101,localhost:9102` |
| `ORCHESTRATORS`                   | Número de orquestradoras (Downloaders)                                           | `2`                             |
| `MIN_WORKERS` / `MAX_WORKERS`   | Workers por orquestradora                                                         | `1` / `8`                     |
| `STUCK_AFTER`                     | Segundos num URL até um worker contar como preso                                 | `60`                            |
| `HEARTBEAT_INTERVAL`              | Segundos entre heartbeats (orquestradoras e Barrels); 3 em falta = morto          | `5`                             |
| `BARREL_TIMEOUT`                  | Segundos até uma chamada a um Barrel contar como falhada (Gateway e Downloaders) | `5`                             |
| `FETCH_TIMEOUT`                   | Segundos até um servidor Web que não responde contar como link morto            | `10`                            |

Variáveis de ambiente reais têm prioridade sobre o ficheiro, por exemplo `GATEWAY_PORT=9095 python src/crawler.py`.

## Execução

A partir de `backend/`:

```bash
.venv/bin/python src/crawler.py
# Gateway at localhost:9090
```

Sem Barrels acessíveis o Gateway arranca, mas as pesquisas falham com `no active barrels` e os Downloaders pausam e voltam a tentar com um URL de cada vez, com intervalos crescentes (1 s até 30 s), sem perder nenhum URL nem sobrecarregar os sites. Quando um Barrel volta, o envio retoma de imediato. O mesmo vale para um Barrel que responda com erros.

## API do Gateway (gRPC)

O contrato está em [backend/src/stubs/proto/googol.proto](backend/src/stubs/proto/googol.proto) (serviços `Gateway` e `Barrel`). O código Python gerado (`googol_pb2*.py`) **não** é versionado (está no `backend/src/stubs/proto/.gitignore`): é gerado por `./src/stubs/proto/generate.sh`, a correr a partir de `backend/` depois da instalação e sempre que o `.proto` mudar.

```python
import grpc
from google.protobuf import empty_pb2

from stubs.proto import googol_pb2, googol_pb2_grpc

gateway = googol_pb2_grpc.GatewayStub(grpc.insecure_channel("localhost:9090"))
gateway.IndexUrl(googol_pb2.UrlRequest(url="https://www.uc.pt")).is_new        # True se o URL é novo
gateway.Search(googol_pb2.SearchRequest(query="universidade", page=0)).results  # 10 resultados, mais ligações recebidas primeiro
gateway.Inlinks(googol_pb2.UrlRequest(url="https://www.uc.pt")).urls           # páginas que ligam para este URL
gateway.Stats(empty_pb2.Empty())                                               # pesquisas mais comuns, Barrels e tempos
gateway.Health(empty_pb2.Empty())                                              # estado de saúde do backend
```

| Método                     | Devolve                                                                                                     |
| --------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `IndexUrl(url)`           | `is_new`: `false` se o URL é inválido (só `http`/`https`) ou já conhecido                       |
| `Search(query, page)`     | `results`: lista de `{url, title, snippet}`, 10 por página, só páginas com **todos** os termos |
| `Inlinks(url)`            | `urls`: lista de URLs que ligam para `url`                                                              |
| `Stats()`                 | `{top_searches, barrels: [{address, size, avg_ds}]}` (`avg_ds` em décimas de segundo)                  |
| `Health()`                | `Struct` com `{healthy, barrels, downloaders: [...]}`                                                   |
| `RegisterBarrel(address)` | registo e heartbeat de um Barrel (chamar a cada `HEARTBEAT_INTERVAL` s)                                   |

## Contrato dos Index Storage Barrels

Os Barrels têm de implementar o serviço `Barrel` do `.proto`:

| Método             | Descrição                                                                                             |
| ------------------- | ------------------------------------------------------------------------------------------------------- |
| `Search(terms)`   | lista de `{url, title, snippet}` com todos os termos, ordenada por ligações recebidas (decrescente) |
| `Inlinks(url)`    | lista de URLs que ligam para `url`                                                                    |
| `Size()`          | tamanho do índice (`int`)                                                                            |
| `IndexPage(Page)` | recebe `{url, title, snippet, words, links}` de um Downloader                                         |

## Estrutura do código

```text
backend/
├── .env.example                           # modelo de configuração
├── requirements.txt
└── src/
    ├── crawler.py                        # arranque: lê o .env, cria Downloaders e Gateway
    ├── services/
    │   ├── common/                        # camada 1: componentes genéricos
    │   │   ├── flow/                      #   LevelQueue, Backoff
    │   │   ├── threads/                   #   Loop, Periodic, WorkerPool, PoolWorker
    │   │   └── heartbeat/                 #   Beat, Pulse, Registry
    │   ├── gateway/
    │   │   ├── gateway.py                 # camada 3: Gateway (gRPC)
    │   │   └── components/                # camada 2: BarrelInfo
    │   └── downloader/
    │       ├── downloader.py              # camada 3: Downloader (orquestradora)
    │       └── components/                # camada 2: UrlQueue, Publisher, CrawlWorker, web (fetch/parse), Seen
    └── stubs/proto/                       # googol.proto, generate.sh e o código gerado (fora do git)
```

### Camadas de abstração

O código está organizado em camadas, de baixo para cima: **componentes genéricos** (camada 1, em `common/`, não sabem o que é um URL ou um Barrel) → **peças de negócio** de cada serviço (camada 2, em `components/`, embrulham uma peça da camada 1) → **acoplamento** (camada 3, `Downloader` e `Gateway`, que só ligam as peças e guardam a política). Uma peça só conhece as de camadas inferiores.

Setas cheias = "usa" (import ou herança); setas a tracejado = ligação em execução, sem import (a camada de baixo recebe-a por argumento).

```mermaid
flowchart TB
    crawler["crawler.py<br/>arranque"]

    subgraph L3["CAMADA 3 · acoplamento e política"]
        Gateway["Gateway<br/>gateway/gateway.py"]
        Downloader["Downloader<br/>downloader/downloader.py"]
    end

    subgraph L2["CAMADA 2 · peças de negócio (components/)"]
        BarrelInfo["BarrelInfo"]
        Seen["Seen"]
        UrlQueue["UrlQueue"]
        Publisher["Publisher"]
        CrawlWorker["CrawlWorker"]
        Web["web.py<br/>fetch · parse"]
    end

    subgraph L1["CAMADA 1 · componentes genéricos (common/)"]
        Registry["Registry"]
        Pulse["Pulse"]
        Periodic["Periodic"]
        Loop["Loop"]
        LevelQueue["LevelQueue"]
        WorkerPool["WorkerPool"]
        PoolWorker["PoolWorker"]
        Backoff["Backoff"]
        Beat["Beat"]
    end

    subgraph EXT["Bibliotecas externas"]
        BarrelStub["BarrelStub<br/>gRPC gerado"]
        BS4["BeautifulSoup"]
    end

    crawler --> Gateway
    crawler --> Downloader
    crawler --> Seen

    Gateway --> Registry
    Gateway --> Periodic
    Gateway --> BarrelInfo
    Gateway --> BarrelStub

    Downloader --> UrlQueue
    Downloader --> WorkerPool
    Downloader --> Backoff
    Downloader --> Beat
    Downloader --> Publisher
    Downloader --> Loop
    Downloader --> Seen

    UrlQueue --> LevelQueue
    Publisher --> BarrelStub
    CrawlWorker -->|herda| PoolWorker
    CrawlWorker --> Web
    Web --> BS4

    Registry --> Pulse
    Periodic -->|herda| Loop
    PoolWorker -->|herda| Loop

    WorkerPool -. "fábrica _new_worker" .-> CrawlWorker
    CrawlWorker -. "owner: add_urls, requeue, barrels_failed" .-> Downloader
    Beat -. "heartbeat(downloader, health)" .-> Gateway

    classDef l3 fill:#fde2e4,stroke:#c0392b,color:#222
    classDef l2 fill:#fff3cd,stroke:#b8860b,color:#222
    classDef l1 fill:#d4edda,stroke:#2e7d32,color:#222
    classDef ext fill:#e8e8e8,stroke:#777,color:#222
    class Gateway,Downloader l3
    class BarrelInfo,Seen,UrlQueue,Publisher,CrawlWorker,Web l2
    class Registry,Pulse,Periodic,Loop,LevelQueue,WorkerPool,PoolWorker,Backoff,Beat l1
    class BarrelStub,BS4 ext
```

Os atalhos deliberados estão assinalados no código com comentários `ponytail:`, que indicam o limite e quando vale a pena melhorar.

## Limitações conhecidas

- O envio das páginas aos Barrels é um simples *one-to-many*; o reliable multicast do enunciado vai substituí-lo.
- Os URLs já vistos (partilhados por todas as orquestradoras) ficam só em memória. Um URL que já esteja em fila como link encontrado não passa à frente se um utilizador o pedir depois.
- As estatísticas são pedidas pelo cliente, não enviadas quando mudam.
