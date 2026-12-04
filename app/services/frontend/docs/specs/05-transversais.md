# 05 · Requisitos transversais

Pontos obrigatórios e extras da checklist, mais segurança, acessibilidade e CI. Aplica-se a todo o site. Depende dos specs [00](00-arquitetura.md) a [04](04-rest.md).

## Requisitos

| Id | Requisito | Checklist |
| --- | --- | --- |
| RF-NFR-01 | HTML separado do código: o HTML está só em `static/*.html`; nenhum ficheiro Python tem etiquetas HTML. | −5 |
| RF-NFR-02 | A aplicação não apresenta erros nem exceções: uso normal e falhas esperadas não registam `ERROR`; um erro inesperado é uma resposta limpa (sem *traceback*) e fica registado uma vez com a causa. | −5 |
| RF-NFR-03 | Código legível e verificado por máquina: `ruff` (estilo, docstrings, anotações) e `mypy --strict` sem erros, no CI. | −5 |
| RF-NFR-04 | Cabeçalhos de segurança em todas as respostas: CSP estrita (`script-src 'self'`, sem `unsafe-inline`, `frame-ancestors 'none'`), `X-Content-Type-Options`, `Referrer-Policy: no-referrer`, `X-Frame-Options`; `Strict-Transport-Security` sob HTTPS; `Cache-Control: no-store` em `/api/` e `/auth/`. O `Host` não pode alterar a política. | |
| RF-NFR-05 | Pedidos que alteram algo (`POST`) com `Origin` de outro sítio (ou `null`) são recusados (403 `forbidden_origin`). Um cliente sem `Origin` (curl, testes) passa. | |
| RF-NFR-06 | Texto vindo do servidor nunca é lido como HTML: nenhum `innerHTML`, `eval`, `<script>` ou `onclick` no site. Só `http(s)` vira ligação. | |
| RF-NFR-07 | O site arranca sem Gateway: as páginas respondem 200 e a API responde 503 (nunca 500). Quando a Gateway aparece na lista `GATEWAYS`, passa a funcionar sem reiniciar. | |
| RF-NFR-08 | Toda a chamada a outro processo tem *timeout* (Gateway, GitHub, IA). | |
| RF-NFR-09 | Acessibilidade: HTML semântico (`main`, `nav` com nome, títulos por ordem, um `h1`), `lang`, ligação "Saltar para o conteúdo", `label` em todos os campos, nomes em botões e ligações, região `role="status"`, tabelas com `caption` e `scope`, foco visível, contraste ≥ 4,5:1 nos temas claro e escuro, alvos de toque ≥ 44 px. | |
| RF-NFR-10 | Responsivo: `viewport`, sem larguras fixas, tabelas com rolagem própria. Usável num telemóvel ou tablet. | Extra 2 pts |
| RF-NFR-11 | HTTPS opcional: `HTTPS_ENABLED=true` no `googol.properties` serve HTTPS com o certificado e a chave de `SSL_CERT` e `SSL_KEY` (sempre indicados lá, por omissão `data/secrets/cert.pem` e `data/secrets/key.pem`, pasta fora do git). O WebSocket passa a `wss://` e o cookie de sessão a `Secure`. Com `false` serve HTTP. Se estiver ligado e faltar um ficheiro, o servidor não arranca e diz qual. | Extra 5 pts |
| RF-NFR-12 | O CI corre o frontend (`ruff`, `mypy`, testes Python e JavaScript) num job ligado em `automation.config.yml`. | |

## Desenho

| Peça | Ficheiro |
| --- | --- |
| Cabeçalhos e verificação de origem (`add_security`) | `controllers/security.py` |
| HTTPS opcional | `webserver.py`, chaves `HTTPS_ENABLED`, `SSL_CERT` e `SSL_KEY`; ficheiros em `data/secrets/` |
| Job `frontend` do CI | `.github/workflows/CI.yml`, `automation.config.yml`, `app/tooling/scripts/automation_config.py` |
| Verificação de estrutura, HTML e JavaScript | `tests/arch.test.py` |
| Cabeçalhos, origem, erros, sem Gateway | `tests/security.test.py` |
| Acessibilidade e CSS | `tests/accessibility.test.py` |

## Limites conhecidos

- As sessões e a subscrição às estatísticas são por instância (memória): duas instâncias do servidor Web precisam de *sticky sessions* e cada uma segue o seu *stream*.
- O limite de browsers do WebSocket (`WS_MAX_CLIENTS`) é global.
- Um erro inesperado que nasce fora do código dos controllers (o último recurso do Starlette) responde 500 sem os cabeçalhos de segurança.
- A auditoria automática (axe, Lighthouse) e os testes num telemóvel real são manuais.

## Testes

### Separação e qualidade

| Id | Requisito | Esperado | Resultado |
| --- | --- | --- | --- |
| N-NFR-01 | RF-NFR-01 | Nenhuma etiqueta HTML em ficheiros `.py` | pass |
| N-NFR-02 | RF-NFR-02 | Uso normal, entrada inválida, origem recusada, Gateway em baixo e 404 não registam `ERROR` | pass |
| N-NFR-03 | RF-NFR-02 | 404 e 405 são páginas do site; erro inesperado é 500 JSON sem *traceback* e registado uma vez | pass |
| N-NFR-04 | RF-NFR-02 | Consola e *scripts* do browser sem erros ou avisos nas páginas do roteiro (só o 409 de um URL repetido, pedido de propósito) | pass (`scripts/e2e/run.py`; apanhou e corrigiu o 503 da IA desligada e o `favicon.ico`) |
| N-NFR-05 | RF-NFR-03 | `ruff check`, `ruff format --check` e `mypy --strict` sem erros | pass |
| N-NFR-06 | RF-NFR-12 | `automation.config.yml` válido com o job `frontend` | pass |

### Segurança

| Id | Requisito | Esperado | Resultado |
| --- | --- | --- | --- |
| S-NFR-01 | RF-NFR-06 | XSS refletido: a consulta nunca é lida como HTML (JSON + `textContent`) | pass (U-SRCH-09 e teste do JavaScript); E2E — |
| S-NFR-02 | RF-NFR-06 | Nenhum `innerHTML`, `eval` ou `<script>` com corpo ou `onclick` | pass |
| S-NFR-03 | RF-NFR-06 | `javascript:` e `data:` nunca viram `href` | pass (U-SRCH-js-01) |
| S-NFR-04 | RF-NFR-05 | Toda a validação é no servidor: sem JavaScript, os mesmos pedidos dão os mesmos 400 | pass |
| S-NFR-05 | RF-NFR-04 | Cabeçalhos em páginas, estáticos, API e erros; CSP estrita; `Host` estranho não entra; HSTS só sob HTTPS; `no-store` só em dados; cookie `Secure` sob HTTPS | pass |
| S-NFR-06 | RF-NFR-05 | `POST` de outra origem, `null` ou outro porto: 403 e nada chega à Gateway nem ao GitHub; mesma origem e sem `Origin` passam; só JSON aceite | pass |
| S-NFR-07 | RF-03 do spec 03 | WebSocket recusa outra origem e limita clientes | pass |
| S-NFR-08 | RF-GH-03 | Nenhum segredo em ficheiros estáticos, páginas ou respostas | pass |
| S-NFR-09 | RNF-REST-01 | Redireções não seguidas | pass |

### Resiliência

| Id | Requisito | Esperado | Resultado |
| --- | --- | --- | --- |
| N-NFR-10 | RF-NFR-07 | Sem Gateway: páginas 200, API 503, `/healthz` 200 | pass |
| N-NFR-11 | RF-NFR-07 | Gateway acrescentada ao ficheiro é usada sem reiniciar | pass (U-ARQ-04, I-WS-10) |
| N-NFR-12 | RF-NFR-07 | Várias instâncias | limite conhecido (sessões em memória) |
| N-NFR-13 | RF-NFR-08 | Nenhum pedido fica pendente: Gateway, GitHub e IA têm *timeout* | pass (I-IDX-03, R-REST-05, R-AI-06) |
| N-NFR-14 | RF-ARQ-04 | `HEAD` em `/healthz` e nas páginas (verificadores de saúde) | pass |

### Acessibilidade e responsivo

| Id | Requisito | Esperado | Resultado |
| --- | --- | --- | --- |
| A-NFR-01 | RF-NFR-09 | `lang`, título, `viewport`; um `main` e um `h1`; títulos em ordem; `nav` com nome; tabelas com `caption` e `scope` | pass |
| A-NFR-02 | RF-NFR-09 | Ligação "Saltar para o conteúdo" primeiro; foco visível; alvos de 44 px | pass |
| A-NFR-03 | RF-NFR-09 | Auditoria axe ou Lighthouse ≥ 90 em indexar, pesquisa e estatísticas | — (manual) |
| A-NFR-04 | RF-NFR-09 | Contraste ≥ 4,5:1 em 13 pares de cores, nos temas claro e escuro | pass |
| A-NFR-05 | RF-NFR-09 | Todo o campo tem `label`; botões e ligações têm nome; região `role="status"` em páginas com JavaScript | pass |
| M-NFR-07 | RF-NFR-10 | Sem larguras fixas; tabelas com rolagem própria; sem scroll horizontal | pass (CSS e, a 360 px, na pesquisa e nas estatísticas, no browser); 768 a 1440 px — |

### Extras

| Id | Requisito | Esperado | Resultado |
| --- | --- | --- | --- |
| M-NFR-05 | RF-NFR-11 | `HTTPS_ENABLED=true` com o certificado de `data/secrets`: `https://` responde, `/healthz` 200, `Strict-Transport-Security` e CSP com `wss://` | pass (com `curl -k`); `wss://` num browser — |
| M-NFR-05b | RF-NFR-11 | `HTTPS_ENABLED=false` serve HTTP; `true` com um ficheiro em falta não arranca e diz qual | pass |
| M-NFR-06 | RF-NFR-10 | Num telemóvel real, na rede local: indexar, pesquisar e estatísticas | — (manual) |
