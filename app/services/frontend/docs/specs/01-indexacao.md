# 01 · Indexar URLs

Requisitos 1 e 2 do enunciado (10 + 10 pontos). Gateway: `IndexUrl` (`INVALID_ARGUMENT`, `ALREADY_EXISTS`, `RESOURCE_EXHAUSTED`, `UNAVAILABLE`). Depende do [spec 00](00-arquitetura.md).

## Requisitos

| Id | Requisito |
| --- | --- |
| RF-IDX-01 | A página `/` tem um formulário para introduzir um URL e indexá-lo. |
| RF-IDX-02 | O envio é por AJAX: a página não recarrega. Sem resposta imediata mostra "A enviar…" e o botão fica desativado. |
| RF-IDX-03 | `POST /api/index` com `{"url": "..."}` valida o URL no servidor e pede a indexação à Gateway. Responde 202 com `{"status": "queued", "url": "..."}`. |
| RF-IDX-04 | Validação: sem espaços à volta, só `http`/`https`, sem espaços, caracteres de controlo ou `user:pass@`, no máximo `MAX_URL_LENGTH` caracteres. Falha: 400 `empty_url` ou `invalid_url`, sem chamar a Gateway. |
| RF-IDX-05 | Erros da Gateway viram respostas claras: `already_known` (409), `queue_full` (429), `unavailable` e `no_barrels` (503), `recovering` (503), `timeout` (504), `invalid_request` (400), `gateway_error` (502). Nunca texto bruto de gRPC. |
| RF-IDX-06 | Um URL já conhecido (409) mostra-se como aviso, não como falha. |
| RF-IDX-07 | Com várias Gateways, o pedido passa à seguinte quando uma está em baixo (`GatewayClient`). |
| RF-IDX-08 | O frontend não faz nada para a indexação ser recursiva: o Downloader segue as ligações e a Gateway não repete URLs. O frontend só garante que o URL chega à fila. |
| RNF-IDX-01 | A mensagem de resultado vai para uma região `role="status"` (leitores de ecrã) e o foco volta ao campo. |
| RNF-IDX-02 | O campo tem `label` e o JavaScript escreve mensagens por `textContent`. |

## Desenho

| Peça | Ficheiro | Camada |
| --- | --- | --- |
| `ApiError` (estado HTTP, código, mensagem) | `types/api_error.py` | 2 |
| `clean_url` | `components/inputs.py` | 2 |
| `GatewayApi.index_url` e `translate` (estado gRPC → `ApiError`) | `components/gateway_api.py` | 2 |
| `POST /api/index` | `controllers/indexing.py` | 3 |
| Formulário | `static/index.html` | *view* |
| Lógica sem browser (`checkUrl`, `messageFor`) | `static/js/indexing.js` | *view* |
| Ligação ao DOM e `fetch` | `static/js/index.js`, `static/js/api.js` | *view* |

Fluxo: `index.js` valida à pressa (`checkUrl`) → `sendJson` → controller `clean_url` → `GatewayApi.index_url` → `GatewayClient.call("IndexUrl")` → resposta → `messageFor` → `showMessage`.

## Critérios de aceitação

- Indexar um URL pelo site torna-o pesquisável e indexa as páginas que ele liga.
- Cada erro da tabela de RF-IDX-05 tem mensagem em português e o estado HTTP certo.
- Sem Gateway, a resposta é 503 em poucos segundos e o servidor continua vivo.

## Testes

Ficheiros: `tests/indexing.test.py` (U), `tests/indexing_flow.test.py` (I, com Barrels, Gateway e Downloader reais), `tests/js/indexing.test.mjs` (lógica do JavaScript, Node).

### Unidade (Python, Gateway falsa)

| Id | Requisito | Passos | Esperado | Resultado |
| --- | --- | --- | --- | --- |
| U-IDX-01 | RF-IDX-03 | Submeter `http://exemplo.pt/` e `https://exemplo.pt/a?b=1` | Chegam à Gateway sem alteração; 202 | pass |
| U-IDX-02 | RF-IDX-04 | Submeter `ftp://x`, `javascript:`, `file://`, `http://`, `user:pass@`, espaço, CRLF, 2050 caracteres, vazio, só espaços | 400 `invalid_url` ou `empty_url`; a Gateway não é chamada | pass |
| U-IDX-03 | RF-IDX-04 | Submeter `  https://exemplo.pt/  ` | A Gateway recebe o URL sem espaços | pass |
| U-IDX-04 | RF-IDX-05 | A Gateway devolve cada estado gRPC | Estado HTTP e código da tabela; sem `StatusCode` no texto | pass |
| U-IDX-05 | RF-IDX-06 | Submeter o mesmo URL duas vezes | A segunda é 409 `already_known` | pass |
| U-IDX-06 | RF-ARQ-07 | Corpo sem `url`, `url` que não é texto, corpo que não é JSON | 400 `invalid_request` (nunca 422 nem 500) | pass |
| U-IDX-07 | RF-IDX-05 | `GATEWAYS` vazio | 503 `unavailable` | pass |
| U-IDX-08 | RF-IDX-01 | `GET /` | Página com o formulário, o `label`, a mensagem e a região `role="status"` | pass |

### Unidade (JavaScript, Node)

| Id | Requisito | Esperado | Resultado |
| --- | --- | --- | --- |
| U-IDX-js-01 | RF-IDX-04 | URL vazio ou em branco: "Escreva um URL." | pass |
| U-IDX-js-02 | RF-IDX-04 | Só `http`/`https` sem espaços passam | pass |
| U-IDX-js-03 | RF-IDX-03 | 202 é sucesso e repete o URL | pass |
| U-IDX-js-04 | RF-IDX-05, RF-IDX-06 | 409 é aviso, outros são erro, usa a mensagem do servidor | pass |
| U-IDX-js-05 | RF-IDX-02 | Falha de rede ou resposta sem JSON dá mensagem | pass |

### Integração (sistema real)

| Id | Requisito | Passos | Esperado | Resultado |
| --- | --- | --- | --- | --- |
| I-IDX-01 | RF-IDX-03 | Indexar `/c`; pesquisar a palavra só dela | `/c` aparece | pass |
| I-IDX-02 | RF-IDX-06 | Indexar `/c` duas vezes | 409; `/c` fica uma vez no índice e é descarregada uma vez | pass |
| I-IDX-03 | RF-IDX-05 | Gateway inexistente | 503 em menos de 15 s; `/healthz` continua 200 | pass |
| I-IDX-04 | RF-IDX-07 | Primeira Gateway em baixo, segunda viva | 202 | pass |
| I-IDX-05 | RF-IDX-08 | Indexar só `/a` | `/b` e `/c` ficam pesquisáveis | pass |
| I-IDX-06 | RF-IDX-08 | `/c` ligada de `/a` e de `/b` | Descarregada uma só vez | pass |
| I-IDX-07 | RF-IDX-08 | `/x` liga a `/y` e `/y` a `/x` | Cada uma é descarregada uma vez e o *crawl* termina | pass |
| I-IDX-08 | RF-IDX-08 | Barrel em baixo durante a indexação | Nenhuma página perdida depois de recuperar | coberto no backend (`outbox.test.py`, `reliable_multicast.test.py`) |

### E2E (browser)

| Id | Passos | Esperado | Resultado |
| --- | --- | --- | --- |
| E-IDX-01 | Abrir `/`, escrever um URL, carregar em "Indexar", ver a confirmação, ir à pesquisa e encontrar a página | A página não recarrega; a mensagem aparece, o campo limpa-se e o foco volta ao campo | pass (`scripts/e2e/run.py`, Chromium) |
| E-IDX-02 | Indexar o mesmo URL outra vez | Aviso "já é conhecido" | pass |
| E-IDX-03 | Escrever `ftp://x` | Erro "URL inválido" | pass |
