# Arquitetura e dependências

## Componentes e comunicação

Um processo `src/webserver.py` por servidor Web, com quantas instâncias quiseres. Cada um identifica-se pelo seu `host:port` e usa todas as Gateways de `GATEWAYS`.

```mermaid
flowchart LR
    B["Browser"]
    subgraph WEB["Servidor Web (src/webserver.py)"]
        direction TB
        CT["Controladores<br/>páginas · /api/* · /auth/* · /ws/stats"]
        GA["GatewayApi<br/>erros gRPC → HTTP"]
        HUB["StatsHub<br/>uma thread, um stream"]
        SS["SessionStore<br/>token do GitHub"]
        GF["GithubFiles · OAuthClient"]
        AI["AiAnalysis"]
    end
    G["Gateways (backend)"]
    GH[("GitHub")]
    AIS[("Serviço de IA")]

    B -- "GET páginas, JS, CSS" --> CT
    B -- "fetch: /api/index, /api/search, /api/inlinks,<br/>/api/analysis, /api/github/*" --> CT
    B -- "WebSocket /ws/stats" --> CT
    CT --> GA
    CT --> HUB
    CT --> SS
    CT --> GF
    CT --> AI
    GA -- "IndexUrl, Search, Inlinks" --> G
    HUB -- "WatchStats (stream)" --> G
    GF -- "OAuth 2.0 + GET /search/code" --> GH
    AI -- "POST chat completions" --> AIS
```

Todos os canais gRPC religam a uma Gateway em baixo a cada `RECONNECT_BACKOFF` segundos (é o `GatewayClient` do backend). O diagrama completo está em [Visão geral](overview.md), os fluxos em [Fluxos e algoritmos](flows.md) e as camadas em [Estrutura do código](code_structure.md).

## Processos, threads e sockets

- **Um processo** `uvicorn` (um *event loop* asyncio) serve o HTTP e os WebSockets. Os controladores síncronos (`def`) correm no *pool* de threads do FastAPI, por isso uma chamada gRPC à Gateway não bloqueia os outros pedidos.
- **Uma thread de fundo**, a do `StatsHub` (`Loop`), segue o `WatchStats`. Entrega cada mensagem a cada browser com `call_soon_threadsafe`, no *event loop* da ligação desse browser.
- **Um socket de escuta** (a porta de `host:port`), e um socket por browser no WebSocket. O canal gRPC às Gateways é partilhado e seguro entre threads.

Os diagramas seguintes são gerados a cada build (`app/services/frontend/resources/scripts/deps.py` e `pyreverse`) e mostram sempre o código atual.

## Dependências entre módulos

Cada seta é um `import`, com o nome completo do módulo, agrupado por camada. Nenhuma seta sobe de camada: a camada 1 não importa as camadas 2 e 3.

```mermaid
--8<-- "dependencies.mmd"
```

## Classes

Atributos, métodos e heranças de todas as classes.

```mermaid
--8<-- "classes_web.mmd"
```

---

<!-- navegação entre páginas -->
[← Anterior: Estrutura do código](code_structure.md) · [Seguinte: Pontos de entrada →](entry_points.md)
