# CLAUDE.md

Guia para agentes e sessões futuras. Para instalação e execução ver [README.md](../README.md); o enunciado está em [docs/Enunciado_Meta_1.pdf](../docs/Enunciado_Meta_1.pdf).

## O que é

**Googol**: motor de pesquisa de páginas Web (Sistemas Distribuídos 2026/27, Meta 1). Crawler + índice invertido + pesquisa ordenada pelo número de ligações recebidas por cada página. Comunicação entre componentes por **RMI/RPC** (Pyro5), com redundância e failover.

Estado: **Gateway** e **Downloaders** feitos. **Faltam**: Index Storage Barrels (com reliable multicast), cliente RMI, stop words distribuídas (só grupos de 3), relatório (~1200 palavras) e o ZIP de entrega. A Meta 2 (Web em HTML/Spring + API REST externa) virá depois e vai usar a API RMI do Gateway.

## Stack e requisitos

- Python 3.14 (venv em `backend/.venv`, ignorado pelo git).
- `Pyro5` (RMI), `beautifulsoup4` (parsing de HTML, equivalente ao jsoup do enunciado). Download do HTML com `urllib` da biblioteca padrão. Ver [backend/requirements.txt](../backend/requirements.txt).
- O venv tem os scripts `pip` com um caminho antigo: usar `backend/.venv/bin/python -m pip ...`.
- Todo o código, nomes e comentários em inglês; documentação em português.

## Estrutura

```text
backend/
  main.py                      único ponto de entrada: lê o .env, cria Downloaders + Gateway, serve o Gateway por Pyro
  .env / .env.example          configuração (.env é ignorado pelo git; .env.example é o modelo)
  gateway/src/gateway.py       Gateway (classe exposta por RMI)
  downloader/src/downloader.py Downloader (a orquestradora: filas, pool de workers, recuperação), NÃO exposto por RMI
  downloader/src/worker.py     Worker (thread que descarrega, faz parse e publica nos Barrels) + fetch/parse
docs/                          enunciado
```

Não há `__init__.py`: `gateway` e `downloader` são *namespace packages*, por isso **tudo corre a partir de `backend/`** (`from gateway.src.gateway import Gateway`).

## Arquitetura

Um só processo (`main.py`) com tudo o que é lógica própria. Os Barrels são processos externos, falados por RMI.

```text
Cliente --RMI--> Gateway --RMI--> Barrels (réplicas do índice)
                    |                 ^
                    | objeto Python   | RMI index_page
                    v                 |
              Downloaders (N orquestradoras, cada uma com workers) --> Web
```

- **Gateway** ([gateway.py](../backend/gateway/src/gateway.py)): única porta de entrada dos clientes, sem dados próprios. API RMI: `search(query, page=0)` (10 por página), `inlinks(url)`, `index_url(url)`, `stats()`, `health()`, `register_barrel(uri)`.
  - Escolhe um Barrel começando num aleatório; se der `CommunicationError` retira-o da lista e tenta o seguinte; sem Barrels, `RuntimeError("no active barrels")`. Um Barrel retirado só volta com `register_barrel`.
  - Recolhe estatísticas: 10 pesquisas mais comuns, Barrels ativos com tamanho do índice e tempo médio de resposta em décimas de segundo.
  - Uma thread faz *health sweeps* das orquestradoras a cada `HEALTH_INTERVAL` s. `index_url` só encaminha para as saudáveis e a fila de uma não saudável é movida para as outras (`drain()` → `requeue()`, que mantém o nível e ignora o dedupe, porque esses URLs já estão no `Seen`).
- **Downloader** ([downloader.py](../backend/downloader/src/downloader.py)): **um objeto = uma orquestradora**; N orquestradoras = N objetos (`ORCHESTRATORS`).
  - **Duas filas** por orquestradora (duas `deque` guardadas pela `Condition` `cond`): `requested_urls` (pedidos por utilizadores: `index_url` → `add_urls(..., user=True)`) é sempre esvaziada antes de `found_urls` (links encontrados nas páginas); cada uma por ordem de chegada. A orquestradora espera por "worker livre **e** URL disponível" e tira o URL no mesmo lock. `drain()`/`requeue()` trocam pares `(url, pedido_por_utilizador)`. Todas as orquestradoras partilham um `Seen` (criado no `main.py`) para um URL ser rastreado uma só vez; `#fragmento` é ignorado.
  - A thread orquestradora é dona da fila de URLs (`urls`) e entrega cada URL a um worker (`work`), e só tira o URL da fila quando já há um worker disponível (senão um pedido do utilizador ficava atrás de um URL já retido). Mantém pelo menos `MIN_WORKERS` workers, cria mais até `MAX_WORKERS` quando há URLs à espera e todos estão ocupados, e os workers acima do mínimo terminam após `IDLE` s parados. Contadores `live`/`idle` protegidos pela `Condition` `cond`; `idle` conta workers livres e ainda não prometidos a um URL.
  - O worker faz `fetch` → `parse` (BeautifulSoup) → `_publish` aos Barrels (`index_page`) → `add_urls` com os links encontrados, que voltam à fila da sua orquestradora (crawl recursivo). Auto-ligações (`#âncora`, link para a própria página) são descartadas em `parse`: só contam ligações vindas de *outras* páginas. Link morto: ignora. Nenhum Barrel aceita a página (inalcançável **ou a responder com erro**): ver "Falhas dos Barrels" abaixo.
  - **Falhas dos Barrels não são falhas do worker:** qualquer exceção ao falar com um Barrel (`_publish` apanha `Exception`) conta só como "não entregue". Se nenhum aceitar, o URL volta à frente da sua fila **sem contar tentativa**, o worker fica livre logo (não dorme) e a orquestradora pausa o despacho com recuo exponencial (`barrels_wait`: 1, 2, 4… até `BARREL_WAIT_MAX` = 30 s); acabada a pausa envia **um só** URL de teste (só quando todos os workers estão livres) e a primeira página aceite por um Barrel termina a pausa. Evita matar workers, perder URLs e voltar a descarregar páginas do site em ciclo. Enquanto está em pausa o Downloader continua `healthy`; `health()["barrels_wait"] > 0` indica-o.
  - **Recuperação de workers:** a orquestradora guarda em `current` o URL que cada worker está a processar. Se um worker morrer ou falhar (uma exceção inesperada termina a thread), a orquestradora nota-o em até `CHECK_EVERY` s (acorda de 1 em 1 s), devolve o URL à frente da fila de onde veio (`requested_urls` ou `found_urls`, mantendo a prioridade) e repõe workers até `MIN_WORKERS`. Um URL que mata o worker `MAX_ATTEMPTS` (3) vezes é largado (`attempts`). Link morto e HTML inválido não são falhas: são ignorados (`skip`).
  - `health()` devolve o estado da orquestradora e de cada worker (`idle`/`busy`/`stuck`/`dead`). Não saudável se a orquestradora morreu, há um worker morto (só até ser recuperado) ou todos os workers estão presos já no `MAX_WORKERS`.
- **Contrato dos Barrels** (ainda por implementar, é o que Gateway e Downloader chamam):
  - `search(terms: list[str]) -> list[dict]`: `{url, title, snippet}`, já ordenado por ligações recebidas (desc), todos os termos presentes.
  - `inlinks(url) -> list[str]`, `size() -> int`.
  - `index_page(page: dict)`: `{url, title, snippet, words, links}` (`words` = palavras únicas em minúsculas).

## Configuração

Só via `.env` (variáveis de ambiente reais têm prioridade): `GATEWAY_HOST`, `GATEWAY_PORT`, `BARRELS` (URIs Pyro separados por vírgula), `ORCHESTRATORS`, `MIN_WORKERS`, `MAX_WORKERS`, `STUCK_AFTER` (s), `HEALTH_INTERVAL` (s). Faltar uma chave dá `KeyError`. Ao acrescentar uma, atualizar `.env`, `.env.example` e `main.py`.

## Convenções e armadilhas

- **`@Pyro5.api.expose` na classe `Gateway` expõe todos os métodos públicos.** Qualquer método auxiliar tem de começar por `_`. O `Downloader` não é exposto de propósito (o `_fetch` seria um SSRF remoto): fala-se com ele por objeto, dentro do processo.
- Proxies Pyro não são partilháveis entre threads: criar um `Pyro5.api.Proxy` por chamada, em `with`.
- **Código simples e direto** (preferência do autor): sem `lambda`s, abstrações ou truques para encurtar. Preferir `if/else`, ciclos `while` e variáveis com nome claras, mesmo que fiquem mais linhas.
- Atalhos deliberados estão marcados com `# ponytail:` e o limite conhecido. Procurar com `grep -rn "ponytail:" backend --include="*.py"` antes de mexer.
- Validar URLs (só `http`/`https`) em qualquer entrada: Gateway e `Downloader.add_urls`.
- **CI** ([.github/workflows/CI.yml](../.github/workflows/CI.yml)): em cada push para `main` corre `ruff check backend` e `ruff format --check backend` (regras em `backend/ruff.toml`). Antes de fazer commit, correr `ruff format backend` e `ruff check backend` para não partir o build.
- **Sem testes de unidade no repo**, por decisão do autor (foram removidos). Não os voltar a criar sem pedido. Para verificar, usar scripts descartáveis fora do repo (scratchpad) ou arrancar o `main.py` e chamar o Gateway com um `Pyro5.api.Proxy("PYRO:gateway@localhost:9090")`.
- Sem Barrels acessíveis (ou só com erros), os Downloaders pausam e testam com um URL de cada vez, com recuo até 30 s: é o comportamento esperado, não um bug. As falhas externas nunca matam workers nem contam como tentativa; **não reintroduzir `sleep` + novo download no worker**, é o que fazia as falhas dos Barrels virarem um ciclo de pedidos ao site.

## Limitações conhecidas

- Envio dos Downloaders aos Barrels é um *one-to-many* simples: se só alguns Barrels estiverem ativos, as réplicas divergem. O reliable multicast do enunciado substitui isto.
- O `Seen` (dedupe) vive em memória e não tem limite. Um URL já em fila como `FOUND` não sobe de nível se um utilizador o pedir depois: `index_url` devolve `False`.
- Se a thread **orquestradora** morre perde-se o URL que já tinha retirado da fila (só o Gateway a deteta, por `health()`). Um worker **preso** mas vivo não tem o URL recuperado (podia acabar mais tarde e duplicar); só é sinalizado `stuck`. Falhas de rede ao descarregar (timeout, 5xx) são ignoradas como links mortos, não repetidas. Entre dois *sweeps* o Gateway pode ainda enviar um URL a uma orquestradora que acabou de falhar; é recuperado no *sweep* seguinte.
- `health()` do Gateway conta os Barrels configurados até uma chamada a um deles falhar (não há health check aos Barrels): pode dizer `healthy` com todos os Barrels em baixo.
- Uma página que os Barrels rejeitam **sempre** com erro (um defeito do Barrel) bloqueia o despacho dessa orquestradora, porque os erros dos Barrels não contam tentativas: fica a ser testada a cada 30 s até o Barrel ser corrigido. É o preço de nunca perder URLs; um limite de tentativas só para erros dos Barrels resolveria.
- Estatísticas são pedidas pelo cliente (*pull*); o enunciado quer atualização só quando há alterações (exigiria callbacks).
- Não há cache de resultados no Gateway.

## Entrega (enunciado)

ZIP no InforEstudante com o código, o relatório (MD/HTML/Javadoc/Sphinx/Docstrings, estrutura do enunciado §5.2) e um README com instruções de instalação/execução sem a presença dos alunos. Projetos que não compilem ou não executem não são avaliados.
