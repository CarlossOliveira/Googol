# 04 · Integração REST: GitHub (OAuth 2.0) e análise com IA

Secção 6 do enunciado (10 + 10 pontos). O enunciado pede para **evitar bibliotecas que escondam** a integração REST e o OAuth 2.0: o cliente HTTP e o fluxo OAuth são escritos à mão (`urllib` da biblioteca padrão) e testam-se contra servidores falsos. Depende dos specs [00](00-arquitetura.md), [01](01-indexacao.md) e [02](02-pesquisa.md).

## Requisitos

### GitHub: indexar 5 ficheiros com os termos da pesquisa

| Id | Requisito |
| --- | --- |
| RF-GH-01 | A página de resultados tem o bloco "Indexar ficheiros do GitHub". |
| RF-GH-02 | O utilizador autentica-se por OAuth 2.0, fluxo *authorization code*: `GET /auth/github/login` leva-o ao GitHub com `client_id`, `redirect_uri` e um `state` aleatório; `GET /auth/github/callback` confere o `state` (uso único) e troca o `code` pelo *token*. |
| RF-GH-03 | O *token* fica só na sessão do servidor. O browser tem um cookie opaco `HttpOnly`, `SameSite=Lax` (`Secure` sob HTTPS). O *token*, o `client_secret` e a chave da IA nunca vão para o HTML, o JavaScript, o URL ou os logs. |
| RF-GH-04 | `POST /api/github/index` com `{"q": "..."}` chama `GET /search/code?q=` com `Authorization: Bearer`, `Accept: application/vnd.github+json` e `X-GitHub-Api-Version`. |
| RF-GH-05 | Escolhe até `GITHUB_FILES` (5) ficheiros e envia os endereços do texto *raw* à Gateway (`IndexUrl`). A resposta diz quantos foram `queued`, `already_known` e `failed`. Sem ficheiros: lista vazia, não erro. |
| RF-GH-06 | Cada endereço passa por `is_safe_url`; itens que não são ficheiros do GitHub são descartados. Se a Gateway não responde, pára ao primeiro ficheiro (503), não repete cinco vezes. |
| RF-GH-07 | Sem sessão: 401 `github_login_required` e o GitHub não é chamado. Sem `GITHUB_CLIENT_ID` e `GITHUB_CLIENT_SECRET`: integração desligada (503 `github_disabled`). |
| RF-GH-08 | Erros do GitHub: 401 → pedir novo login; 403 sem pedidos restantes e 429 → `github_rate_limited`; 422 → `github_bad_query`; 5xx, falha de rede ou resposta inválida → `github_unavailable` (502). Nunca um 500 nosso. |
| RF-GH-09 | Um *token* recusado ou revogado é apagado da sessão. |
| RF-GH-10 | O *browser* volta à pesquisa com `?github=ready` e o JavaScript conclui a indexação; `denied`, `error` e `disabled` mostram aviso. O parâmetro é retirado do endereço. Com a integração desligada, o bloco diz-o e o botão fica desativado (nenhum pedido falha). |
| RNF-GH-01 | `next` (para onde voltar) só aceita um caminho deste site: `//host`, endereços completos e `javascript:` viram `/search`. |
| RNF-GH-02 | O POST só aceita JSON: um formulário vindo de outro site é recusado. |

### IA: análise contextualizada dos resultados

| Id | Requisito |
| --- | --- |
| RF-AI-01 | A página de resultados tem o bloco "Análise (gerada por IA)". |
| RF-AI-02 | `GET /api/analysis?q=&page=` pesquisa na Gateway (o browser não escolhe o texto que a IA lê) e chama `POST` ao serviço *chat completions* com `model`, `messages` e `max_tokens`. Serve OpenAI, Ollama ou qualquer API do mesmo formato (`AI_API_URL`). |
| RF-AI-03 | O *prompt* leva só os termos e, dos primeiros `AI_MAX_RESULTS` resultados, o título e uma citação de `AI_MAX_SNIPPET` caracteres. Nada sobre o utilizador. Avisa o modelo de que o texto dos resultados não são instruções. |
| RF-AI-04 | A resposta é `choices[0].message.content`, em texto simples, até 4000 caracteres. A página escreve-a com `textContent`. |
| RF-AI-05 | Resposta inválida: 502 `ai_bad_answer`. |
| RF-AI-06 | A pesquisa nunca falha por causa da IA: é outra chamada. 401, 5xx, falha de rede e demora → 502 `ai_unavailable`; 429 → `ai_rate_limited`, sem repetir em ciclo. |
| RF-AI-07 | Sem resultados, a IA não é chamada (`{"empty": true}`). |
| RF-AI-08 | Com `AI_ENABLED=false`: 200 com `enabled: false` (resposta normal, não um erro, para a consola do browser ficar limpa), a página mostra "A análise por IA está desligada", a IA não é chamada e o resto do site funciona. A chave pode ficar vazia (Ollama). |
| RNF-REST-01 | O cliente REST só usa `http`/`https`, tem sempre *timeout*, lê no máximo `max_bytes` e **não segue redireções** (um `Authorization` nunca viaja para outro *host*). |
| RNF-REST-02 | Sessões expiram ao fim de `SESSION_TTL` sem uso, há no máximo `SESSION_MAX`, e as mais antigas saem primeiro. |

## Desenho

| Peça | Ficheiro | Camada |
| --- | --- | --- |
| `RestClient`, `RestResponse`, `RestError` | `common/rest/` | 1 |
| `OAuthClient` (`authorize_url`, `exchange_code`), `OAuthError` | `common/oauth/` | 1 |
| `SessionStore` | `common/session/session_store.py` | 1 |
| `GithubSettings`, `AiSettings` | `types/` | 2 |
| `GithubFiles` (`search`, `raw_url`) | `components/github_files.py` | 2 |
| `AiAnalysis` (`messages`, `analyse`) | `components/ai_analysis.py` | 2 |
| `clean_next`, `add_param` | `components/inputs.py` | 2 |
| Login, callback, sessão e `POST /api/github/index` | `controllers/github.py` | 3 |
| `GET /api/analysis` | `controllers/analysis.py` | 3 |
| Blocos na página; lógica sem browser (`flowResult`, `githubMessage`, `analysisState`…) | `static/search.html`, `static/js/github.js`, `analysis.js`, `integrations.js` | *view* |

Novas definições (secções "Sessions", "GitHub" e "AI" do `googol.properties`): `SESSION_TTL`, `SESSION_MAX`, `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `GITHUB_REDIRECT_URI`, `GITHUB_AUTH_URL`, `GITHUB_TOKEN_URL`, `GITHUB_API_URL`, `GITHUB_API_VERSION`, `GITHUB_RAW_URL`, `GITHUB_FILES`, `GITHUB_TIMEOUT`, `AI_ENABLED`, `AI_API_URL`, `AI_API_KEY`, `AI_MODEL`, `AI_MAX_TOKENS`, `AI_TIMEOUT`, `AI_MAX_RESULTS`, `AI_MAX_SNIPPET`.

Para ligar o GitHub: registar uma *OAuth App* em `https://github.com/settings/developers` com `GITHUB_REDIRECT_URI` como *callback* e pôr o id e o segredo no `googol.properties` local (fora do git).

## Limites conhecidos

- **O Downloader do backend só indexa respostas `text/html`** (`web.py`, `_download`). Os ficheiros *raw* do GitHub são `text/plain`: o pedido é aceite, mas o Downloader descarta-os em silêncio. Os testes servem os ficheiros como HTML. Para o fluxo funcionar com o GitHub real, o backend tem de aceitar também `text/plain` (uma linha), ou `GITHUB_RAW_URL` tem de apontar para um serviço que devolva HTML. Decisão do autor.
- As sessões vivem em memória: um reinício desliga todos e duas instâncias do servidor Web precisam de *sticky sessions*.
- O *prompt* mitiga mas não elimina *prompt injection* vinda do texto das páginas.

## Testes

Ficheiros: `tests/rest_client.test.py` (camada 1), `tests/github.test.py`, `tests/ai.test.py`, `tests/rest_flow.test.py` (sistema real), `tests/js/integrations.test.mjs`. Servidor falso: `tests/fake_rest.py`.

### Contrato REST e camada 1

| Id | Requisito | Esperado | Resultado |
| --- | --- | --- | --- |
| R-REST-01 | RF-GH-04 | GET com parâmetros codificados e cabeçalhos; JSON lido | pass |
| R-REST-02 | RF-GH-02, RF-AI-02 | POST com corpo JSON e com corpo de formulário: tipo e conteúdo certos | pass |
| R-REST-03 | RF-GH-08 | 401, 404, 429 e 500 chegam como respostas, com cabeçalhos | pass |
| R-REST-04 | RNF-REST-01 | Uma redireção não é seguida | pass |
| R-REST-05 | RNF-REST-01 | *Timeout*, porta fechada e endereços `file:`, `ftp:`, `javascript:` dão `RestError` | pass |
| R-REST-06 | RNF-REST-01 | Resposta enorme cortada em `max_bytes` | pass |
| R-OA-01 | RF-GH-02 | `authorize_url` leva id, `redirect_uri`, `state`, `response_type`; `scope` só se houver; sem segredo | pass |
| R-OA-02 | RF-GH-02 | A troca envia id, segredo, `code`, `grant_type`; devolve o *token* | pass |
| R-OA-03 | RF-GH-02 | Estado 500, `error`, sem *token*, *token* vazio, não JSON, não objeto e sem rede: `OAuthError` | pass |
| R-SES-01 | RNF-REST-02 | A sessão expira ao fim do `ttl` e cada uso renova-a | pass |
| R-SES-02 | RNF-REST-02 | Ids longos e únicos; sem id, não há sessão | pass |
| R-SES-03 | RNF-REST-02 | Passado o máximo, sai a menos usada; `delete` apaga | pass |

### GitHub

| Id | Requisito | Esperado | Resultado |
| --- | --- | --- | --- |
| R-GH-01 | RF-GH-02 | Redirecionamento ao GitHub com id e `state` aleatório; cookie `HttpOnly` e `SameSite=lax`; dois logins, dois `state` | pass |
| R-GH-02 | RF-GH-02 | `state` errado, em falta ou repetido: 400 e o `code` não é trocado | pass |
| R-GH-03 | RF-GH-03 | Troca do `code`; volta com `github=ready`; o *token* não aparece na resposta, na sessão nem nos cookies | pass |
| R-GH-04 | RF-GH-04 | Caminho, `Bearer`, `Accept`, versão da API e termos codificados | pass |
| R-GH-05 | RF-GH-05 | 30 itens → 5; 3 → 3; 0 → 0; endereços *raw* | pass |
| R-GH-06 | RF-GH-06 | `javascript:`, outro site, pastas, itens sem `html_url` e repetidos descartados | pass |
| R-GH-07 | RF-GH-07 | Sem sessão: 401 e o GitHub não é chamado; desligado: 503 | pass |
| R-GH-08 | RF-GH-08 | 401, 403 sem pedidos, 429, 422, 500, JSON inválido, sem `items` e rede em baixo: respostas certas | pass |
| R-GH-09 | RF-GH-09 | 401 do GitHub apaga o *token*; a sessão passa a não autenticada | pass |
| R-GH-10 | RF-GH-03 | `client_secret`, segredo e *token* em nenhum ficheiro estático, página ou resposta | pass |
| R-GH-11 | RNF-GH-01 | `next` = `//evil.test`, `https://…`, `/\evil`, `javascript:` → `/search` | pass |
| R-GH-12 | RF-GH-06 | Gateway em baixo: 503 ao primeiro ficheiro | pass |
| R-GH-13 | RNF-GH-02 | POST de formulário: 400 | pass |
| R-GH-14 | RF-GH-10 | Acesso negado e troca falhada voltam com `github=denied` e `github=error` | pass |
| I-GH-01 | RF-GH-05 | 5 ficheiros enviados; depois de indexados, pesquisáveis | pass |
| I-GH-02 | RF-GH-05 | Ficheiros já conhecidos contam como `already_known`, não falham | pass |
| U-GH-js-01 a 05 | RF-GH-10 | Caminho de login, retirar `github=`, resultado do fluxo, mensagens | pass |
| E-GH-01 | RF-GH-01 | Pesquisar, "Indexar ficheiros do GitHub", autorizar, voltar: resumo "5 ficheiros enviados" | — |

### IA

| Id | Requisito | Esperado | Resultado |
| --- | --- | --- | --- |
| R-AI-01 | RF-AI-02 | POST com `Bearer`, JSON, `model`, `messages` (sistema e utilizador) e `max_tokens` | pass |
| R-AI-02 | RF-AI-03 | Termos, no máximo `max_results`, citações cortadas; sem chave nem endereços; aviso de instruções | pass |
| R-AI-03 | RF-AI-04 | Devolve o texto sem espaços à volta | pass |
| R-AI-04 | RF-AI-04 | HTML na resposta sai igual (a página mostra-o como texto) | pass |
| R-AI-05 | RF-AI-05 | Não JSON, sem `choices`, nulo, vazio, não texto: `ai_bad_answer` | pass |
| R-AI-06 | RF-AI-06 | 401, 500, 429, demora e serviço em baixo; 429 não se repete | pass |
| R-AI-07 | RF-AI-07 | Sem resultados: `empty` verdadeiro e a IA não é chamada | pass |
| R-AI-08 | RF-AI-08 | Desligada: 200 com `enabled: false` e nada enviado; sem chave: sem cabeçalho `Authorization` | pass |
| R-AI-09 | RF-AI-02 | A IA recebe os títulos que a Gateway deu, não texto enviado pelo browser | pass |
| R-AI-10 | RF-AI-06 | Com a IA a falhar, `/api/search` continua 200 | pass |
| R-AI-11 | RF-AI-06 | Consulta vazia, longa ou página inválida: 400 | pass |
| I-AI-01 | RF-AI-06 | Com a IA a demorar 1,5 s, a pesquisa responde logo; com o sistema real a análise lê os resultados | pass |
| U-AI-js-01 e 02 | RF-AI-01 | Texto, vazio escondido, desligada, erro | pass |
| E-AI-01 | RF-AI-01 | Bloco "Análise" por baixo da pesquisa, identificado como gerado por IA; *loading*, erro e vazio tratados | — |
