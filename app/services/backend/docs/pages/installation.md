# Instalação e execução

## Requisitos

- Python 3.14.
- As dependências de `app/services/backend/requirements.txt` (as de execução): `grpcio`, `protobuf`, `beautifulsoup4` e `ZODB`. O `requirements.dev.txt` traz o `grpcio-tools` (gera o código gRPC) e o `ruff` e o `mypy` (verificações).

## Instalação

Um só comando cria o `app/shared/.venv` (partilhado pelo backend e pelo servidor Web), instala as dependências dos dois, gera o código gRPC, copia os `googol.properties` que faltam e liga os git hooks. Podes repeti-lo sem problema:

```bash
sh tooling/scripts/setup.sh      # PYTHON=/caminho/para/python escolhe o interpretador
```

Também podes fazer cada passo à mão:

```bash
python -m venv shared/.venv
shared/.venv/bin/python -m pip install -r services/backend/requirements.txt -r services/backend/requirements.dev.txt
shared/src/stubs/proto/generate.sh      # gera o código gRPC a partir de app/shared/src/stubs/proto/googol.proto
git config core.hooksPath .githooks   # (uma vez) gera o código gRPC depois de um pull ou commit que mude o .proto
```

### Automação (hooks e CI)

Os hooks de `.githooks/` e os workflows de `.github/workflows/` ligam-se e desligam-se só em `automation.config.yml`, na raiz.

- Cada hook é `{ enabled, config }`. Cada workflow é `{ enabled, jobs: { <id>: { enabled } } }`.
- O leitor `app/tooling/scripts/automation_config.py` exige todas as chaves, recusa chaves desconhecidas e só aceita `true`/`false` em `enabled`. Um ficheiro inválido faz o hook abortar e o CI falhar.
- O leitor precisa do PyYAML (`app/tooling/scripts/requirements.txt`). O hook instala-o na primeira vez que falta e, se falhar, mostra o comando a correr à mão.
- Desligar um job salta também os que dependem dele por `needs`.
- `SKIP_GITHOOKS=1 git commit ...` salta os hooks uma vez.

## Execução

Corre cada comando no seu terminal, a partir da pasta `app/`. A ordem não importa:

```bash
shared/.venv/bin/python services/backend/src/barrel.py localhost:9101
```

```bash
shared/.venv/bin/python services/backend/src/barrel.py localhost:9102
```

```bash
shared/.venv/bin/python services/backend/src/gateway.py localhost:9090
```

```bash
shared/.venv/bin/python services/backend/src/downloader.py localhost:9301
```

```bash
shared/.venv/bin/python services/backend/src/client.py
```

O `host:port` é a localização do processo na rede e o nome com que a configuração o identifica.

Todos os comandos (e o do servidor Web) aceitam a flag opcional `--config FICHEIRO` (ou `--config=FICHEIRO`), por exemplo `shared/.venv/bin/python services/backend/src/gateway.py --config /etc/googol/gw.properties localhost:9090`. Sem ela usam `resources/googol.properties`. Um caminho relativo conta a partir da pasta onde corres o comando.

- Gateways e Barrels escutam nessa porta em todas as interfaces e têm de estar em `GATEWAYS`/`BARRELS`.
- Os Downloaders não escutam. O endereço só os identifica, no nome do ficheiro de logs. Podes correr vários, em várias máquinas: partilham a fila da Gateway.
- O cliente arranca sem argumentos e usa todas as Gateways.
- O índice de cada Barrel fica em `app/services/backend/data/`, fora do git. O Barrel recupera-o quando volta a arrancar.

## Servidor Web (Meta 2)

O servidor Web é um serviço à parte, com o seu `setup.sh`, a sua configuração e o seu README (`app/services/frontend/README.md`). Precisa de pelo menos uma Gateway a correr e do código gRPC deste backend (`setup.sh` acima). A configuração dele tem de listar as mesmas Gateways que a do backend.

## Gerar esta documentação

O CI gera a documentação a partir das docstrings (padrão Google) e publica-a a cada push para `main`: **https://carlossoliveira.github.io/Googol/**. O site tem a API de cada módulo, o contrato gRPC, o grafo de dependências e os diagramas de classes.

Para a gerar localmente, a partir da pasta `app/` e com o venv do projeto:

```bash
shared/.venv/bin/python -m pip install -r services/backend/docs/requirements.txt
```

```bash
sh resources/scripts/build_docs.sh
```

O site fica em `app/services/backend/docs/_build/site/index.html`. Para ter pesquisa e navegação, serve-o com `shared/.venv/bin/python -m http.server -d services/backend/docs/_build/site`.

Os scripts de `app/services/backend/resources/scripts/` (`build_docs.sh`, `deps.py`, `api_pages.py`) e o `app/services/backend/mkdocs.yml` fazem o build. O workflow `.github/workflows/docs.yml` publica o site no GitHub Pages.

Configura o GitHub uma só vez: **Settings → Pages → Build and deployment → Source: GitHub Actions**.

---

## Docker

O `Dockerfile` está em `app/services/backend/` e o contexto do build é `app/` (junta o `src/` do backend com `app/shared/src/`). O `docker-compose.yaml` e o `Makefile` estão em `deployment/docker/`. Corre a partir dessa pasta:

```bash
make up       # gera o googol.properties do Docker, constrói a imagem e arranca 1 Gateway, 2 Barrels e 1 Downloader
make client   # abre o menu de texto
make logs     # segue os logs
make down     # pára (os índices ficam nos volumes); make clean apaga também os volumes
```

O `make up` gera o `googol.properties` do Docker a partir do `.example`. Só `GATEWAYS` e `BARRELS` mudam, para os nomes dos serviços. O ficheiro não vai para o git. Para juntar uma instância, acrescenta o serviço ao compose e o seu `host:port` ao `Makefile`.

<!-- navegação entre páginas -->
[← Anterior: README](https://github.com/CarlossOliveira/Googol/blob/main/README.md) · [Seguinte: Visão geral →](overview.md)
