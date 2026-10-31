# Googol: motor de pesquisa de páginas Web

[![CI](https://github.com/CarlossOliveira/Googol/actions/workflows/CI.yml/badge.svg)](https://github.com/CarlossOliveira/Googol/actions/workflows/CI.yml)
[![Docs](https://github.com/CarlossOliveira/Googol/actions/workflows/docs.yml/badge.svg)](https://carlossoliveira.github.io/Googol/)
[![Python 3.14](https://img.shields.io/badge/python-3.14-blue.svg)](https://www.python.org/)

Projeto de Sistemas Distribuídos 2026/27, Meta 1. Um motor de pesquisa com crawler automático e pesquisa sobre um índice invertido, em arquitetura distribuída com RPC (gRPC), redundância e failover. O enunciado está em [docs/Enunciado_Meta_1.pdf](docs/Enunciado_Meta_1.pdf).

> **Estado:** Gateway (com balanceamento de carga entre Barrels), Downloaders, Index Storage Barrels (persistentes, com reliable multicast e sincronização entre réplicas) e cliente implementados. Em falta: stop words distribuídas.

## Arquitetura

```mermaid
flowchart LR
    C["Cliente<br/>src/client.py<br/>menu de texto"]
    subgraph GW["Gateways · src/gateway.py"]
        G["Gateway<br/>fila única de URLs + Seen (FIFO com teto)<br/>cache de robots.txt (não descarrega nada)<br/>uma thread por chamada"]
    end
    subgraph DL["Downloaders · src/downloader.py"]
        W["Workers (threads)<br/>download + parse<br/>Outbox: buffer · threads Publisher entregam"]
    end
    subgraph BR["Barrels · src/barrel.py"]
        B["Barrel<br/>índice invertido em ZODB<br/>pendentes → commit"]
    end
    WEB[("Web")]
    CFG[/"googol.properties<br/>Gateways e Barrels por host:port<br/>(relido em runtime)"/]

    C -- "gRPC: IndexUrl, Search,<br/>Inlinks, WatchStats" --> G
    G -- "gRPC: Search, Inlinks, Size, Known<br/>(o Barrel menos ocupado, failover)<br/>SearchStats, Size (a todos, para as estatísticas)" --> B
    B -- "gRPC: RegisterBarrel<br/>(heartbeat)" --> G
    B -- "gRPC: Fingerprints, GroupUrls,<br/>GetPages (PeerSync)" --> B
    W -- "gRPC: NextUrl (bloqueante), AddUrls, Indexed,<br/>GetRobots e PublishRobots (robots.txt)" --> G
    W -- "gRPC: 1. IndexPages → ACK de todos<br/>2. CommitPages a todos (em lote)" --> B
    W -- "HTTP GET (páginas e robots.txt)" --> WEB
    CFG -. "lido por todos" .-> GW
    CFG -.-> DL
    CFG -.-> BR
```

| De → para                | Chamadas                                                          | Para quê                                                                                          |
| ------------------------- | ----------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| Cliente → Gateway        | `IndexUrl`, `Search`, `Inlinks`, `WatchStats`             | As opções do menu; failover para a Gateway seguinte (também a meio do stream das estatísticas) |
| Worker → Gateway         | `NextUrl` (bloqueia com a fila vazia), `GetRobots`, `PublishRobots`, `AddUrls`, `Indexed` | Ir buscar trabalho, ler o `robots.txt` do site à Gateway (e publicá-lo se o site é novo), devolver os links encontrados, avisar que uma página ficou pesquisável |
| Worker → Barrels         | `IndexPages` → ACK, depois `CommitPages` (várias páginas por chamada, a todos os Barrels ao mesmo tempo) | Reliable multicast: as páginas só ficam pesquisáveis com o ACK de todos                             |
| Gateway → um Barrel      | `Search`, `Inlinks`, `Size`, `Known`                                 | Responder ao cliente: o Barrel menos ocupado primeiro, com failover para outro; `Known` diz quais dos URLs que o `Seen` esqueceu já estão indexados                                               |
| Gateway → todos os Barrels | `Size`, `SearchStats`                                              | Montar as estatísticas: os Barrels guardam as pesquisas que serviram e o tempo que levaram; a Gateway pergunta a todos e soma                       |
| Barrel → Gateways        | `RegisterBarrel`                                                | Heartbeat (só depois do primeiro sync): sem ele durante 3 intervalos, o Barrel deixa de ser usado                               |
| Worker → Web             | HTTP `GET`                                                      | Descarregar as páginas e, para um site novo, o seu `robots.txt`                                  |

Quatro tipos de processo, cada um com quantas instâncias se quiser: `src/gateway.py`, `src/downloader.py`, `src/barrel.py` e `src/client.py`.

| Componente                     | Função                                                                                                                                                                                                                                                                             |
| ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Gateway**              | Porta de entrada dos clientes. Faz o **balanceamento de carga** das pesquisas: escolhe o Barrel com menos chamadas em curso (empates pelo menor tempo médio de resposta) e faz failover para outro se falhar. Tem a **fila única de URLs** dos Downloaders (em memória) e o registo dos últimos URLs aceites (`Seen`, um FIFO com teto `MAX_SEEN`); um URL que já esqueceu é perguntado a um Barrel (`Known`), para nenhum ser descarregado duas vezes.                                |
| **Downloader**           | Um processo com `WORKERS` threads independentes, sem orquestrador. Cada worker pede um URL à Gateway, descarrega e analisa a página (BeautifulSoup), lê o `robots.txt` do site (primeiro a cache do Downloader, partilhada por todos os seus workers, depois a Gateway; se o site é novo, descarrega o `robots.txt` e publica-o na Gateway, que o guarda para todos os Downloaders), devolve à Gateway os links encontrados e põe a página no buffer da `Outbox`, que a entrega a todos os Barrels, em lotes e com threads próprias: o worker não espera pelos ACKs.            |
| **Index Storage Barrel** | Uma réplica do índice invertido, num processo próprio, guardada num ficheiro ZODB: cada passo entra numa só transação, por isso um crash nunca deixa uma página a meio. Só responde às pesquisas com páginas confirmadas (com commit), ordenadas por ligações recebidas. **Guarda as estatísticas das pesquisas que serviu** (cada pesquisa e o tempo que levou) no mesmo ficheiro, por isso sobrevivem a um reinício e todas as Gateways veem os mesmos números. Sincroniza-se com os outros Barrels (PeerSync) para ficar igual a eles. |
| **Cliente**              | Menu de texto (`src/client.py`): indexar um URL, pesquisar (10 resultados por página, várias páginas de cada vez), estatísticas e ligações para um URL. Usa a primeira das suas Gateways que responder e repete o pedido quando nenhuma responde.                                                          |

### Documentação detalhada

O detalhe de como o sistema funciona está em `backend/docs/pages/` (e no site publicado, com a API gerada do código):

| Página | O que tem |
| ------ | --------- |
| [Visão geral](backend/docs/pages/overview.md) | O diagrama completo das partes, o que cada uma faz e os fluxos entre elas |
| [Fluxos e algoritmos](backend/docs/pages/flows.md) | Pesquisa, fila de URLs, reliable multicast, PeerSync, entrada e saída de Barrels, failover e a ordem dos pedidos de cada fluxo |
| [Configuração](backend/docs/pages/configuration.md) | Todas as definições do `googol.properties` |
| [Contrato gRPC](backend/docs/pages/contract.md) | A API da Gateway e dos Barrels, e o `googol.proto` |
| [Estrutura do código](backend/docs/pages/code_structure.md) | As pastas, as camadas de abstração e quem depende de quem |

### Dependências entre camadas

O código está em três camadas e as dependências só apontam para baixo: uma peça nunca importa uma camada acima; o que precisa de cima recebe-o por argumento. O diagrama com cada classe está em [Estrutura do código](backend/docs/pages/code_structure.md), e o grafo de `import`s gerado do código na página Arquitetura do site.

```mermaid
flowchart TB
    subgraph L3["Camada 3: orquestração (só liga as peças e guarda a política)"]
        direction LR
        Gateway
        Worker
        Barrel
        Client
    end
    subgraph L2["Camada 2: peças de negócio (services/serviço/components)"]
        direction LR
        GW2["BarrelInfo, Seen, Robots, Consistency"]
        DL2["Outbox, RobotsCheck, web"]
        BR2["Index, PeerSync, SearchStats, clean_page"]
        CL2["GatewayClient"]
    end
    subgraph L1["Camada 1: genérico, não sabe o que é um URL ou um Barrel (services/common)"]
        direction LR
        CORE["Config, Resources, Stubs, Backoff, Loop, Periodic, ThreadPerTask, Registry, words, hash64, is_safe_url"]
    end
    L3 --> L2
    L2 --> L1
    L3 --> L1
```

## Requisitos

- Python 3.14 (outras versões 3.x recentes devem servir)
- Dependências em [backend/requirements.txt](backend/requirements.txt): `grpcio`, `grpcio-tools`, `protobuf`, `beautifulsoup4`, `ZODB` (e as suas dependências)

## Instalação

Um só comando faz tudo o que está abaixo (cria o `backend/.venv` com Python 3.14, instala as dependências, gera o código gRPC e liga os git hooks; pode ser repetido sem problema):

```bash
sh backend/scripts/setup.sh      # PYTHON=/caminho/para/python escolhe o interpretador
```

Ou, passo a passo:

```bash
cd backend
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./src/stubs/proto/generate.sh      # gera o código gRPC a partir de src/stubs/proto/googol.proto
git config core.hooksPath .githooks   # (uma vez) volta a gerar o código gRPC sozinho depois de um pull ou commit que mude o .proto
```

### Automação (hooks e CI)

Os hooks de `.githooks/` e os workflows de `.github/workflows/` ligam-se e desligam-se **só** em [automation.config.yml](automation.config.yml), na raiz. Cada item é `{ enabled, config }` (um workflow é `{ enabled, jobs: { <id>: { enabled } } }`) e o leitor [scripts/automation_config.py](scripts/automation_config.py) valida o esquema: todas as chaves são obrigatórias, chave desconhecida é erro e `enabled` tem de ser `true`/`false` (`yes`/`no` não valem). Um ficheiro inválido faz o hook abortar e o CI falhar. O leitor precisa do PyYAML ([scripts/requirements.txt](scripts/requirements.txt)): o hook instala-o sozinho, com o Python do venv do projeto (ou o do sistema, se não houver venv), da primeira vez que falta; se a instalação falhar, diz o comando a correr à mão. Desligar um job salta também os que dependem dele por `needs`. `SKIP_GITHOOKS=1 git commit ...` salta os hooks uma vez.
## Configuração (`backend/googol.properties`)

Um só ficheiro, já com valores que funcionam numa máquina: não é preciso configurar nada para arrancar. Formato `chave=valor`, comentários com `#` ou `!`. É relido enquanto o sistema corre: acrescentar, tirar ou mudar uma instância de sítio passa a contar sem reiniciar nada. As definições do fim são lidas quando cada processo arranca.

**Cada instância é identificada pela sua localização na rede, `host:port`**, e arranca com ela (ver "Execução"). A configuração diz que Gateways e Barrels existem, e cada instância usa sempre todas as do tipo com que fala:

```properties
# Instâncias: todas as Gateways e todos os Barrels
GATEWAYS=localhost:9090,localhost:9091
BARRELS=localhost:9101,localhost:9102,localhost:9105
```

| Quem        | Usa                                                                              |
| ----------- | -------------------------------------------------------------------------------- |
| Downloader  | Todas as Gateways (de onde tira URLs) e todos os Barrels (onde escreve, com ACK de todos) |
| Gateway     | Todos os Barrels onde pesquisa que lhe enviem heartbeats                         |
| Barrel      | Todas as Gateways (para onde envia heartbeats) e todos os outros Barrels (PeerSync) |
| Cliente     | Todas as Gateways                                                                |

Todas as outras definições (tempos, limites, buffers, tamanhos de lote…) estão comentadas no próprio
`googol.properties` e descritas em [Configuração](backend/docs/pages/configuration.md).

## Execução

A partir de `backend/`, cada comando no seu terminal (a ordem não importa):

```bash
.venv/bin/python src/barrel.py localhost:9101
```

```bash
.venv/bin/python src/barrel.py localhost:9102
```

```bash
.venv/bin/python src/gateway.py localhost:9090
```

```bash
.venv/bin/python src/downloader.py localhost:9301
```

```bash
.venv/bin/python src/client.py
```

O `host:port` de cada processo é a sua localização na rede e a forma como a configuração o identifica. Gateways e Barrels ficam à escuta nessa porta em todas as interfaces e têm de estar em `GATEWAYS`/`BARRELS`. Os Downloaders não ficam à escuta: o endereço só os identifica (no nome do ficheiro de logs). O cliente arranca sem argumentos e usa todas as Gateways. O índice de cada Barrel fica em `backend/data/` (fora do git) e é recuperado quando o Barrel volta a arrancar. Podem correr vários `src/downloader.py`, em várias máquinas: partilham a fila da Gateway.

## Documentação

A documentação do código é gerada a partir das docstrings (padrão Google, obrigatório: o CI falha se faltar alguma) e
publicada no GitHub Pages a cada push para `main`: **https://carlossoliveira.github.io/Googol/**. Tem a API de cada
módulo, o contrato gRPC, o grafo de dependências entre módulos (por camada) e os diagramas de classes, todos gerados
do código atual.

Para a gerar localmente (a partir de `backend/`, com o venv do projeto):

```bash
.venv/bin/python -m pip install -r docs/requirements.txt
```

```bash
./docs/build.sh
```

O site fica em `backend/docs/_build/site/index.html`. Para a ver com pesquisa e navegação a funcionar, servi-lo com `.venv/bin/python -m http.server -d docs/_build/site`.

| Ficheiro                       | O que é                                                                                   |
| ------------------------------ | ------------------------------------------------------------------------------------------ |
| `backend/mkdocs.yml`         | Configuração do MkDocs (tema Material, mkdocstrings com docstrings Google, Mermaid)      |
| `backend/docs/build.sh`      | Gera o código gRPC, as páginas da API, os diagramas e o site (`mkdocs build --strict`) |
| `backend/docs/deps.py`       | O grafo de `import`s entre módulos, agrupado por camada (Mermaid)                       |
| `backend/docs/api_pages.py`  | Uma página por módulo, mais o índice da API                                             |
| `backend/docs/pages/`        | As páginas escritas à mão (início, visão geral, fluxos, configuração, contrato, estrutura, arquitetura, pontos de entrada)           |
| `.github/workflows/docs.yml` | O CD: gera o site e publica-o no GitHub Pages                                              |

Configuração única no GitHub: **Settings → Pages → Build and deployment → Source: GitHub Actions**.

## Limitações conhecidas

- **Um Barrel em baixo pára a indexação dos Downloaders** até ser expulso por eles, ao fim de `MAX_RETRIES` falhas (escolha deliberada: consistência antes de disponibilidade durante esse tempo; depois, consistência eventual com o PeerSync). As pesquisas continuam. Um Barrel atrasado só converge na ronda seguinte (até `SYNC_INTERVAL` s); até lá as pesquisas e as ligações são recusadas com "sistema a recuperar" (o cliente repete sozinho e explica o que se passa), em vez de devolverem resultados incompletos. Um Barrel em baixo não conta como atrasado: as pesquisas continuam com os outros.
- A fila de URLs tem um limite (`MAX_QUEUE`): com ela cheia perdem-se links, por isso o crawl pode ficar incompleto. Os URLs já aceites ficam num FIFO com teto (`MAX_SEEN`): um que a Gateway esqueceu e volta é perguntado a um Barrel (`Known`), por isso só um URL ainda sem commit (em trânsito) ou que falhou no descarregamento pode ser descarregado outra vez.
- A fila de URLs e os URLs já aceites vivem só na memória da Gateway: perdem-se se ela reiniciar. Com várias Gateways, cada uma tem a sua fila.
- Os URLs que um worker está a processar, e as páginas no buffer da `Outbox` ainda não entregues, perdem-se se o processo Downloader morrer (já saíram da fila e já estão marcados como aceites).
- Num Barrel, as escritas (`IndexPages`, `CommitPages`, PeerSync) correm uma de cada vez, mas as leituras (pesquisas, `Size`, PeerSync) têm ligações ZODB próprias e não esperam por elas. Uma pesquisa continua a ordenar todas as páginas encontradas (só devolve a página pedida), e `Size` e a contagem de ligações recebidas percorrem as árvores (O(n)).
- Uma Gateway pode mandar uma pesquisa a um Barrel que ainda não convergiu (entre duas rondas do PeerSync). Só um Barrel que nunca completou a primeira ronda é poupado, porque ainda não envia heartbeats.
- O PeerSync tem um custo de O(256) impressões por vizinho em cada ronda, e uma lista de URLs por grupo diferente; para um índice muito grande, uma caixa de saída por Barrel vizinho encurtaria o atraso.
- Um vizinho vivo mas que demora mais de `SYNC_PROBE_TIMEOUT` a responder a `Fingerprints` (por exemplo, sobrecarregado) é saltado nessa ronda: o Barrel pode ficar pronto sem ter sincronizado com ele, e a Gateway recusa as pesquisas ("sistema a recuperar") até à ronda seguinte.
- Só as primeiras 20 000 palavras de uma página são pesquisáveis.
