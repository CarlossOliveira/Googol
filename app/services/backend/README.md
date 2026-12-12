# Googol · Backend (Meta 1)

Backend do Googol, o motor de pesquisa de páginas Web de Sistemas Distribuídos 2026/27. Quatro tipos de processo (Gateway, Downloader, Barrel e cliente de texto) falam por gRPC, cada um com quantas instâncias se quiser. Um crawler descarrega as páginas, os Barrels guardam o índice invertido e a pesquisa ordena os resultados pelo número de ligações recebidas.

A documentação completa (visão geral, fluxos, configuração, contrato gRPC, estrutura do código e limitações) está em `docs/pages/`. Gera-se com `sh resources/scripts/build_docs.sh` e publica-se em https://carlossoliveira.github.io/Googol/.

Funcionalidades: indexar um URL, pesquisar (páginas de 10, todas as palavras, ordenadas por ligações recebidas), ver as páginas que ligam a um URL, estatísticas em tempo real, failover de Gateways e Barrels e recuperação automática dos Barrels (PeerSync).

## Arquitetura

```mermaid
flowchart LR
    C[Cliente] -- "gRPC: IndexUrl, Search, Inlinks, WatchStats" --> G[Gateway]
    G -- "Search, Known" --> R1[Barrel 1]
    G --> R2[Barrel 2]
    D[Downloader] -- "NextUrl, AddUrls, GetRobots" --> G
    D -- "IndexPages → ACK, CommitPages" --> R1
    D --> R2
    R1 <-- "PeerSync" --> R2
    R1 -- "heartbeat" --> G
```

O código está em `src/services/`, por camadas (dependências só para baixo): `common/` (config, RPC, threads, logs; genérico) → `<serviço>/components/` (as peças de cada serviço) → `gateway.py`, `worker.py`, `barrel.py` e `client.py` (só ligam as peças). Os pontos de entrada são `src/gateway.py`, `src/downloader.py`, `src/barrel.py` e `src/client.py`. O código usado também pelo frontend vive em `app/shared/src/`.

## Requisitos

- Python 3.14.
- As dependências de `requirements.txt` (`grpcio`, `protobuf`, `beautifulsoup4`, `ZODB`). O `requirements.dev.txt` traz o `grpcio-tools`, o `ruff` e o `mypy`.

## Configuração

Tudo está em `resources/googol.properties` (local, fora do git). O modelo versionado é `resources/googol.properties.example`, que o `setup.sh` copia se o ficheiro faltar. As chaves estão comentadas no modelo e descritas em `docs/pages/configuration.md`. O ficheiro pode importar outro com `include=<caminho>`. As principais:

| Chave | Para quê |
| --- | --- |
| `GATEWAYS` | Gateways do sistema (`host:porta`, separadas por vírgulas). Relida em execução. |
| `BARRELS` | Barrels do sistema. Quem não está na lista deixa de ser usado, mesmo com o processo a correr. Relida em execução. |
| `WORKERS`, `BUFFER_SIZE` | Threads de download de cada Downloader e páginas em buffer por worker. |
| `MAX_RETRIES`, `PROBE_INTERVAL` | Falhas seguidas que expulsam um Barrel de um Downloader e pausa entre sondagens ao expulso. |
| `MAX_QUEUE`, `MAX_SEEN` | Limites da fila de URLs e da memória de URLs já aceites da Gateway. |

## Deploy

A partir da pasta `app/`:

```sh
sh tooling/scripts/setup.sh                # .venv partilhado (shared/.venv), dependências, código gRPC e googol.properties
$EDITOR services/backend/resources/googol.properties           # pelo menos GATEWAYS e BARRELS
shared/.venv/bin/python services/backend/src/barrel.py localhost:9101
shared/.venv/bin/python services/backend/src/barrel.py localhost:9102
shared/.venv/bin/python services/backend/src/gateway.py localhost:9090
shared/.venv/bin/python services/backend/src/downloader.py localhost:9301
shared/.venv/bin/python services/backend/src/client.py
```

Corre cada comando num terminal. A ordem não importa. O `host:porta` é a localização do processo e tem de estar em `GATEWAYS`/`BARRELS` (Gateways e Barrels). O Downloader não escuta: o endereço só o identifica nos logs. Para usar outro ficheiro de configuração: `... --config CAMINHO host:porta`. Para juntar uma instância com o sistema a correr, acrescenta o `host:porta` dela ao `googol.properties`.

### Em duas máquinas (defesa)

| Máquina | Corre | Configuração |
| --- | --- | --- |
| #1 | Gateway, 1 Barrel, 1 Downloader, cliente | `GATEWAYS` e `BARRELS` com o IP da #1 e o da #2 (nunca `localhost`) |
| #2 | 1 Barrel, servidor Web, browser | `BARRELS` igual ao da #1; `GATEWAYS` do frontend com o IP da #1 |

## Operação

- Testes: `sh tests/run_all.sh` a partir de `app/services/backend/` (Barrels, Gateway e Downloader reais em portas efémeras).
- Verificações: `ruff check .`, `ruff format --check .` e `mypy`, também a partir de `app/services/backend/`.
- Logs: `data/logs/<tipo>-<host>-<porta>.jsonl` (uma linha JSON por registo).
- Índices: `data/barrel-<host>-<porta>.fs`. O Barrel recupera-o quando volta a arrancar.
- Parar: Ctrl+C. Ordem aconselhada: Downloaders, Gateways, Barrels.
- Código gRPC: depois de mudar o `googol.proto`, corre `shared/src/stubs/proto/generate.sh`.

## Troubleshooting

| Sintoma | Causa provável |
| --- | --- |
| A pesquisa diz "no active barrels" | Nenhum Barrel corre, ou nenhum está em `BARRELS` e envia heartbeats à Gateway. |
| A pesquisa diz "system recovering" | Os Barrels sincronizam entre si. O cliente repete sozinho; tenta daqui a pouco. |
| Os Downloaders não indexam e o buffer enche | Um Barrel de `BARRELS` está em baixo. Aguarda a expulsão (`MAX_RETRIES`) ou tira-o da lista. |
| A fila da Gateway cresce | O mesmo caso: os workers deixam de pedir URLs com o buffer cheio. |
| `KeyError` no arranque | Falta uma chave no `googol.properties`. Compara com o `.example`. |
| `ModuleNotFoundError: stubs.proto` | Falta o código gRPC. Corre `shared/src/stubs/proto/generate.sh`. |
| Um Barrel novo não aparece nas pesquisas | Ainda não acabou a primeira ronda do PeerSync, ou o endereço não está em `BARRELS`. |

## Limites conhecidos

- Um Barrel em baixo pára a indexação até ser expulso: escolha deliberada de consistência antes de disponibilidade. As pesquisas continuam.
- A fila de URLs e os URLs aceites vivem só na memória da Gateway e perdem-se se ela reiniciar.
- As páginas no buffer do Downloader perdem-se se o processo morrer.
- O Downloader só indexa `text/html`, e só as primeiras 20 000 palavras de cada página são pesquisáveis.
- A lista completa está em `docs/pages/limitations.md`.
