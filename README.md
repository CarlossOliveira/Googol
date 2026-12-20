# Googol: motor de pesquisa de páginas Web

Googol é um motor de pesquisa com crawler e índice invertido de páginas Web. Os componentes comunicam por gRPC, com redundância e failover.

- **Backend:** Gateway, Downloaders, Barrels e cliente de texto. A documentação está em [app/services/backend/README.md](app/services/backend/README.md).
- **Frontend Web:** um servidor FastAPI que é cliente da Gateway. Tem a sua própria documentação em [app/services/frontend/README.md](app/services/frontend/README.md).

## Índice

As páginas abaixo documentam o backend. O frontend tem a sua documentação à parte (última linha da tabela). Para pôr o backend a funcionar, basta a primeira página.

| Página | O que tem |
| ------ | --------- |
| [Instalação e execução](app/services/backend/docs/pages/installation.md) | Requisitos, instalação, execução de cada processo, git hooks e geração da documentação |
| [Visão geral](app/services/backend/docs/pages/overview.md) | O resumo da arquitetura, o diagrama completo e o que cada parte faz |
| [Fluxos e algoritmos](app/services/backend/docs/pages/flows.md) | Pesquisa, fila de URLs, reliable multicast, PeerSync, entrada e saída de Barrels e failover |
| [Configuração](app/services/backend/docs/pages/configuration.md) | Todas as definições do `googol.properties` |
| [Contrato gRPC](app/services/backend/docs/pages/contract.md) | A API da Gateway e dos Barrels, e o `googol.proto` |
| [Estrutura do código](app/services/backend/docs/pages/code_structure.md) | As pastas, as camadas de abstração e quem depende de quem |
| [Arquitetura e dependências](app/services/backend/docs/pages/architecture.md) | Os diagramas de dependências e de classes, gerados do código |
| [Pontos de entrada](app/services/backend/docs/pages/entry_points.md) | Os quatro executáveis, a partir das docstrings |
| [Frontend Web](app/services/frontend/README.md) | Arquitetura, configuração, deploy em duas máquinas, operação e troubleshooting do servidor Web |

Todas as páginas são escritas à mão, exceto a arquitetura, os pontos de entrada e a API de cada módulo. Estas três são geradas do código a cada push para `main`.

## Contribuir, segurança e licença

- [Como contribuir](.github/CONTRIBUTING.md): ambiente, verificações, regras do código, documentação e commits.
- [Política de segurança](SECURITY.md): como reportar uma vulnerabilidade e o que são limites conhecidos.
- [Licença MIT](LICENSE).

Autores: Carlos Miguel Almeida de Oliveira e Francisca César.

---

[Seguinte: Instalação e execução →](app/services/backend/docs/pages/installation.md)
