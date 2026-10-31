# Googol

Motor de pesquisa de páginas Web (Sistemas Distribuídos 2026/27, Meta 1): crawler, índice invertido e pesquisa
ordenada pelo número de ligações recebidas, com comunicação por gRPC, redundância e failover.

Instalação e execução estão no README do repositório. Esta documentação explica o resto, por esta ordem:

- a [visão geral](overview.md): as partes do sistema, o que cada uma faz e como falam entre si;
- os [fluxos e algoritmos](flows.md): pesquisa, fila de URLs, reliable multicast, sincronização entre Barrels, failover, e a ordem dos pedidos de cada fluxo;
- a [configuração](configuration.md): todas as definições do `googol.properties`;
- o [contrato gRPC](contract.md): a API da Gateway e dos Barrels, e o `googol.proto` tal como está;
- a [estrutura do código](code_structure.md): as pastas, as camadas de abstração e quem depende de quem.

Estas páginas são escritas à mão. As seguintes são **geradas automaticamente** a cada push para `main`:

- a [arquitetura e dependências](architecture.md): os diagramas de dependências e de classes vêm do próprio código (`docs/deps.py` e `pyreverse`);
- os [pontos de entrada](entry_points.md) e a [API](api/index.md) vêm das docstrings do código (padrão Google), módulo a módulo.

## Componentes

| Processo | Responsabilidade |
| --- | --- |
| **Gateway** (`src/gateway.py`) | Porta de entrada dos clientes; fila única de URLs dos workers; escolhe um Barrel para cada pesquisa (failover); estatísticas. Uma thread por chamada, até `GATEWAY_MAX_THREADS`. |
| **Downloader** (`src/downloader.py`) | `WORKERS` threads independentes: pedem um URL à Gateway, descarregam e analisam a página e entregam-na aos Barrels com reliable multicast (ACK de todos, depois commit). |
| **Barrel** (`src/barrel.py`) | Uma réplica do índice invertido em ZODB: páginas pendentes até ao commit, pesquisa por todas as palavras, em qualquer ordem, ordenada por ligações recebidas. |
| **Cliente** (`src/client.py`) | Menu de texto: indexar, pesquisar (10 por página), estatísticas e ligações; failover entre Gateways. |
