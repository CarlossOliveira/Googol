# Estrutura do código

```text
app/services/frontend/   (dentro de app/services/; reutiliza o código do backend, ver abaixo)
├── resources/
│   ├── googol.properties                  # configuração (local, fora do git)
│   ├── googol.properties.example          # o modelo versionado
│   └── scripts/                           # build_docs.sh, deps.py, api_pages.py: geram a documentação
├── scripts/                               # setup.sh (venv e dependências) e preflight.sh (verificação antes da demonstração)
├── mkdocs.yml                             # site da documentação (MkDocs)
├── docs/
│   ├── pages/                             # as páginas que estás a ler
│   └── specs/                             # specs 00 a 06 (requisitos, desenho e resultados dos testes)
├── requirements.txt
├── requirements.dev.txt
├── tests/                                 # *.test.py (unittest), js/ (node --test), e2e/ (Playwright, à mão) e run_all.sh
├── data/                                  # logs em data/logs e certificados em data/secrets (fora do git)
└── src/
    ├── webserver.py                       # arranque do servidor: python src/webserver.py host:port
    └── web/                               # o pacote (um web.py colidiria com ele)
        ├── app.py                         # camada 3: create_app liga controladores e peças
        ├── controllers/                   # camada 3: uma rota (ou um par) por ficheiro
        │   ├── pages.py                   #   as quatro páginas HTML
        │   ├── indexing.py                #   POST /api/index
        │   ├── search.py                  #   GET /api/search e /api/inlinks
        │   ├── stats.py                   #   WS /ws/stats
        │   ├── github.py                  #   OAuth 2.0 e POST /api/github/index
        │   ├── analysis.py                #   GET /api/analysis
        │   ├── security.py                #   cabeçalhos de segurança e verificação de Origin
        │   └── health.py                  #   GET /healthz
        ├── components/                    # camada 2: as peças de negócio
        │   ├── gateway_api.py             #   GatewayApi (as chamadas às Gateways, erros traduzidos)
        │   ├── stats_hub.py               #   StatsHub e Subscriber (um stream para todos os browsers)
        │   ├── stats_format.py            #   StatsResponse → StatsView
        │   ├── github_files.py            #   GithubFiles (/search/code)
        │   ├── ai_analysis.py             #   AiAnalysis (chat completions)
        │   ├── inputs.py                  #   a validação do que vem do browser
        │   └── problem.py                 #   problemas (RFC 9457) e o cabeçalho Link (RFC 8288)
        ├── types/                         # camada 2: tipos sem comportamento
        │   ├── settings.py                #   Settings (limites e tempos), ai_settings.py, github_settings.py
        │   ├── api_error.py               #   ApiError
        │   ├── problem.py                 #   Problem (o corpo de um erro)
        │   ├── search_page.py             #   Result, SearchResults, SearchPage
        │   └── stats_view.py              #   StatsView, BarrelView
        ├── common/                        # camada 1: genérico, não sabe o que é um Barrel nem uma pesquisa
        │   ├── rest/                      #   RestClient, RestResponse, RestError (urllib)
        │   ├── oauth/                     #   OAuthClient (fluxo do código de autorização), OAuthError
        │   └── session/                   #   SessionStore (sessões em memória com validade)
        └── static/                        # a view
            ├── *.html, app.css            #   quatro páginas, a 404, a de erro e o estilo
            └── js/                        #   um módulo por página, mais a lógica pura (*_view.js, results.js, ...)
```

O servidor reutiliza o código partilhado de `app/shared/src` (`PYTHONPATH=src:../../shared/src:../backend/src`): `Config`, `Resources`, `GatewayClient`, `Loop`, `start_logging`, `is_safe_url` e o código gRPC gerado (`stubs.proto`). Não copia nada.

## Camadas de abstração

O código tem três camadas, de baixo para cima, com a mesma regra do backend:

1. **Camada 1** (`common/`): componentes genéricos. Um `RestClient` serve o GitHub e a IA, e não sabe de nenhum dos dois.
2. **Camada 2** (`components/` e `types/`): as peças de negócio e os tipos. Uma peça pode usar `common/` e `types/`.
3. **Camada 3** (`controllers/` e `app.py`): só ligam as peças e guardam a política. Um controlador não tem lógica que caiba numa peça.

Uma peça só conhece as camadas inferiores, e o que precisa de cima recebe-o por argumento (o `StatsHub` recebe a função que dá as estatísticas, os controladores recebem as peças já construídas). O teste `tests/arch.test.py` verifica os `import`s de todos os módulos.

| Pasta | Pode importar de |
| ----- | ---------------- |
| `common/` | `common/` |
| `types/` | `common/` |
| `components/` | `common/`, `types/` |
| `controllers/` | `common/`, `types/`, `components/` |

O MVC fica assim: o **modelo** são os tipos e as peças (e o backend por trás), a **view** são os ficheiros de `static/`, e os **controladores** são as rotas de `controllers/`. O HTML está separado do Python: as páginas não têm lógica nem dados, e o JavaScript pede-os à API.

```mermaid
flowchart TB
    web["webserver.py<br/>arranque"]

    subgraph L3["CAMADA 3 · controladores e ligação"]
        App["app.py<br/>create_app"]
        Ctl["controllers/<br/>pages · indexing · search · stats<br/>github · analysis · security · health"]
    end

    subgraph L2["CAMADA 2 · peças e tipos"]
        GatewayApi["GatewayApi"]
        StatsHub["StatsHub"]
        StatsFormat["stats_format"]
        GithubFiles["GithubFiles"]
        AiAnalysis["AiAnalysis"]
        Inputs["inputs"]
        Problem["problem"]
        Types["types/<br/>Settings · ApiError · StatsView · ..."]
    end

    subgraph L1["CAMADA 1 · genérico (common/)"]
        Rest["RestClient"]
        OAuth["OAuthClient"]
        Sessions["SessionStore"]
    end

    subgraph EXT["Backend (documentado à parte)"]
        Backend["Gateways · GatewayClient · Config<br/>código gRPC gerado"]
    end

    web --> App
    web --> Backend
    App --> Ctl
    App --> Types
    Ctl --> GatewayApi
    Ctl --> StatsHub
    Ctl --> GithubFiles
    Ctl --> AiAnalysis
    Ctl --> Inputs
    Ctl --> Problem
    Ctl --> Sessions
    Ctl --> OAuth
    GatewayApi --> Backend
    StatsHub --> Backend
    StatsFormat --> Backend
    GithubFiles --> Rest
    GithubFiles --> Backend
    AiAnalysis --> Rest
    Inputs --> Backend
    OAuth --> Rest

    classDef l3 fill:#fde2e4,stroke:#c0392b,color:#222
    classDef l2 fill:#fff3cd,stroke:#b8860b,color:#222
    classDef l1 fill:#d4edda,stroke:#2e7d32,color:#222
    classDef ext fill:#e8e8e8,stroke:#777,color:#222
    class web,App,Ctl l3
    class GatewayApi,StatsHub,StatsFormat,GithubFiles,AiAnalysis,Inputs,Problem,Types l2
    class Rest,OAuth,Sessions l1
    class Backend ext
```

---

<!-- navegação entre páginas -->
[← Anterior: Contrato da API Web](contract.md) · [Seguinte: Arquitetura e dependências →](architecture.md)
