# Instalação e execução

## Requisitos

- Python 3.14 (outras versões 3.x recentes devem servir)
- Dependências em `backend/requirements.txt`: `grpcio`, `grpcio-tools`, `protobuf`, `beautifulsoup4`, `ZODB` (e as suas dependências)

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

Os hooks de `.githooks/` e os workflows de `.github/workflows/` ligam-se e desligam-se **só** em `automation.config.yml`, na raiz. Cada item é `{ enabled, config }` (um workflow é `{ enabled, jobs: { <id>: { enabled } } }`) e o leitor `scripts/automation_config.py` valida o esquema: todas as chaves são obrigatórias, chave desconhecida é erro e `enabled` tem de ser `true`/`false` (`yes`/`no` não valem). Um ficheiro inválido faz o hook abortar e o CI falhar. O leitor precisa do PyYAML (`scripts/requirements.txt`): o hook instala-o sozinho, com o Python do venv do projeto (ou o do sistema, se não houver venv), da primeira vez que falta; se a instalação falhar, diz o comando a correr à mão. Desligar um job salta também os que dependem dele por `needs`. `SKIP_GITHOOKS=1 git commit ...` salta os hooks uma vez.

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

## Gerar esta documentação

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
| `backend/docs/pages/`        | As páginas escritas à mão (início, instalação, visão geral, fluxos, configuração, contrato, estrutura, arquitetura, pontos de entrada, limitações)           |
| `.github/workflows/docs.yml` | O CD: gera o site e publica-o no GitHub Pages                                              |

Configuração única no GitHub: **Settings → Pages → Build and deployment → Source: GitHub Actions**.

---

<!-- navegação entre páginas -->
[← Anterior: README](https://github.com/CarlossOliveira/Googol/blob/main/README.md) · [Seguinte: Visão geral →](overview.md)
