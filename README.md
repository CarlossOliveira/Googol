# Googol: motor de pesquisa de páginas Web

[![CI](https://github.com/CarlossOliveira/Googol/actions/workflows/CI.yml/badge.svg)](https://github.com/CarlossOliveira/Googol/actions/workflows/CI.yml)
[![Python 3.14](https://img.shields.io/badge/python-3.14-blue.svg)](https://www.python.org/)

Projeto de Sistemas Distribuídos 2026/27, Meta 1. Um motor de pesquisa com crawler automático e pesquisa sobre um índice invertido, em arquitetura distribuída com RMI (Pyro5), redundância e failover. O enunciado está em [docs/Enunciado_Meta_1.pdf](docs/Enunciado_Meta_1.pdf).

> **Estado:** Gateway e Downloaders implementados. Em falta: Index Storage Barrels (com reliable multicast), cliente RMI e stop words distribuídas.

## Arquitetura

```text
Cliente --RMI--> Gateway --RMI--> Index Storage Barrels (réplicas do índice)
                    |                    ^
                    | (objetos Python)   | RMI: index_page
                    v                    |
             Downloaders (N orquestradoras, cada uma com workers) ---> Web
```

| Componente                     | Função                                                                                                                                                                                                                                                                                            |
| ------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Gateway**              | Única porta de entrada dos clientes, sem dados próprios. Escolhe um Barrel para cada pesquisa e faz failover para outro se falhar. Entrega os URLs sugeridos aos Downloaders e verifica a saúde das orquestradoras.                                                                              |
| **Downloader**           | Uma orquestradora com a sua fila de URLs de dois níveis (primeiro os pedidos dos utilizadores, depois os links encontrados nas páginas). Cria threads *worker* conforme chegam URLs (entre um mínimo e um máximo) e remove-as quando ficam paradas. Cada worker descarrega a página, analisa-a com BeautifulSoup, envia-a aos Barrels e junta os links encontrados à fila (crawl recursivo). |
| **Index Storage Barrel** | *(por fazer)* Réplicas do índice invertido, persistentes.                                                                                                                                                                                                                                       |
| **Cliente RMI**          | *(por fazer)* Interface simples que invoca o Gateway.                                                                                                                                                                                                                                             |

Os Downloaders e o Gateway correm no mesmo processo, arrancado por `backend/main.py`. Um `Downloader` corresponde a uma orquestradora, e o número de orquestradoras é configurável.

### Failover e health checks

- **Barrels:** o Gateway tenta um Barrel (escolhido aleatoriamente); se falhar a ligação, retira-o e repete o pedido noutro. Um Barrel que volte a arrancar tem de chamar `register_barrel`.
- **Workers que morrem ou falham:** a orquestradora sabe qual URL cada worker está a processar. Se o worker morrer, devolve o URL à fila de onde veio (pedidos de utilizadores continuam com prioridade), arranca outro worker e tenta de novo, até 3 vezes por URL.
- **Orquestradoras e workers:** cada orquestradora reporta o seu estado e o de cada worker (`idle`, `busy`, `stuck` se passar de `STUCK_AFTER` segundos num URL, `dead`). O Gateway verifica-as a cada `HEALTH_INTERVAL` segundos; só encaminha URLs para as saudáveis e passa a fila de uma não saudável para as outras.
- **Gateway:** `health()` devolve o estado do conjunto (Barrels ativos e relatório de cada orquestradora).

## Requisitos

- Python 3.14 (outras versões 3.x recentes devem servir)
- Dependências em [backend/requirements.txt](backend/requirements.txt): `Pyro5`, `beautifulsoup4` (e as suas dependências)

## Instalação

```bash
cd backend
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env     # ajustar se necessário
```

## Configuração (`backend/.env`)

| Variável                           | Significado                                       | Exemplo                                                     |
| ----------------------------------- | ------------------------------------------------- | ----------------------------------------------------------- |
| `GATEWAY_HOST` / `GATEWAY_PORT` | Onde o Gateway fica à escuta                     | `localhost` / `9090`                                    |
| `BARRELS`                         | URIs Pyro dos Barrels, separados por vírgula     | `PYRO:barrel1@localhost:9101,PYRO:barrel2@localhost:9102` |
| `ORCHESTRATORS`                   | Número de orquestradoras (Downloaders)           | `2`                                                       |
| `MIN_WORKERS` / `MAX_WORKERS`   | Workers por orquestradora                         | `1` / `8`                                               |
| `STUCK_AFTER`                     | Segundos num URL até um worker contar como preso | `60`                                                      |
| `HEALTH_INTERVAL`                 | Segundos entre verificações de saúde           | `5`                                                       |

Variáveis de ambiente reais têm prioridade sobre o ficheiro, por exemplo `GATEWAY_PORT=9095 python main.py`.

## Execução

A partir de `backend/`:

```bash
.venv/bin/python main.py
# Gateway at PYRO:gateway@localhost:9090
```

Sem Barrels acessíveis o Gateway arranca, mas as pesquisas falham com `no active barrels` e os Downloaders pausam e voltam a tentar com um URL de cada vez, com intervalos crescentes (1 s até 30 s), sem perder nenhum URL nem sobrecarregar os sites. Quando um Barrel volta, o envio retoma de imediato. O mesmo vale para um Barrel que responda com erros.

## API do Gateway (RMI)

```python
import Pyro5.api

gateway = Pyro5.api.Proxy("PYRO:gateway@localhost:9090")
gateway.index_url("https://www.uc.pt")     # True se o URL é novo
gateway.search("universidade", 0)          # página 0 (10 resultados), mais ligações recebidas primeiro
gateway.inlinks("https://www.uc.pt")       # páginas que ligam para este URL
gateway.stats()                            # pesquisas mais comuns, Barrels e tempos de resposta
gateway.health()                           # estado de saúde do backend
```

| Método                   | Devolve                                                                                        |
| ------------------------- | ---------------------------------------------------------------------------------------------- |
| `index_url(url)`        | `bool`: `False` se o URL é inválido (só `http`/`https`) ou já conhecido            |
| `search(query, page=0)` | lista de `{url, title, snippet}`, 10 por página, só páginas com **todos** os termos |
| `inlinks(url)`          | lista de URLs que ligam para `url`                                                           |
| `stats()`               | `{top_searches: [...], barrels: [{uri, size, avg_ds}]}` (`avg_ds` em décimas de segundo)  |
| `health()`              | `{healthy, barrels, downloaders: [...]}`                                                     |
| `register_barrel(uri)`  | regista (ou volta a registar) um Barrel                                                        |

## Contrato dos Index Storage Barrels

Os Barrels têm de expor por Pyro:

| Método                      | Descrição                                                                                             |
| ---------------------------- | ------------------------------------------------------------------------------------------------------- |
| `search(terms: list[str])` | lista de `{url, title, snippet}` com todos os termos, ordenada por ligações recebidas (decrescente) |
| `inlinks(url: str)`        | lista de URLs que ligam para `url`                                                                    |
| `size()`                   | tamanho do índice (`int`)                                                                            |
| `index_page(page: dict)`   | recebe `{url, title, snippet, words, links}` de um Downloader                                         |

## Estrutura do código

```text
backend/
├── main.py                        # arranque: lê o .env, cria Downloaders e Gateway
├── .env.example                   # modelo de configuração
├── requirements.txt
├── gateway/src/gateway.py         # Gateway (RMI)
└── downloader/src/downloader.py   # Downloader (orquestradora + workers)
```

Os atalhos deliberados estão assinalados no código com comentários `ponytail:`, que indicam o limite e quando vale a pena melhorar.

## Limitações conhecidas

- O envio das páginas aos Barrels é um simples *one-to-many*; o reliable multicast do enunciado vai substituí-lo.
- Os URLs já vistos (partilhados por todas as orquestradoras) ficam só em memória. Um URL que já esteja em fila como link encontrado não passa à frente se um utilizador o pedir depois.
- As estatísticas são pedidas pelo cliente, não enviadas quando mudam.
