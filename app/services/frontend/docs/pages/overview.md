# Visão geral: partes, responsabilidades e fluxos

## Resumo

O servidor Web é um processo FastAPI. Serve páginas HTML estáticas com JavaScript e uma API JSON, e fala com o backend como mais um cliente da Gateway, por gRPC. O browser nunca fala com a Gateway nem com os Barrels.

```mermaid
flowchart LR
    B["Browser<br/>HTML, CSS e módulos JavaScript"]
    subgraph WEB["Servidor Web · src/webserver.py"]
        C["Controladores<br/>páginas, API JSON, WebSocket"]
        P["Peças<br/>GatewayApi · StatsHub · GithubFiles · AiAnalysis"]
        S["SessionStore<br/>(em memória)"]
    end
    G["Gateways<br/>(backend, gRPC)"]
    GH[("GitHub<br/>REST + OAuth 2.0")]
    AI[("Serviço de IA<br/>REST chat completions")]
    CFG[/"googol.properties<br/>GATEWAYS relido em runtime"/]

    B -- "HTTP(S): páginas e /api/*" --> C
    B -- "WebSocket /ws/stats" --> C
    C --> P
    C --> S
    P -- "gRPC: IndexUrl, Search, Inlinks<br/>(failover entre Gateways)" --> G
    P -- "gRPC: WatchStats (stream)" --> G
    P -- "REST: /search/code" --> GH
    C -- "OAuth 2.0: authorize, token" --> GH
    P -- "REST: chat completions" --> AI
    CFG -. "lido por" .-> WEB

    %% cores dos fluxos (o número é a ordem da seta no texto acima)
    linkStyle 0 stroke:#1f77b4,stroke-width:2px
    linkStyle 1,5 stroke:#ff7f0e,stroke-width:2px
    linkStyle 4 stroke:#2ca02c,stroke-width:2px
    linkStyle 6,7 stroke:#d62728,stroke-width:2px
    linkStyle 8 stroke:#9467bd,stroke-width:2px
    linkStyle 9 stroke:#888888,stroke-width:1px,stroke-dasharray:4 3
```

Legenda:

| Cor | Fluxo | O que acontece |
| --- | ----- | -------------- |
| 🔵 Azul | Páginas e API JSON | O browser pede as páginas e os dados (`/api/*`) por HTTP(S) |
| 🟢 Verde | Indexar, pesquisar e ligações | O servidor chama a Gateway por gRPC, com failover entre Gateways |
| 🟠 Laranja | Estatísticas em tempo real | O `StatsHub` segue o `WatchStats` e empurra cada mudança ao browser por WebSocket |
| 🔴 Vermelho | GitHub | OAuth 2.0 e REST (`/search/code`) |
| 🟣 Roxo | Análise por IA | REST de *chat completions* |
| ⚪ Cinzento tracejado | Configuração | O `googol.properties`, com `GATEWAYS` relido em runtime |
| ⚫ Preto | Ligações internas | Os controladores usam as peças e as sessões |

## Partes e responsabilidades

| Parte | O que faz |
| ----- | --------- |
| **Páginas** (`static/*.html`) | A *view*. Quatro páginas: indexar (`/`), pesquisar (`/search`), ligações para uma página (`/inlinks`) e estatísticas (`/stats`). Não têm JavaScript nem estilos dentro do HTML. |
| **JavaScript** (`static/js/`) | Pede dados à API JSON (AJAX) e desenha-os com `textContent`, nunca como HTML. A lógica sem browser fica em módulos que o Node testa. |
| **Controladores** (`controllers/`) | Uma rota por função: recebem o pedido, validam-no com as peças e devolvem o recurso ou levantam um `ApiError`. Não têm lógica de domínio. |
| **`GatewayApi`** | O que o servidor pede às Gateways. Traduz o estado gRPC de uma falha em estado HTTP, código e mensagem. O failover entre Gateways é do `GatewayClient` do backend. |
| **`StatsHub`** | Segue o `WatchStats` da Gateway uma só vez e entrega cada mudança a todos os browsers ligados por WebSocket. |
| **`GithubFiles`** e **`OAuthClient`** | Autenticam o utilizador no GitHub (OAuth 2.0, fluxo do código de autorização) e procuram ficheiros com os termos (`/search/code`). |
| **`AiAnalysis`** | Pede a uma API *chat completions* uma análise curta dos resultados de uma pesquisa. |
| **`SessionStore`** | Guarda o estado do início de sessão e o token do GitHub no servidor. O browser só tem um cookie opaco. |
| **`RestClient`** | Faz os pedidos REST com a biblioteca padrão (`urllib`), para cada passo ficar à vista, como o enunciado pede. |

## Funcionalidades e o caminho de cada uma

| Funcionalidade | Browser | Servidor Web | Backend |
| -------------- | ------- | ------------ | ------- |
| Indexar um URL | `POST /api/index` | `clean_url`, depois `GatewayApi.index_url` | `IndexUrl` |
| Pesquisar (10 por página) | `GET /api/search?q=&page=` | `clean_query`, `clean_page`, `GatewayApi.search` | `Search` |
| Páginas que ligam para um URL | `GET /api/inlinks?url=` | `clean_url`, `GatewayApi.inlinks` | `Inlinks` |
| Estatísticas em tempo real | `WS /ws/stats` | `StatsHub` | `WatchStats` (stream) |
| Indexar ficheiros do GitHub | `GET /auth/github/login`, `POST /api/github/index` | `OAuthClient`, `GithubFiles`, `GatewayApi.index_url` | `IndexUrl` (um por ficheiro) |
| Análise por IA | `GET /api/analysis?q=&page=` | pesquisa outra vez, `AiAnalysis` | `Search` |

Os utilizadores da Web e do cliente de texto veem os mesmos dados, porque os dois usam a Gateway.

---

<!-- navegação entre páginas -->
[← Anterior: Instalação e execução](installation.md) · [Seguinte: Fluxos e algoritmos →](flows.md)
