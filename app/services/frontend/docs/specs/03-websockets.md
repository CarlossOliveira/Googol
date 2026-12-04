# 03 · Estatísticas em tempo real (WebSockets)

Secções 4.6 e 5 do enunciado (5 + 5 + 5 pontos). O servidor Web segue o `WatchStats` da Gateway (*server streaming*) e reenvia ao browser por WebSocket. A Gateway só envia quando algo muda: o frontend **não** faz sondagem nem *refresh* periódico. Depende dos specs [00](00-arquitetura.md) e [01](01-indexacao.md).

## Requisitos

| Id | Requisito |
| --- | --- |
| RF-WS-01 | `/stats` mostra as 10 pesquisas mais comuns, as páginas indexadas e a lista de Barrels ativos com endereço, estado, tamanho do índice e tempo médio de resposta a pesquisas, em décimas de segundo. |
| RF-WS-02 | `WS /ws/stats` envia o estado atual ao ligar e depois uma mensagem JSON por mudança: `{status, top_searches, indexed_pages, barrels:[{address, size, state, avg_ds, avg_text}]}`. |
| RF-WS-03 | Um só *stream* para a Gateway serve todos os browsers (`StatsHub`). Mais browsers não são mais carga nas Gateways. |
| RF-WS-04 | Se nenhuma Gateway responde, os browsers recebem `{"status": "unavailable"}` e o servidor volta a tentar a cada `STATS_RETRY` segundos. Quando uma Gateway volta (lista `GATEWAYS` relida), as estatísticas voltam sozinhas. |
| RF-WS-05 | O tempo médio é texto com vírgula e a unidade, `3,0 ds`. Sem pesquisas ainda mostra `—`, nunca `NaN`. |
| RF-WS-06 | O servidor recusa um WebSocket aberto por uma página de outra origem (código 1008) e limita os browsers ligados a `WS_MAX_CLIENTS` (código 1013). |
| RF-WS-07 | O browser religa com pausas crescentes (1 s, 2 s, 4 s… até 30 s) e mostra "A reconectar…". |
| RF-WS-08 | Uma mensagem igual à anterior não se envia. Sem mudanças, não há mensagens. |
| RF-WS-09 | Todo o ecrã trata *loading* ("A carregar…"), erro e vazio ("Ainda não houve pesquisas", "Não há Barrels ativos"). |
| RNF-WS-01 | Um browser lento recebe só o estado mais recente, nunca uma fila. |
| RNF-WS-02 | Estados dos Barrels (`synced`, `syncing`, `down`) têm texto, não só cor. Mudanças de estado são anunciadas a leitores de ecrã. |
| RNF-WS-03 | Uma mensagem mal formada é ignorada e o ecrã mantém o último estado válido. |
| RNF-WS-04 | Quando o browser sai, o servidor liberta a subscrição. |

## Desenho

| Peça | Ficheiro | Camada |
| --- | --- | --- |
| `BarrelView`, `StatsView`, `unavailable_view` | `types/stats_view.py` | 2 |
| `format_ds`, `to_view`, `views` | `components/stats_format.py` | 2 |
| `StatsHub` (uma *thread* segue o *stream*, `Subscriber` com fila de 1) | `components/stats_hub.py` | 2 |
| `GatewayApi.watch_stats` | `components/gateway_api.py` | 2 |
| `WS /ws/stats`, verificação de origem | `controllers/stats.py` | 3 |
| Página | `static/stats.html` | *view* |
| Lógica sem browser (`parseMessage`, `stateText`, `reconnectDelay`, `stateChanges`, `socketUrl`) | `static/js/stats_view.js` | *view* |
| Desenho do DOM e WebSocket | `static/js/stats.js` | *view* |

O `app.py` liga as peças (o hub recebe a função que dá as mensagens já convertidas: componentes não importam componentes).

Fluxo: Barrel → `WatchReport` → Gateway → `WatchStats` → `GatewayClient.watch` → `views` → `StatsHub` → fila de cada `Subscriber` → `WebSocket` → `stats.js` → DOM.

Novas definições: `STATS_RETRY` e `WS_MAX_CLIENTS`.
Limite conhecido: `WS_MAX_CLIENTS` é global, não por endereço de cliente.

## Critérios de aceitação

- Uma pesquisa feita noutra janela atualiza o top 10 sem recarregar.
- Indexar uma página sobe o tamanho de cada Barrel sem recarregar.
- Um Barrel que pára aparece como "Em baixo" e volta quando regressa.
- Com o sistema parado, não chega nenhuma mensagem.

## Testes

Ficheiros: `tests/stats.test.py` (hub e WebSocket com *stream* falso), `tests/stats_flow.test.py` (sistema real), `tests/js/stats_view.test.mjs`.

### Unidade (Python)

| Id | Requisito | Esperado | Resultado |
| --- | --- | --- | --- |
| U-WS-01 | RF-WS-05 | 0 → `—`; 3 → `3,0 ds`; 12,5 → `12,5 ds`; 0,04 → `0,0 ds` | pass |
| U-WS-02 | RF-WS-05 | Barrel sem pesquisas: `—`, nunca `nan` | pass |
| U-WS-03 | RF-WS-04 | *Stream* parte: `unavailable` para os browsers, depois segue outra vez e volta `ok` | pass |
| U-WS-04 | RF-WS-02 | A mensagem tem top, páginas e, por Barrel, endereço, tamanho, estado e tempo | pass |
| U-WS-05 | RNF-WS-04 | Ao fechar, `hub.count()` volta a 0 | pass |
| U-WS-06 | RF-WS-02 | Quem se liga depois recebe logo o último estado | pass |
| U-WS-07 | RF-WS-08 | Três mensagens iguais contam como uma | pass |
| U-WS-08 | RNF-WS-01 | Três mensagens antes de o browser ler: fica só a última | pass |
| U-WS-09 | RF-WS-06 | Com `max_clients` ligados, o seguinte é recusado até alguém sair | pass |
| U-WS-10 | RF-WS-06 | Origem de outro sítio recusada; a mesma origem aceite; passado o limite, recusado | pass |
| U-WS-11 | RF-WS-01 | `/stats` tem as tabelas, a linha de ligação e a região `role="status"` | pass |

### Unidade (JavaScript, Node)

| Id | Requisito | Esperado | Resultado |
| --- | --- | --- | --- |
| U-WS-js-01 | RNF-WS-02 | Cada estado tem texto; um desconhecido não rebenta | pass |
| U-WS-js-02 | RNF-WS-03 | Mensagem boa lida; mal formada (`null`, campos em falta, tipos errados) ignorada | pass |
| U-WS-js-03 | RF-WS-02 | Endereço `ws://` ou `wss://` conforme a página | pass |
| U-WS-js-04 | RF-WS-07 | Pausas 1, 2, 4, 8, 16, 30, 30 s | pass |
| U-WS-js-05 | RNF-WS-02 | Mudança de estado ou novo Barrel viram frases para o leitor de ecrã | pass |

### Integração (sistema real)

| Id | Requisito | Esperado | Resultado |
| --- | --- | --- | --- |
| I-WS-01 | RF-WS-02 | A primeira mensagem chega sem pedido | pass |
| I-WS-02 | RF-WS-01 | Três pesquisas mudam o top 10 | pass |
| I-WS-04 | RF-WS-01 | Dois Barrels com endereço, tamanho 0 e estado `synced` | pass |
| I-WS-05 | RF-WS-01 | Indexar uma página sobe o tamanho de cada Barrel, sem *refresh* | pass |
| I-WS-06 | RNF-WS-02 | Barrel que pára: a sua linha fica `down` | pass |
| I-WS-07 | RF-WS-05 | O tempo médio de cada Barrel vem como `x,y ds` ou `—` | pass |
| I-WS-08 | RF-WS-08 | Sistema parado 3 s: zero mensagens novas | pass |
| I-WS-09 | RF-WS-03 | Três browsers recebem a mesma mudança | pass |
| I-WS-10 | RF-WS-04 | Sem Gateway: `unavailable`; com uma Gateway nova na lista, volta `ok` | pass |
| I-WS-11 | RF-WS-07 | Reconexão do browser | coberto por U-WS-js-04 e E-WS-05 |

### E2E (browser)

| Id | Passos | Esperado | Resultado |
| --- | --- | --- | --- |
| E-WS-01 | Duas janelas: estatísticas e pesquisa; pesquisar na segunda | A primeira atualiza sozinha | pass (`scripts/e2e/run.py`) |
| E-WS-02 | Parar um Barrel | A linha passa a "Em baixo" sem recarregar; é anunciado | — |
| E-WS-03 | Ver a tabela | Coluna "Tempo médio (décimas de segundo)" por Barrel; "Atualizado em tempo real" | pass |
| E-WS-04 | Antes da primeira mensagem, sem Gateway, sem pesquisas | "A carregar", erro com nova tentativa, "Ainda não houve pesquisas" | — |
| E-WS-05 | Reiniciar o servidor Web | "A reconectar…" e depois o estado atual | — |
