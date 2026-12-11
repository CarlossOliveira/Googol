# Instalação e execução

O servidor Web é um cliente da Gateway do backend. Põe primeiro o backend a funcionar (ver a instalação do backend em `app/services/backend/docs/pages/installation.md`).

## Requisitos

- Python 3.14 e o backend instalado (o servidor Web usa o código gRPC gerado em `app/shared/src/stubs/proto/`).
- As dependências de `app/services/frontend/requirements.txt` (as de execução): `fastapi`, `uvicorn`, `python-multipart`, `websockets`, `grpcio` e `protobuf`. O `requirements.dev.txt` traz o `httpx` (cliente dos testes), o `ruff`, o `mypy` e as dependências do backend, porque os testes arrancam Barrels, uma Gateway e um Downloader reais.
- Node 20 ou superior, só para os testes de JavaScript.
- Para o GitHub: uma *OAuth App* em https://github.com/settings/developers. Para a IA: uma chave de uma API *chat completions* (ou um Ollama local, sem chave). As duas integrações são opcionais.

## Instalação

O mesmo comando do backend prepara os dois serviços: cria o `app/shared/.venv`, instala as dependências, gera o código gRPC e copia os `googol.properties` que faltam. Podes repeti-lo sem problema:

```bash
sh tooling/scripts/setup.sh      # PYTHON=/caminho/para/python escolhe o interpretador
```

Depois edita `app/services/frontend/resources/googol.properties`: pelo menos `GATEWAYS`, com as mesmas Gateways do backend (ver [Configuração](configuration.md)).

## Execução

A partir da pasta `app/`, com o backend a correr:

```bash
shared/.venv/bin/python services/frontend/src/webserver.py --http 0.0.0.0:8000
```

O `host:port` é onde os browsers chegam ao servidor (ele escuta nesse `host`; só com a porta, como `8000`, escuta em todas as interfaces). Abre `http://<máquina>:8000/`. Podes arrancar vários servidores Web, mas cada um tem as suas sessões (ver [Limitações conhecidas](limitations.md)).

### HTTPS (opcional)

Gera um certificado de teste (o comando está no `googol.properties.example`), põe `HTTPS_ENABLED=true` e reinicia. O servidor passa a servir HTTPS, as estatísticas usam `wss://` e o cookie da sessão ganha a marca `Secure`. Com HTTPS ligado o arranque usa `--http` e `--https` (`... src/webserver.py --http 8000 --https 172.20.10.4:8443`): o servidor serve o site na porta `https` e a porta `http` redireciona para ela (sem `--http` não há redirecionamento). Cada endereço leva sempre a sua flag; com `HTTPS_ENABLED=false`, `--https` é um erro.

### Em duas máquinas

| Máquina | Corre | Configuração |
| ------- | ----- | ------------ |
| #1 | Gateway, 1 Barrel, 1 Downloader, cliente de texto | `GATEWAYS` e `BARRELS` do backend com o IP da #1 e o da #2 (nunca `localhost`) |
| #2 | 1 Barrel, servidor Web, browser | `BARRELS` do backend igual ao da #1; `GATEWAYS` do frontend com o IP da #1 |

Antes da demonstração, corre `sh services/frontend/scripts/preflight.sh <host:porta do servidor Web>`. Verifica o servidor, as páginas, uma pesquisa pelas Gateways e as integrações, e diz `READY` ou `NOT READY`. Uma integração desligada é um aviso, não uma falha.

## Testes

```bash
sh services/frontend/tests/run_all.sh     # Python (com Barrels, Gateway e Downloader reais) e JavaScript (node --test)
```

Os testes no browser estão em `tests/e2e/` (Playwright e um Chromium; ver o início de cada ficheiro) e correm à mão. As verificações estáticas correm-se com `shared/.venv/bin/ruff check services/frontend` e, a partir de `app/services/frontend/`, `../../shared/.venv/bin/mypy` (o `mypy.ini` está lá).

## Gerar a documentação

O site que estás a ler gera-se das docstrings e destas páginas:

```bash
sh services/frontend/resources/scripts/build_docs.sh
```

O script usa o `app/shared/.venv` por omissão (`PYTHON=` escolhe outro). Esse ambiente tem de ter o `requirements.txt` e o `requirements.dev.txt` do backend, o `requirements.txt` do frontend e o `docs/requirements.txt`. O resultado fica em `app/services/frontend/docs/_build/site/index.html`.

---

<!-- navegação entre páginas -->
[← Anterior: README do frontend](https://github.com/CarlossOliveira/Googol/blob/main/app/services/frontend/README.md) · [Seguinte: Visão geral →](overview.md)
