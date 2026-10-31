# Googol

Motor de pesquisa de páginas Web (Sistemas Distribuídos 2026/27, Meta 1): crawler, índice invertido e pesquisa
ordenada pelo número de ligações recebidas, com comunicação por gRPC, redundância e failover.

Esta documentação é **gerada automaticamente** a cada push para `main`:

- a [API](api/index.md) vem das docstrings do código (padrão Google), módulo a módulo;
- os [diagramas](architecture.md) de dependências e de classes vêm do próprio código (`docs/deps.py` e `pyreverse`);
- o [contrato gRPC](contract.md) é o `googol.proto` tal como está.

Instalação, execução e configuração estão no README do repositório.

## Componentes

| Processo | Responsabilidade |
| --- | --- |
| **Gateway** (`src/gateway.py`) | Porta de entrada dos clientes; fila única de URLs dos workers; escolhe um Barrel para cada pesquisa (failover); estatísticas. Uma thread por chamada, até `GATEWAY_MAX_THREADS`. |
| **Downloader** (`src/downloader.py`) | `WORKERS` threads independentes: pedem um URL à Gateway, descarregam e analisam a página e entregam-na aos Barrels com reliable multicast (ACK de todos, depois commit). |
| **Barrel** (`src/barrel.py`) | Uma réplica do índice invertido em ZODB: páginas pendentes até ao commit, pesquisa por todas as palavras, em qualquer ordem, ordenada por ligações recebidas. |
| **Cliente** (`src/client.py`) | Menu de texto: indexar, pesquisar (10 por página), estatísticas e ligações; failover entre Gateways. |
