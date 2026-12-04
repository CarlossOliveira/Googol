# 00 · Arquitetura e base do frontend

Base de todos os outros specs. Enunciado, secções 1 a 4: aplicação Web em MVC, servidor HTTP que é cliente do servidor RPC da Meta 1, pedidos AJAX e WebSockets.

## Decisões

| Decisão | Escolha | Porquê |
| --- | --- | --- |
| Framework | FastAPI (Python) | O enunciado aceita Spring Boot ou FastAPI. Reutiliza o `googol.proto`, os stubs gRPC e as peças da camada 1 do backend. |
| *View* | HTML estático + JavaScript (módulos ES) que consome uma API JSON | Escolha do autor. HTML separado do código (−5 na checklist). O servidor só devolve JSON, o escape é do JavaScript: texto do servidor entra sempre por `textContent`. |
| Cliente RPC | `GatewayClient` do backend | Já faz failover entre Gateways, voltas com pausas e `watch` de streams. Não se reescreve. |
| Tempo real | WebSocket do FastAPI, uma subscrição partilhada ao `WatchStats` | Um único stream para todos os browsers. Sem sondagem. |
| Sessões | Armazém em memória, cookie opaco `HttpOnly` | O token do GitHub nunca sai do servidor. Limite: várias instâncias precisam de *sticky sessions*. |
| Segredos | No `googol.properties` local, fora do git | Nunca no HTML, no JavaScript nem nos logs. |

## Requisitos

| Id | Requisito |
| --- | --- |
| RF-ARQ-01 | O servidor Web é um processo que arranca com `python src/webserver.py host:port`. |
| RF-ARQ-02 | Fala com o sistema só por RPC à Gateway. Nunca fala com os Barrels nem com os Downloaders. |
| RF-ARQ-03 | Usa todas as Gateways de `GATEWAYS` e relê a lista a cada pedido (princípio 1 do backend). |
| RF-ARQ-04 | Responde `GET /healthz` com `{"status": "ok"}` sem chamar a Gateway. |
| RNF-ARQ-01 | MVC: *model* em `types/` e `components/`, *view* em `static/` (HTML, CSS, JavaScript), *controller* em `controllers/` (rotas JSON e páginas). Nenhum HTML em ficheiros Python. |
| RNF-ARQ-07 | API JSON sob `/api`. Um erro é `{"error": {"code", "message"}}` com o estado HTTP certo. Fora de `/api`, um erro é uma página estática (`404.html` ou `error.html`). |
| RNF-ARQ-08 | JavaScript nunca lê texto do servidor como HTML (`innerHTML`, `insertAdjacentHTML`, `eval`…). Sem `<script>` nem `onclick` dentro do HTML, para a política CSP ser estrita. |
| RNF-ARQ-02 | Camadas, dependências só para baixo: `common/` → `types/` e `components/` → `controllers/` e `app.py`. Nada importa do mesmo nível. |
| RNF-ARQ-03 | Toda a definição ajustável está no `resources/googol.properties` (modelo `.example` versionado). Falta uma chave: `KeyError` no arranque. |
| RNF-ARQ-04 | Tipagem forte: `mypy --strict` e `ruff` (regras `D` e `ANN`) sem erros. |
| RNF-ARQ-05 | Toda a chamada a outro processo leva *timeout*. |
| RNF-ARQ-06 | Nenhum `print`: logs por `logging`, um registo por linha JSON, como no backend. |

## Desenho

```text
app/services/frontend/
  requirements.txt  requirements.dev.txt  ruff.toml  mypy.ini
  resources/googol.properties.example      modelo da configuração (googol.properties fica fora do git)
  scripts/setup.sh                         cria o .venv e instala as dependências
  src/webserver.py                         ponto de entrada (não se chama `web.py`: colidiria com o pacote `web/`)
  src/web/common/                          CAMADA 1: genérica, não conhece o Googol
  src/web/types/                           CAMADA 2: modelos de dados (TypedDict, dataclass)
  src/web/components/                      CAMADA 2: peças do domínio, uma coisa cada
  src/web/controllers/                     CAMADA 3: rotas FastAPI, só ligam peças
  src/web/app.py                           CAMADA 3: create_app liga tudo
  src/web/static/                          a view: páginas HTML, CSS e js/ (módulos ES, sem código inline)
  tests/                                   <nome>.test.py, unittest
```

A camada 1 e as peças genéricas do backend (`Config`, `Resources`, `Stubs`, `Backoff`, `Loop`, `is_safe_url`, `GatewayClient`) vêm de `app/services/backend/src`, que entra no `PYTHONPATH` junto com `src/` do frontend. O pacote do frontend chama-se `web` para não colidir com `services`.

### Configuração (secção "Web" do `googol.properties`)

| Chave | Uso |
| --- | --- |
| `GATEWAYS` | As Gateways, relida a cada pedido. |
| `GATEWAY_TIMEOUT`, `GATEWAY_ROUNDS`, `GATEWAY_PAUSE_MAX`, `RECONNECT_BACKOFF` | Prazo, voltas e pausas do `GatewayClient`. |
| `PAGE_SIZE`, `MAX_QUERY_LENGTH`, `MAX_URL_LENGTH` | Os mesmos valores da Gateway. |
| `LOG_DIR`, `LOG_MAX_BYTES`, `LOG_BACKUPS` | Logs. |

Cada spec seguinte acrescenta as suas chaves ao `.example`.

### Camadas

- `common/`: sem Googol. Cliente REST, sessões, OAuth 2.0.
- `components/`: sabem o que é um URL, uma pesquisa, uma Gateway. Cada uma faz uma coisa.
- `controllers/`: recebem o pedido HTTP, chamam peças e devolvem JSON (ou a página estática). Nenhuma lógica que caiba numa peça.

## Critérios de aceitação

- `python src/webserver.py localhost:8000` arranca e `GET /healthz` responde 200.
- `mypy`, `ruff check` e `ruff format --check` passam.
- Todos os testes `tests/*.test.py` passam por `sh tests/run_all.sh`.

## Testes

### U-ARQ-01 · `/healthz` sem Gateway
- **Requisito:** RF-ARQ-04.
- **Pré-condições:** Nenhuma Gateway a correr.
- **Passos:** `GET /healthz`.
- **Esperado:** 200 e `{"status": "ok"}`. Nenhuma chamada gRPC.
- **Resultado:** pass

### U-ARQ-02 · Configuração em falta
- **Requisito:** RNF-ARQ-03.
- **Passos:** Carregar as definições de um ficheiro sem `PAGE_SIZE`.
- **Esperado:** `KeyError` com o nome da chave.
- **Resultado:** pass

### U-ARQ-03 · Definições lidas do ficheiro
- **Requisito:** RNF-ARQ-03.
- **Passos:** Carregar o `googol.properties.example`.
- **Esperado:** Todas as definições têm o tipo certo (inteiros, segundos) e nenhuma falta.
- **Resultado:** pass

### U-ARQ-04 · Lista de Gateways relida
- **Requisito:** RF-ARQ-03.
- **Passos:** Mudar `GATEWAYS` no ficheiro e pedir a lista outra vez.
- **Esperado:** A lista nova, sem reiniciar.
- **Resultado:** pass

### U-ARQ-05 · Páginas de erro do site
- **Requisito:** RNF-ARQ-01, RNF-ARQ-07.
- **Passos:** `GET /nao-existe`, `POST /healthz`, `GET /api/nao-existe`.
- **Esperado:** Fora de `/api`: 404 e 405 com a página estática do site (HTML), sem *traceback*. Sob `/api`: JSON `{"error": {"code": "not_found", ...}}`.
- **Resultado:** pass

### U-ARQ-06 · Camadas só apontam para baixo
- **Requisito:** RNF-ARQ-02.
- **Passos:** Ler os `import` de cada módulo de `web/`.
- **Esperado:** `common` não importa de `web`; `types` só de `common`; `components` de `common` e `types`; `controllers` de `common`, `types` e `components`. Nenhuma pasta importa da própria.
- **Resultado:** pass

### N-ARQ-01 · Sem HTML nem `print` no código Python, JavaScript sem HTML dinâmico
- **Requisito:** RNF-ARQ-01, RNF-ARQ-06, RNF-ARQ-08 (e N-NFR-01 do spec 05).
- **Passos:** Procurar etiquetas HTML e `print(` nos ficheiros `.py` de `web/`; procurar `innerHTML`, `insertAdjacentHTML`, `eval` nos `.js`; procurar `<script>` com corpo e `onclick` nos `.html`.
- **Esperado:** Nenhuma ocorrência.
- **Resultado:** pass

## Como correr

```sh
sh app/services/frontend/scripts/setup.sh          # uma vez: .venv, dependências, googol.properties
sh app/services/frontend/tests/run_all.sh          # os testes
cd app/services/frontend && .venv/bin/mypy && .venv/bin/ruff check .
```
