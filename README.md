# Googol: motor de pesquisa de páginas Web

[![CI](https://github.com/CarlossOliveira/Googol/actions/workflows/CI.yml/badge.svg)](https://github.com/CarlossOliveira/Googol/actions/workflows/CI.yml)
[![Docs](https://github.com/CarlossOliveira/Googol/actions/workflows/docs.yml/badge.svg)](https://carlossoliveira.github.io/Googol/)
[![Python 3.14](https://img.shields.io/badge/python-3.14-blue.svg)](https://www.python.org/)

Projeto de Sistemas Distribuídos 2026/27, Meta 1. Um motor de pesquisa com crawler automático e pesquisa sobre um índice invertido, em arquitetura distribuída com RPC (gRPC), redundância e failover. O enunciado está em [Enunciado_Meta_1.pdf](app/services/backend/docs/entrega/Enunciado_Meta_1.pdf).

## Componentes

Quatro tipos de processo, de cada um quantas instâncias se quiser (em máquinas diferentes, listadas no `googol.properties`):

| Processo | Responsabilidade |
| --- | --- |
| **Gateway** (`resources/src/gateway.py`) | Porta de entrada dos clientes; fila única de URLs dos workers; escolhe um Barrel para cada pesquisa (failover); estatísticas. Uma thread por chamada, até `GATEWAY_MAX_THREADS`. |
| **Downloader** (`resources/src/downloader.py`) | `WORKERS` threads independentes: pedem um URL à Gateway, descarregam e analisam a página e entregam-na aos Barrels com reliable multicast (ACK de todos, depois commit). |
| **Barrel** (`resources/src/barrel.py`) | Uma réplica do índice invertido em ZODB: páginas pendentes até ao commit, pesquisa por todas as palavras, em qualquer ordem, ordenada por ligações recebidas. |
| **Cliente** (`resources/src/client.py`) | Menu de texto: indexar, pesquisar (10 por página), estatísticas e ligações; failover entre Gateways. |

## Índice

Lê-se por esta ordem. Para pôr o sistema a funcionar, basta a primeira página.

| Página | O que tem |
| ------ | --------- |
| [Instalação e execução](app/services/backend/docs/pages/installation.md) | Requisitos, `sh app/services/backend/scripts/setup.sh`, como arrancar cada processo, os git hooks e como gerar a documentação |
| [Visão geral](app/services/backend/docs/pages/overview.md) | O resumo da arquitetura, o diagrama completo e o que cada parte faz |
| [Fluxos e algoritmos](app/services/backend/docs/pages/flows.md) | Pesquisa, fila de URLs, reliable multicast, PeerSync, entrada e saída de Barrels e failover |
| [Configuração](app/services/backend/docs/pages/configuration.md) | Todas as definições do `googol.properties` |
| [Contrato gRPC](app/services/backend/docs/pages/contract.md) | A API da Gateway e dos Barrels, e o `googol.proto` |
| [Estrutura do código](app/services/backend/docs/pages/code_structure.md) | As pastas, as camadas de abstração e quem depende de quem |
| [Arquitetura e dependências](app/services/backend/docs/pages/architecture.md) | Os diagramas de dependências e de classes, gerados do código |
| [Pontos de entrada](app/services/backend/docs/pages/entry_points.md) | Os quatro executáveis, a partir das docstrings |
| [Limitações conhecidas](app/services/backend/docs/pages/limitations.md) | O que o sistema não faz, ou faz com um limite conhecido |

Estas páginas são escritas à mão, exceto a arquitetura e dependências (os diagramas vêm do próprio código, por `docs/deps.py` e `pyreverse`), os pontos de entrada e a API de cada módulo (das docstrings, padrão Google), que são **geradas automaticamente** a cada push para `main`.

---

[Seguinte: Instalação e execução →](app/services/backend/docs/pages/installation.md)
