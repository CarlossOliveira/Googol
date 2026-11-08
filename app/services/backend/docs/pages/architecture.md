# Arquitetura e dependências

## Componentes e comunicação

Quatro tipos de processo, quantas instâncias se quiser de cada, todos falados por gRPC. Cada instância é identificada
pelo seu `host:port` no `googol.properties`.

```mermaid
flowchart LR
    C["Cliente<br/>resources/src/client.py"]
    subgraph GW["Gateways (resources/src/gateway.py)"]
        G["Gateway<br/>fila única de URLs + Seen (FIFO com teto)<br/>cache de robots.txt<br/>uma thread por chamada"]
    end
    subgraph DL["Downloaders (resources/src/downloader.py)"]
        W["Workers + Outbox + RobotsCheck<br/>buffer de páginas e entrega,<br/>cache de robots.txt partilhada"]
    end
    subgraph BR["Barrels (resources/src/barrel.py)"]
        B["Barrel<br/>índice em ZODB"]
    end
    WEB[("Web")]

    C -- "IndexUrl, Search, Inlinks, WatchStats" --> G
    G -- "Search, Inlinks, Size, Known (um Barrel); SearchStats, Size (todos)" --> B
    B -- "RegisterBarrel (heartbeat)" --> G
    B -- "PeerSync: Fingerprints, GroupUrls, GetPages (entre Barrels)" --> B
    W -- "NextUrl (bloqueante), GetRobots, PublishRobots,<br/>AddUrls, Indexed" --> G
    W -- "1. IndexPages → ACK (todos)<br/>2. CommitPages (todos), em lote" --> B
    W -- "HTTP GET (páginas e robots.txt)" --> WEB
```

Todos os canais gRPC religam a um processo em baixo a cada `RECONNECT_BACKOFF` segundos, por isso um Barrel ou uma
Gateway que voltou é alcançado logo. O diagrama completo e o detalhe de cada fluxo estão em [Visão geral](overview.md) e
[Fluxos e algoritmos](flows.md).

O código está em camadas, de baixo para cima: **camada 1** (`services/common`, genérico, não sabe o que é um URL ou um
Barrel), **camada 2** (`services/<serviço>/components`, as peças de negócio) e **camada 3** (`Gateway`, `Worker`,
`Barrel`, `Client`, que só ligam as peças). As dependências só apontam para baixo.

Os diagramas seguintes são gerados a cada build a partir do código (`docs/deps.py` e `pyreverse`), por isso mostram
sempre o código atual.

## Dependências entre módulos

Cada seta é um `import`, com os nomes completos dos módulos, agrupados por camada. Nenhuma seta deve subir de camada: a
camada 1 não importa nada das camadas 2 e 3.

```mermaid
--8<-- "dependencies.mmd"
```

## Classes

Atributos, métodos e heranças de todas as classes.

```mermaid
--8<-- "classes_googol.mmd"
```

## Classes por serviço

### Gateway

```mermaid
--8<-- "classes_gateway.mmd"
```

### Downloader

```mermaid
--8<-- "classes_downloader.mmd"
```

### Barrel

```mermaid
--8<-- "classes_barrel.mmd"
```

### Cliente

```mermaid
--8<-- "classes_client.mmd"
```

### Componentes genéricos (camada 1)

```mermaid
--8<-- "classes_common.mmd"
```

---

<!-- navegação entre páginas -->
[← Anterior: Estrutura do código](code_structure.md) · [Seguinte: Pontos de entrada →](entry_points.md)
