# 02 · Pesquisa, ordenação, paginação e ligações recebidas

Requisitos 3 a 5 e paginação do enunciado (10 + 10 + 10 + 6 pontos). Gateway: `Search(query, page, page_count, all)` e `Inlinks`. Depende dos specs [00](00-arquitetura.md) e [01](01-indexacao.md).

## Requisitos

| Id | Requisito |
| --- | --- |
| RF-SRCH-01 | `/search` tem um formulário GET (`?q=` e `?page=`). O endereço identifica a pesquisa: pode ser partilhado e o botão Voltar do browser funciona. |
| RF-SRCH-02 | `GET /api/search?q=&page=` devolve `{query, page, page_size, results, has_previous, has_next}`. Cada resultado tem `url`, `title` e `snippet`, em texto simples. |
| RF-SRCH-03 | A página mostra, por resultado, o título (ligação ao URL), o URL completo, a citação e a ligação "Páginas que ligam aqui". |
| RF-SRCH-04 | A ordem é a da Gateway (mais ligações recebidas primeiro, empates por URL). O frontend não reordena. |
| RF-SRCH-05 | Páginas de `PAGE_SIZE` (10). O servidor pede a página e a seguinte numa só chamada (`page_count=2`): se vierem mais de 10 resultados, há página seguinte. |
| RF-SRCH-06 | `GET /api/inlinks?url=` devolve `{url, urls}` e a página `/inlinks` mostra a lista. |
| RF-SRCH-07 | Validação no servidor: consulta não vazia e até `MAX_QUERY_LENGTH` (400 `empty_query`, `query_too_long`); página de 0 a `MAX_PAGE` (400 `invalid_page`); URL das ligações recebidas passa por `clean_url`. |
| RF-SRCH-08 | Erros da Gateway com mensagens próprias: `no_barrels`, `recovering`, `timeout` (reutiliza `GatewayApi.translate`). |
| RF-SRCH-09 | Todo o ecrã com dados trata *loading* ("A pesquisar…"), erro e vazio ("Sem resultados"). |
| RNF-SRCH-01 | Só URLs `http`/`https` viram `href`; as ligações externas levam `rel="noopener noreferrer"`. |
| RNF-SRCH-02 | O texto dos resultados entra só por `textContent`: um título `<script>` aparece como texto. |

## Desenho

| Peça | Ficheiro | Camada |
| --- | --- | --- |
| `Result`, `SearchPage` | `types/search_page.py` | 2 |
| `clean_query`, `clean_page` | `components/inputs.py` | 2 |
| `GatewayApi.search`, `GatewayApi.inlinks` | `components/gateway_api.py` | 2 |
| `GET /api/search`, `GET /api/inlinks` | `controllers/search.py` | 3 |
| Páginas | `static/search.html`, `static/inlinks.html` | *view* |
| Lógica sem browser (`readParams`, `pagerTargets`, `safeHref`, `errorText`…) | `static/js/results.js` | *view* |
| Desenho do DOM | `static/js/search.js`, `static/js/inlinks.js` | *view* |

Nova definição: `MAX_PAGE` (página mais alta aceite).

## Critérios de aceitação

- 25 páginas com a mesma palavra são três páginas de 10, 10 e 5, sem repetidos e na mesma ordem.
- Com zero Barrels, a pesquisa dá uma mensagem clara e o servidor continua vivo.
- Nenhum texto vindo do índice é lido como HTML.

## Testes

Ficheiros: `tests/search.test.py` (Gateway falsa), `tests/search_flow.test.py` (sistema real), `tests/js/results.test.mjs`.
Dados de teste: `/a` (0 ligações recebidas), `/b` (1), `/c` (2), todas com `common`; `/d` com `teste`; `/m` e `/n` empatadas.

### Unidade (Python, Gateway falsa)

| Id | Requisito | Esperado | Resultado |
| --- | --- | --- | --- |
| U-SRCH-01 | RF-SRCH-07 | Consulta vazia ou em branco: 400 `empty_query`, sem chamar a Gateway | pass |
| U-SRCH-02 | RF-SRCH-07 | 200 caracteres passam; 201 dão 400 `query_too_long` | pass |
| U-SRCH-03 | RF-SRCH-08 | Sem Barrels, a recuperar e demasiado lento: três respostas diferentes, sem texto gRPC | pass |
| U-SRCH-04 | RF-SRCH-09 | Lista vazia: 200, sem resultados e sem página seguinte | pass |
| U-SRCH-05 | RF-SRCH-05 | 25 resultados: páginas de 10, 10, 5 e 0; a Gateway é pedida com `page_count=2` | pass |
| U-SRCH-06 | RF-SRCH-07 | Página `-1`, `abc`, vazia, `99999999999`, `1.5`, `1001`: 400 `invalid_page`; `1000` passa | pass |
| U-SRCH-07 | RF-SRCH-05 | `has_previous` só depois da página 0; `has_next` só com mais de 10 | pass |
| U-SRCH-08 | RF-SRCH-07 | Ligações recebidas de `javascript:`, vazio ou `ftp:`: 400, sem chamar a Gateway | pass |
| U-SRCH-09 | RNF-SRCH-02 | Título e citação com HTML saem iguais, em JSON | pass |
| U-SRCH-10 | RF-SRCH-02 | A Gateway recebe a consulta sem espaços à volta | pass |
| U-SRCH-11 | RF-SRCH-06 | A lista de ligações recebidas chega como a Gateway a deu | pass |
| U-SRCH-12 | RF-SRCH-01 | `/search` e `/inlinks` são servidas, com `label`, GET e as listas | pass |

### Unidade (JavaScript, Node)

| Id | Requisito | Esperado | Resultado |
| --- | --- | --- | --- |
| U-SRCH-js-01 | RNF-SRCH-01 | Só `http(s)` vira ligação (`javascript:`, `data:`, relativos não) | pass |
| U-SRCH-js-02 | RF-SRCH-01 | `?q=&page=` dá a consulta e a página; página inválida é 0 | pass |
| U-SRCH-js-03 | RF-SRCH-07 | Os caminhos codificam a consulta (`a&page=9` não acrescenta parâmetros) | pass |
| U-SRCH-js-04 | RF-SRCH-05 | Anterior e seguinte só existem onde há página | pass |
| U-SRCH-js-05 | RF-SRCH-09 | Erro mostra a mensagem do servidor ou uma feita do estado | pass |

### Integração (sistema real)

| Id | Requisito | Esperado | Resultado |
| --- | --- | --- | --- |
| I-SRCH-01 | RF-SRCH-03 | Uma palavra: 3 páginas, cada uma com título, URL completo e citação | pass |
| I-SRCH-02 | RF-SRCH-02 | Várias palavras: só páginas com todas, em qualquer ordem | pass |
| I-SRCH-03 | RF-SRCH-02 | `COMMON,` encontra o que `common` encontra | pass |
| I-SRCH-04 | RF-SRCH-09 | Palavra inexistente: lista vazia, não erro | pass |
| I-SRCH-05 | RF-SRCH-08 | Zero Barrels: 503 `no_barrels`; `/healthz` continua 200 | pass |
| I-SRCH-06 | RF-SRCH-04 | Ordem `/c`, `/b`, `/a` | pass |
| I-SRCH-07 | RF-SRCH-04 | Empates por URL | pass |
| I-SRCH-08 | RF-SRCH-05 | 25 páginas: 10, 10 e 5, sem repetidos, em ordem | pass |
| I-SRCH-09 | RF-SRCH-05 | Exatamente 10: uma página sem seguinte; 20: duas, a segunda sem seguinte | pass |
| I-SRCH-10 | RF-SRCH-06 | Ligações recebidas de `/c`: `/a` e `/b` | pass |
| I-SRCH-11 | RF-SRCH-06 | Ligações recebidas de `/a`: lista vazia | pass |
| I-SRCH-12 | RF-SRCH-06 | URL desconhecido: lista vazia | pass |
| I-SRCH-13 | RF-SRCH-08 | Sistema a recuperar: usa só os sincronizados | coberto no backend (`recovery.test.py`, `consistency.test.py`) |

### E2E (browser)

| Id | Passos | Esperado | Resultado |
| --- | --- | --- | --- |
| E-SRCH-01 | Escrever `common`, Enter | Lista ordenada (`/c`, `/b`, `/a`), endereço `?q=common&page=0` partilhável | pass (`scripts/e2e/run.py`) |
| E-SRCH-02 | O botão Voltar do browser depois de abrir as ligações recebidas | Os resultados voltam | pass (Seguinte e Anterior com mais de 10 resultados: — por correr no browser) |
| E-SRCH-03 | "Páginas que ligam aqui" num resultado | Lista das páginas (`/a` e `/b`), com botão Voltar | pass |
| E-SRCH-04 | Pesquisar uma palavra inexistente | "Sem resultados" | pass |
