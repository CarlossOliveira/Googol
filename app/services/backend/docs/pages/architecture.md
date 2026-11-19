# Arquitetura e dependências

## Componentes e comunicação

Há quatro tipos de processo, com quantas instâncias quiseres, e todos falam por gRPC. O `googol.properties` identifica cada instância pelo seu `host:port`.

```mermaid
flowchart LR
    C["Cliente<br/>src/client.py"]
    subgraph GW["Gateways (src/gateway.py)"]
        G["Gateway<br/>fila única de URLs + Seen (FIFO com teto)<br/>cache de robots.txt<br/>uma thread por chamada"]
    end
    subgraph DL["Downloaders (src/downloader.py)"]
        W["Workers + Outbox + RobotsCheck<br/>buffer de páginas e entrega,<br/>cache de robots.txt partilhada"]
    end
    subgraph BR["Barrels (src/barrel.py)"]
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

Todos os canais gRPC religam a um processo em baixo a cada `RECONNECT_BACKOFF` segundos. O diagrama completo está em [Visão geral](overview.md), os fluxos em [Fluxos e algoritmos](flows.md) e as camadas em [Estrutura do código](code_structure.md).

Os diagramas seguintes são gerados a cada build (`app/services/backend/resources/scripts/deps.py` e `pyreverse`) e mostram sempre o código atual.

## Dependências entre módulos

Cada seta é um `import`, com o nome completo do módulo, agrupado por camada. Nenhuma seta sobe de camada: a camada 1 não importa as camadas 2 e 3.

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
