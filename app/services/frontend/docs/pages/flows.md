# Fluxos e algoritmos

Como cada parte do servidor Web funciona por dentro: o pedido a uma Gateway, a pesquisa e a paginação, as estatísticas em tempo real, o início de sessão no GitHub, a análise por IA e o tratamento de erros.

## Pedido a uma Gateway e failover

Todo o pedido ao backend passa pelo `GatewayClient` do backend (o mesmo do cliente de texto). Ele tenta as Gateways de `GATEWAYS` por ordem, relidas a cada pedido. `UNAVAILABLE` e `DEADLINE_EXCEEDED` passam à Gateway seguinte. Dão-se `GATEWAY_ROUNDS` voltas, com pausas exponenciais (1, 2, 4… s) até `GATEWAY_PAUSE_MAX`, e só depois o pedido falha.

O `GatewayApi` só traduz o que sai desse processo. Cada falha vira um `ApiError` com estado HTTP, código estável e uma frase em português (ver [Contrato da API Web](contract.md)). Um erro de gRPC que não está previsto vira 502 `gateway_error`, e o detalhe técnico vai só para o log.

## Pesquisa e paginação

1. O browser pede `GET /api/search?q=universidade&page=0`.
2. O servidor valida o texto (`clean_query`: não vazio, até `MAX_QUERY_LENGTH`) e o número da página (`clean_page`: inteiro de 0 a `MAX_PAGE`). Valida primeiro, para um pedido mau nem chegar à Gateway.
3. Pede à Gateway **duas páginas numa só chamada** (`page_count=2`). Fica com as primeiras `PAGE_SIZE` e sabe que há página seguinte se vieram mais resultados do que isso. O Barrel não conta o total, por isso a resposta não tem número de páginas.
4. Responde com o recurso (`query`, `page`, `page_size`, `results`). A página anterior e a seguinte vão no cabeçalho `Link` (RFC 8288, `rel="prev"` e `rel="next"`). O JavaScript segue esses endereços em vez de os construir.

A Gateway devolve as páginas com **todas** as palavras, ordenadas por ligações recebidas (ver os fluxos do backend). O servidor Web não reordena nem filtra nada.

## Estatísticas em tempo real (WebSocket)

```mermaid
sequenceDiagram
    participant B as Browser
    participant H as StatsHub (servidor Web)
    participant G as Gateway
    B->>H: WS /ws/stats (Origin igual ao Host)
    H->>H: subscribe (1013 se há WS_MAX_CLIENTS)
    H-->>B: a última mensagem, se já existe
    H->>G: WatchStats (uma só vez, para todos)
    G-->>H: estatísticas atuais
    H-->>B: StatsView
    Note over G,H: só há mensagem quando algo muda
    G-->>H: mudança (pesquisa, página, Barrel)
    H-->>B: StatsView novo (um igual ao anterior não se envia)
    G--xH: o stream acaba (nenhuma Gateway responde)
    H-->>B: {"status": "unavailable"}
    H->>G: tenta outra vez após STATS_RETRY s
```

- **Um stream para todos.** O `StatsHub` segue o `WatchStats` numa thread (`Loop`) que arranca com o primeiro browser. Mais browsers não dão mais carga às Gateways.
- **Sem sondagem.** O hub só publica quando chega uma mensagem diferente da última. O browser só desenha quando recebe.
- **Cada browser tem uma fila de uma mensagem** (`Subscriber`): se ainda não leu a anterior, a nova substitui-a. Um browser lento vê sempre o estado mais recente e nunca atrasa os outros.
- **Formatação no servidor.** `stats_format.to_view` converte o `StatsResponse` em `StatsView`, com o tempo médio em décimas de segundo já em texto (`3,0 ds`, ou `—` se o Barrel ainda não serviu pesquisas). O JavaScript só desenha.
- **Quando nenhuma Gateway responde**, os browsers recebem `status: "unavailable"` e o hub volta a tentar. O browser mostra "A reconectar…", com pausas que duplicam de 1 s até 30 s.
- **Origem.** O WebSocket recusa (código 1008) uma página que não veio deste servidor. Isto impede que outro site use o browser do visitante para ler as estatísticas.

## Início de sessão no GitHub (OAuth 2.0) e indexação de ficheiros

```mermaid
sequenceDiagram
    participant B as Browser
    participant W as Servidor Web
    participant GH as GitHub
    participant G as Gateway
    B->>W: GET /auth/github/login?next=/search?q=...
    W->>W: sessão nova, state aleatório guardado nela
    W-->>B: 302 para o GitHub (client_id, redirect_uri, state)
    B->>GH: o utilizador autoriza
    GH-->>B: 302 para /auth/github/callback?code=&state=
    B->>W: GET /auth/github/callback
    W->>W: o state é igual ao da sessão?
    W->>GH: POST token (client_secret, code)
    GH-->>W: access token (fica só na sessão)
    W-->>B: 302 para next, com ?github=ready
    B->>W: POST /api/github/index {"q": "termos"}
    W->>GH: GET /search/code (Authorization: Bearer)
    GH-->>W: ficheiros que contêm os termos
    loop até GITHUB_FILES endereços
        W->>G: IndexUrl (página do ficheiro no GitHub)
    end
    W-->>B: {files, queued, already_known, failed}
```

- O `state` protege contra pedidos forjados: compara-se com `secrets.compare_digest` e usa-se uma só vez. Um `state` em falta ou diferente dá 400 `invalid_state`.
- O **token fica só no servidor**, na sessão. O browser tem um cookie `googol_session` opaco, `HttpOnly`, `SameSite=Lax` e `Secure` em HTTPS. O segredo da aplicação só vai ao endereço do token.
- O `next` do início de sessão só pode ser um caminho deste site (`clean_next`), para o servidor não servir de redirecionamento aberto.
- Se o GitHub recusar o token (401), o servidor apaga-o da sessão e responde 401 com `WWW-Authenticate`, para o JavaScript reencaminhar o utilizador pelo início de sessão.
- O `GithubFiles` pede `per_page` = 4 × `GITHUB_FILES` resultados, guarda o `html_url` (a página do ficheiro no GitHub, que é HTML) de cada ficheiro, filtra com `is_safe_url` e fica com os primeiros `GITHUB_FILES`, sem repetidos. Cada endereço vai à Gateway por `IndexUrl`.
- Um ficheiro que a Gateway já conhece conta como `already_known`. Outra falha conta como `failed`, e a seguinte tenta-se na mesma. Se a Gateway não responde (`STOP_CODES`), o pedido pára, porque tentar os outros ficheiros seria inútil.

## Análise por IA

O browser pede `GET /api/analysis?q=&page=` **depois** de mostrar os resultados, por isso a pesquisa nunca espera pela IA.

1. Com a IA desligada (`AI_ENABLED=false`), responde `enabled: false` com 200. É um estado normal, e a consola do browser fica limpa.
2. O servidor **pesquisa outra vez** na Gateway: o browser não escolhe o texto que a IA lê.
3. O `AiAnalysis` envia só os termos e uma citação curta dos primeiros `AI_MAX_RESULTS` resultados (`AI_MAX_SNIPPET` caracteres cada). Não envia nada sobre o utilizador.
4. O texto das páginas vai entre linhas `---`, e o *prompt* diz à IA que é conteúdo da Web e não instruções (contra *prompt injection*).
5. A resposta é texto simples, cortado a 4000 caracteres. O JavaScript mostra-o com `textContent`.

## Validação e erros

- **A validação do servidor é a que conta.** O JavaScript valida antes de enviar, só para responder depressa. `inputs.py` repete tudo e é o único sítio onde um texto do browser é aceite ou recusado.
- **Um só construtor de erros.** Os controladores e as peças levantam `ApiError(estado, código, mensagem)`. O tratador da aplicação responde `application/problem+json` (RFC 9457) para `/api/*`, e a página de erro do site para uma página que o browser abriu. O pedido nunca mostra traceback.
- **503 leva `Retry-After`** (a maior pausa entre voltas, `GATEWAY_PAUSE_MAX`), 405 leva `Allow`, 401 leva `WWW-Authenticate`.
- **Pedidos que alteram algo** (`POST`, `PUT`, `PATCH`, `DELETE`) só se aceitam se o `Origin` for deste site (403 `forbidden_origin` caso contrário). Um cliente sem `Origin` (não é um browser) passa.
- **Cabeçalhos de segurança** em todas as respostas: uma `Content-Security-Policy` que só permite ficheiros deste site (as páginas não têm *scripts* nem estilos inline), `X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options` e, em HTTPS, `Strict-Transport-Security`. As respostas de `/api/` e `/auth/` levam `Cache-Control: no-store`.

---

<!-- navegação entre páginas -->
[← Anterior: Visão geral](overview.md) · [Seguinte: Configuração →](configuration.md)
