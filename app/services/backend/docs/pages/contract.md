# Contrato gRPC

Os serviços `Gateway` e `Barrel` e as suas mensagens, tal como estão em `src/stubs/proto/googol.proto`. O código Python
correspondente (`googol_pb2*.py`) é gerado por `src/stubs/proto/generate.sh`.

## API da Gateway (gRPC)

O contrato está em `app/services/backend/src/stubs/proto/googol.proto` (serviços `Gateway` e `Barrel`). O código Python gerado (`googol_pb2*.py`) **não** é versionado (está no `app/services/backend/src/stubs/proto/.gitignore`): é gerado por `./src/stubs/proto/generate.sh`, a correr a partir de `app/services/backend/` depois da instalação e sempre que o `.proto` mudar.

```python
import grpc
from google.protobuf import empty_pb2

from stubs.proto import googol_pb2, googol_pb2_grpc

gateway = googol_pb2_grpc.GatewayStub(grpc.insecure_channel("localhost:9090"))
gateway.IndexUrl(googol_pb2.UrlRequest(url="https://www.uc.pt")).is_new  # True; ALREADY_EXISTS se o URL já é conhecido
gateway.Search(
    googol_pb2.SearchRequest(query="universidade", page=0)
).results  # 10 resultados, mais ligações recebidas primeiro
gateway.Search(
    googol_pb2.SearchRequest(query="universidade", page=0, page_count=5)
).results  # as 5 primeiras páginas (até 50 resultados) numa só chamada
gateway.Search(
    googol_pb2.SearchRequest(query="universidade", page=2, all=True)
).results  # tudo a partir da página 2 (até MAX_SEARCH_PAGES páginas)
gateway.Inlinks(googol_pb2.UrlRequest(url="https://www.uc.pt")).urls  # páginas que ligam para este URL
gateway.Stats(empty_pb2.Empty())  # pesquisas mais comuns, Barrels e tempos
for s in gateway.WatchStats(empty_pb2.Empty()):  # estatísticas: agora e a cada mudança
    print(s.indexed_pages)
gateway.Health(empty_pb2.Empty())  # estado de saúde
```

| Método                     | Devolve                                                                                                                                                                                                                                                           |
| --------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IndexUrl(url)`           | `is_new` (sempre `true`); erro `INVALID_ARGUMENT` se o URL é inválido (só `http`/`https`) e `ALREADY_EXISTS` se já é conhecido                                                                                                                         |
| `Search(query, page, page_count, all)` | `results`: lista de `{url, title, snippet}`, 10 por página, numa lista só: `page_count` páginas a partir de `page` (0 = só uma), ou todas a partir de `page` com `all`, até `MAX_SEARCH_PAGES`; uma lista mais curta que o pedido quer dizer que os resultados acabaram; páginas com todas as palavras, em qualquer ordem                                                                                                                                                    |
| `Inlinks(url)`            | `urls`: lista de URLs que ligam para `url`                                                                                                                                                                                                                    |
| `Stats()`                 | `{top_searches, barrels: [{address, size, avg_ds}], indexed_pages}`: `top_searches` soma as contagens de todos os Barrels (a Gateway não conta pesquisas), `avg_ds` é o tempo médio de resposta às pesquisas que o próprio Barrel mediu (décimas de segundo) |
| `WatchStats()`            | *stream* de `Stats`: as atuais de imediato e depois uma mensagem **só quando mudam** (uma pesquisa, uma página que fica pesquisável, um Barrel que entra ou sai, mesmo se a mudança veio de outra Gateway: a Gateway volta a perguntar aos Barrels a cada `DISCONNECT_CHECK` s e só envia se a resposta mudou), até o cliente cancelar                                                            |
| `Health()`                | `Struct` com `{healthy, barrels, queued}`                                                                                                                                                                                                                     |
| `RegisterBarrel(address)` | registo e heartbeat de um Barrel (chamar a cada `HEARTBEAT_INTERVAL` s)                                                                                                                                                                                         |
| `NextUrl()`               | o próximo URL da fila (para os workers); bloqueia até haver um, ou `""` ao fim de `NEXT_URL_WAIT` s                                                                                                                                                         |
| `GetRobots(url)`          | o `robots.txt` publicado para o site do URL (`known`, estado HTTP e texto); `known=false` se ninguém o publicou (ou expirou); a Gateway não o lê, quem aplica as regras é o worker; `INVALID_ARGUMENT` se o URL não é seguro |
| `PublishRobots(site, status, text)` | um worker publica o `robots.txt` que descarregou (estado HTTP e texto), para todos os Downloaders; um `5xx` não se guarda; `INVALID_ARGUMENT` para um site que não é `esquema://host[:porta]`, um estado fora de 100..599 ou um texto com mais de 500 KiB |
| `AddUrls(urls)`           | junta à fila os links encontrados que ainda não foram aceites (nem estão no `Seen` nem já indexados num Barrel)                                                                                                                                                                                                   |
| `Indexed(url)`            | um worker avisa que a página desse URL já é pesquisável (acorda os `WatchStats` da Gateway)                                                                                                                                                                         |

## API dos Index Storage Barrels (gRPC)

| Método             | Descrição                                                                                                                                                                |
| ------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Search(terms, offset, limit)` | páginas confirmadas com todas as palavras, em qualquer ordem, `{url, title, snippet}`, ordenadas por ligações recebidas (decrescente; empates por URL); só as `limit` a partir de `offset` (`limit` 0 = todas) |
| `Inlinks(url)`    | lista de URLs que ligam para `url`                                                                                                                                       |
| `Size()`          | número de páginas confirmadas                                                                                                                                            |
| `SearchStats()`   | as pesquisas que este Barrel serviu: `top_queries` (`{query, count}`, as `SEARCH_STATS_TOP` mais comuns), `search_seconds` (tempo total) e `searches` (quantas); a Gateway usa-os nas estatísticas |
| `WatchReport()`   | *stream*: o `BarrelReport` (`size` e as estatísticas de `SearchStats`) ao ligar e a cada mudança (pesquisa servida, páginas confirmadas); as Gateways subscrevem-no em vez de perguntar |
| `Known(urls)`     | os desses URLs que já estão confirmados (a Gateway não os volta a pôr na fila); uma página só pendente não conta; `INVALID_ARGUMENT` se pedir mais de `KNOWN_BATCH` de uma vez |
| `IndexPage(Page)` | passo 1: guarda a página como pendente; responder é o ACK (também para uma página que já tem)                                                                         |
| `Commit(url)`     | passo 2: a página pendente fica pesquisável; `NOT_FOUND` se o Barrel nunca a recebeu                                                                                   |
| `IndexPages(PageList)` | passo 1 para várias páginas, numa só transação (o que os Downloaders usam)                                                                                           |
| `CommitPages(urls)` | passo 2 para várias páginas, tudo ou nada: `NOT_FOUND` (e nada fica pesquisável) se o Barrel nunca recebeu uma delas                                                      |

Entre Barrels (PeerSync, não são para os clientes):

| Método               | Descrição                                                                                                          |
| -------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `Fingerprints()`   | as 256 impressões digitais dos grupos de URLs confirmados (iguais = grupos iguais)                                 |
| `GroupUrls(group)` | os URLs confirmados de um grupo; `INVALID_ARGUMENT` se o grupo não está entre 0 e 255                              |
| `GetPages(urls)`   | as páginas inteiras desses URLs (as que não conhece são saltadas); `INVALID_ARGUMENT` se pedir mais de 10 de uma vez |

## Definição (`googol.proto`)

```protobuf
--8<-- "googol.proto"
```

---

<!-- navegação entre páginas -->
[← Anterior: Configuração](configuration.md) · [Seguinte: Estrutura do código →](code_structure.md)
