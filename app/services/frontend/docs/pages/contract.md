# Contrato da API Web

As páginas, a API JSON e o WebSocket que o servidor Web oferece aos browsers. O contrato com as Gateways é o `googol.proto` do backend (ver o contrato gRPC do backend em `app/services/backend/docs/pages/contract.md`).

A API segue os standards:

- **Sucesso:** o próprio recurso, com estado 2xx e sem envelope.
- **Erro:** `application/problem+json` (RFC 9457), construído só por `components/problem.py`.
- **Paginação:** a pesquisa diz onde estão as outras páginas no cabeçalho `Link` (RFC 8288).
- **Cabeçalhos:** 503 leva `Retry-After`, 405 leva `Allow`, 401 leva `WWW-Authenticate`.

Os pedidos que enviam um corpo usam `application/json` (outro tipo dá 415). Os que alteram algo só se aceitam com `Origin` deste site (ver [Fluxos e algoritmos](flows.md)).

## Páginas

| Rota | Página |
| ---- | ------ |
| `GET /` | Indexar um URL |
| `GET /search?q=&page=` | Pesquisa, com a análise por IA e a indexação de ficheiros do GitHub |
| `GET /inlinks?url=` | As páginas que ligam para um URL |
| `GET /stats` | Estatísticas em tempo real |
| `GET /healthz` | `{"status": "ok"}`; não chama nenhuma Gateway (serve verificações de *deploy* e a demonstração) |

As páginas também respondem a `HEAD`. Um endereço que não existe tem a sua própria página 404, sem traceback.

## API JSON

| Método e rota | Faz | Sucesso |
| ------------- | --- | ------- |
| `POST /api/index` `{"url"}` | Põe um URL na fila de uma Gateway (`IndexUrl`) | `202` `{"url"}` com o URL como o servidor o entendeu |
| `GET /api/search?q=&page=` | Uma página de resultados, os mais ligados primeiro | `200` `{query, page, page_size, results: [{url, title, snippet}]}` e `Link` |
| `GET /api/inlinks?url=` | As páginas conhecidas que ligam para o URL | `200` `{url, urls: [...]}` |
| `GET /api/analysis?q=&page=` | Análise por IA dos resultados dessa página | `200` `{query, text, empty, enabled}` |
| `GET /api/github/session` | Se a integração está ligada e se este browser já iniciou sessão | `200` `{enabled, authenticated}` |
| `POST /api/github/index` `{"q"}` | Indexa até `GITHUB_FILES` ficheiros do GitHub com os termos | `200` `{query, files: [{url, status}], queued, already_known, failed}` |
| `GET /auth/github/login?next=` | Envia o browser ao GitHub (passo 1 do OAuth 2.0) | `302` |
| `GET /auth/github/callback` | O GitHub devolve o utilizador (passo 2); troca o código por um token | `302` para `next`, com `?github=ready` (ou `denied`, `error`, `disabled`) |

Exemplo de uma pesquisa:

```http
GET /api/search?q=universidade+coimbra&page=0 HTTP/1.1

HTTP/1.1 200 OK
Link: </api/search?q=universidade+coimbra&page=1>; rel="next"
Content-Type: application/json

{"query": "universidade coimbra", "page": 0, "page_size": 10,
 "results": [{"url": "https://www.uc.pt/", "title": "Universidade de Coimbra", "snippet": "…"}]}
```

Notas:

- `page` é um inteiro de 0 a `MAX_PAGE`. Não há `total_pages`, porque o Barrel não conta os resultados.
- `status` de cada ficheiro do GitHub é `queued`, `already_known` ou `failed`.
- `/api/analysis` responde `enabled: false` (e `text` vazio) com a IA desligada, e `empty: true` quando não há nada para analisar. Nos dois casos o estado é 200.
- Os `GET` das rotas `/api/` também respondem a `HEAD`.

## Erros

Um erro é sempre `application/problem+json`:

```json
{
  "type": "/problems/query-too-long",
  "title": "Bad Request",
  "status": 400,
  "detail": "A pesquisa tem 250 caracteres e o limite é 200. Escreva menos palavras.",
  "instance": "/api/search"
}
```

`type` é `/problems/` mais o código com `-` em vez de `_`. `title` é a frase padrão do estado HTTP. `detail` é uma frase em português, com o valor, o limite e o que fazer. Não é um endereço que se sirva: é só um nome.

| Estado | Código | Quando |
| ------ | ------ | ------ |
| 400 | `empty_url`, `invalid_url` | URL vazio, ou que não é `http`/`https` simples, ou maior que `MAX_URL_LENGTH` |
| 400 | `empty_query`, `query_too_long` | Pesquisa vazia, ou maior que `MAX_QUERY_LENGTH` |
| 400 | `invalid_page` | A página não é um inteiro de 0 a `MAX_PAGE` |
| 400 | `invalid_request` | Um campo do pedido falta ou não é válido, ou a Gateway recusou o pedido |
| 400 | `invalid_state` | O `state` do OAuth falta, é diferente ou já foi usado |
| 400 | `github_bad_query` | O GitHub recusou os termos (422) |
| 401 | `github_login_required` | Falta iniciar sessão no GitHub, ou o token foi recusado |
| 403 | `forbidden_origin` | Um pedido que altera algo veio de outro sítio |
| 404 | `not_found` | O endereço da API não existe |
| 405 | `method_not_allowed` | Método não permitido nesse endereço (`Allow` diz quais) |
| 409 | `already_known` | A Gateway já conhece o URL (indexado ou na fila) |
| 415 | `unsupported_media_type` | O corpo não é `application/json` |
| 429 | `github_rate_limited`, `ai_rate_limited` | Excesso de pedidos ao GitHub ou à IA |
| 502 | `gateway_error`, `github_unavailable`, `ai_unavailable`, `ai_bad_answer` | Um serviço respondeu com um erro ou com algo que não se lê |
| 503 | `unavailable` | Nenhuma Gateway respondeu, ou não há Gateways configuradas |
| 503 | `no_barrels` | Não há nenhum Barrel ativo |
| 503 | `recovering` | Os Barrels estão a sincronizar entre si: tentar daqui a pouco |
| 503 | `queue_full` | A fila de URLs de todas as Gateways está cheia |
| 503 | `github_disabled`, `ai_disabled` | A integração está desligada neste servidor |
| 504 | `timeout` | A Gateway demorou mais que `GATEWAY_TIMEOUT` |
| 500 | `server_error` | Um erro interno (o traceback fica só no log) |

## WebSocket `/ws/stats`

O servidor envia um objeto JSON ao ligar e depois **um por cada mudança**. Nunca envia um igual ao anterior, e o browser não envia nada (o que enviar é ignorado).

```json
{
  "status": "ok",
  "top_searches": ["universidade coimbra", "sistemas distribuídos"],
  "indexed_pages": 120,
  "barrels": [
    {"address": "localhost:9101", "size": 120, "state": "synced", "avg_ds": 3.0, "avg_text": "3,0 ds"},
    {"address": "localhost:9102", "size": 118, "state": "syncing", "avg_ds": 0.0, "avg_text": "—"}
  ]
}
```

- `status` é `ok`, ou `unavailable` quando nenhuma Gateway envia estatísticas (as outras chaves vêm vazias).
- `top_searches` são as 10 pesquisas mais comuns, somadas pelos Barrels.
- `state` de um Barrel é `synced`, `syncing` (atrasado, sem pesquisas) ou `down` (listado e sem responder).
- `avg_ds` é o tempo médio de resposta às pesquisas, em décimas de segundo, e `avg_text` é o mesmo já em texto.

O servidor fecha a ligação com o código 1008 se a página que a abriu não veio deste servidor (`Origin`), e com 1013 se já há `WS_MAX_CLIENTS` browsers ligados. Em HTTPS usa-se `wss://`.

---

<!-- navegação entre páginas -->
[← Anterior: Configuração](configuration.md) · [Seguinte: Estrutura do código →](code_structure.md)
