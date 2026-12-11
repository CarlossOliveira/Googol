# Googol · Frontend Web (Meta 2)

Interface Web do Googol, o motor de pesquisa de páginas Web de Sistemas Distribuídos 2026/27. Um servidor FastAPI serve páginas HTML estáticas com JavaScript e uma API JSON. O servidor é cliente da Gateway do backend por gRPC e empurra as estatísticas para o browser por WebSocket. Integra o GitHub (OAuth 2.0) e uma API de IA por REST.

A documentação completa (visão geral, fluxos, configuração, contrato da API, estrutura do código e limitações) está em `docs/pages/`, no mesmo formato da do backend. Gera-se com `sh services/frontend/resources/scripts/build_docs.sh`.

Funcionalidades: indexar um URL, pesquisar (páginas de 10, ordenadas por ligações recebidas), ver as páginas que ligam a um resultado, estatísticas em tempo real, indexar ficheiros do GitHub e análise dos resultados por IA.

## Arquitetura

```mermaid
flowchart LR
    B[Browser] -- "HTTP(S): HTML, JS, API JSON" --> W[Servidor Web FastAPI]
    B -- "WebSocket /ws/stats" --> W
    W -- "gRPC: IndexUrl, Search, Inlinks, WatchStats" --> G[Gateway]
    G --> R1[Barrel 1]
    G --> R2[Barrel 2]
    D[Downloader] -- "NextUrl, AddUrls" --> G
    D --> R1
    D --> R2
    W -- "REST + OAuth 2.0" --> GH[GitHub]
    W -- "REST chat completions" --> AI[Serviço de IA]
```

O código está em `src/web/`, por camadas (dependências só para baixo): `common/` (REST, OAuth, sessões) → `types/` e `components/` (peças do domínio) → `controllers/` (rotas) e `app.py`. A *view* é `src/web/static/` (HTML, CSS, módulos JavaScript). Reutiliza do backend `Config`, `Resources`, `Stubs`, `GatewayClient` e `is_safe_url`. Os specs e os testes estão em [docs/specs/](docs/specs/README.md).

## Requisitos

- Python 3.14, Node 20 ou superior (só para os testes de JavaScript).
- O backend a funcionar (Gateway, Barrels, Downloader): ver `app/services/backend/docs/pages/installation.md`.
- Para o GitHub: uma *OAuth App* em https://github.com/settings/developers. Para a IA: uma chave de uma API *chat completions* (ou Ollama local, sem chave).

## Configuração

Tudo está em `resources/googol.properties` (local, fora do git). O modelo versionado é `resources/googol.properties.example`, que o `setup.sh` copia se o ficheiro faltar. As chaves estão comentadas no modelo. O ficheiro pode importar outro com `include=<caminho>` (relativo; o que vem depois sobrepõe), se quiseres separar a configuração em vários ficheiros. As principais:

| Chave | Para quê |
| --- | --- |
| `GATEWAYS` | Gateways que o servidor usa (`host:porta`, separadas por vírgulas). Relida a cada pedido. |
| `HTTPS_ENABLED`, `SSL_CERT`, `SSL_KEY` | HTTPS opcional. Certificado e chave em `data/secrets/` (fora do git). |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `GITHUB_REDIRECT_URI` | Integração com o GitHub (desligada se vazios). |
| `AI_ENABLED`, `AI_API_URL`, `AI_API_KEY`, `AI_MODEL` | Análise por IA (desligada por omissão). |

## Deploy

```sh
sh tooling/scripts/setup.sh               # .venv partilhado (app/shared/.venv), dependências, código gRPC e googol.properties
$EDITOR app/services/frontend/resources/googol.properties           # pelo menos GATEWAYS (as mesmas Gateways do backend)
shared/.venv/bin/python services/frontend/src/webserver.py --http 0.0.0.0:8000
```

Para usar outro ficheiro de configuração: `... src/webserver.py --config CAMINHO --http 0.0.0.0:8000`; sem HTTPS só `--http` (`--https` dá erro); com `HTTPS_ENABLED=true` usa `--http ENDEREÇO` (redireciona, opcional) e `--https ENDEREÇO`; ENDEREÇO é `ip:porta` ou só a porta. Abrir `http://<máquina>:8000/`. Para HTTPS, gerar o certificado de teste indicado no modelo, pôr `HTTPS_ENABLED=true` e reiniciar.

### Em duas máquinas (defesa)

| Máquina | Corre | Configuração |
| --- | --- | --- |
| #1 | Gateway, 1 Barrel, 1 Downloader, cliente RPC | `GATEWAYS` e `BARRELS` do backend com o IP da #1 e o da #2 (nunca `localhost`) |
| #2 | 1 Barrel, servidor Web, browser | `BARRELS` do backend igual ao da #1; `GATEWAYS` do frontend com o IP da #1 |

Antes da demonstração: `sh scripts/preflight.sh <host:porta do servidor Web>` verifica o servidor, a pesquisa e as integrações. O roteiro está em [docs/specs/06-defesa.md](docs/specs/06-defesa.md).

## Operação

- Testes: `sh services/frontend/tests/run_all.sh` (Python, com Barrels, Gateway e Downloader reais em portas efémeras, e JavaScript).
- Testes no browser: `tests/e2e/server.py` e `tests/e2e/run.py` (precisam de Playwright e de um Chromium; ver o início de cada um).
- Verificações: `(cd services/frontend && ../../shared/.venv/bin/ruff check . && ../../shared/.venv/bin/mypy)`.
- Logs: `data/logs/web-<host>-<porta>.jsonl` (uma linha JSON por registo).
- Saúde: `GET /healthz` (não chama a Gateway).

## Troubleshooting

| Sintoma | Causa provável |
| --- | --- |
| A pesquisa diz "Não há Barrels ativos" | Os Barrels não estão a correr ou não estão em `BARRELS` do backend. |
| A pesquisa diz "O sistema está a recuperar" | Os Barrels estão a sincronizar entre si; tentar daqui a pouco. |
| "Serviço indisponível" | Nenhuma Gateway de `GATEWAYS` responde (IP, porta ou *firewall*). |
| O botão do GitHub diz "integração desligada" | `GITHUB_CLIENT_ID` ou `GITHUB_CLIENT_SECRET` vazios. |
| O GitHub volta com erro após autorizar | O `GITHUB_REDIRECT_URI` não é igual ao registado na *OAuth App*. |
| A análise por IA diz "desligada" | `AI_ENABLED=false` (por omissão). |
| `HTTPS_ENABLED is true but … does not exist` | Falta o certificado ou a chave em `data/secrets/`. |
| Estatísticas sempre em "A reconectar…" | O servidor Web não consegue seguir o `WatchStats`: ver os logs. |

## Limites conhecidos

- Os ficheiros do GitHub entram pelo `html_url` (a página do ficheiro, HTML), porque o Downloader do backend só indexa `text/html`. Indexa-se o texto da página, e não só o conteúdo do ficheiro.
- As sessões vivem em memória: um reinício desliga todos, e duas instâncias do servidor Web precisam de *sticky sessions*.
- Os testes no browser cobrem o roteiro principal (`tests/e2e/`); o telemóvel, o GitHub e a IA com chaves reais são manuais.
