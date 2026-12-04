# Googol: motor de pesquisa de páginas Web

Googol é um motor de pesquisa com crawler e índice invertido (Sistemas Distribuídos 2026/27). Os componentes comunicam por gRPC, com redundância e failover.

- **Meta 1, backend:** Gateway, Downloaders, Barrels e cliente de texto. O enunciado está em [Enunciado_Meta_1.pdf](app/services/backend/docs/entrega/Enunciado_Meta_1.pdf).
- **Meta 2, frontend Web:** um servidor FastAPI que é cliente da Gateway. Tem a sua própria documentação em [app/services/frontend/README.md](app/services/frontend/README.md).

## Índice

As páginas abaixo documentam o backend. O frontend tem a sua documentação à parte (última linha da tabela). Para pôr o backend a funcionar, basta a primeira página.

| Página | O que tem |
| ------ | --------- |
| [Instalação e execução](app/services/backend/docs/pages/installation.md) | Requisitos, instalação, execução de cada processo, git hooks, Docker e geração da documentação |
| [Visão geral](app/services/backend/docs/pages/overview.md) | O resumo da arquitetura, o diagrama completo e o que cada parte faz |
| [Fluxos e algoritmos](app/services/backend/docs/pages/flows.md) | Pesquisa, fila de URLs, reliable multicast, PeerSync, entrada e saída de Barrels e failover |
| [Configuração](app/services/backend/docs/pages/configuration.md) | Todas as definições do `googol.properties` |
| [Contrato gRPC](app/services/backend/docs/pages/contract.md) | A API da Gateway e dos Barrels, e o `googol.proto` |
| [Estrutura do código](app/services/backend/docs/pages/code_structure.md) | As pastas, as camadas de abstração e quem depende de quem |
| [Arquitetura e dependências](app/services/backend/docs/pages/architecture.md) | Os diagramas de dependências e de classes, gerados do código |
| [Pontos de entrada](app/services/backend/docs/pages/entry_points.md) | Os quatro executáveis, a partir das docstrings |
| [Limitações conhecidas](app/services/backend/docs/pages/limitations.md) | O que o sistema não faz, ou faz com um limite conhecido |
| [Frontend Web](app/services/frontend/README.md) | Arquitetura, configuração, deploy em duas máquinas, operação e troubleshooting do servidor Web (Meta 2); os specs estão em `app/services/frontend/docs/specs/` |

Todas as páginas são escritas à mão, exceto a arquitetura, os pontos de entrada e a API de cada módulo. Estas três são geradas do código a cada push para `main`.

---

[Seguinte: Instalação e execução →](app/services/backend/docs/pages/installation.md)
