# Specs do frontend (Meta 2)

Os specs definem **o que** o frontend Web do Googol tem de cumprir (requisitos), **como** está feito (desenho) e **como se verifica** (testes, com o resultado de cada um). Vêm do enunciado (`../sd_projeto_meta2_2027_v2.pdf`) e da checklist (`../sd_checklist_meta2_2027.pdf`). A tabela de testes do relatório sai daqui.

Decisões: FastAPI (Python), HTML estático com JavaScript e uma API JSON (MVC: *model* em `types/` e `components/`, *view* em `static/`, *controller* em `controllers/`), `GatewayClient` do backend para o RPC, WebSocket para o tempo real, REST escrito à mão para o GitHub e a IA.

## Specs

| Spec | Área | Pontos da checklist |
| --- | --- | --- |
| [00-arquitetura.md](00-arquitetura.md) | Arquitetura, camadas, configuração, erros | base |
| [01-indexacao.md](01-indexacao.md) | Indexar URL e indexação recursiva | 10 + 10 |
| [02-pesquisa.md](02-pesquisa.md) | Pesquisa, ordenação, paginação, ligações recebidas | 10 + 10 + 10 + 6 |
| [03-websockets.md](03-websockets.md) | Estatísticas em tempo real | 5 + 5 + 5 |
| [04-rest.md](04-rest.md) | GitHub (OAuth 2.0) e análise com IA | 10 + 10 |
| [05-transversais.md](05-transversais.md) | Segurança, acessibilidade, HTTPS, CI, resiliência | obrigatórios + extras |
| [06-defesa.md](06-defesa.md) | Entrega e ensaio da defesa em duas máquinas | obrigatórios |

Cada spec tem: **Requisitos** (`RF-` funcionais, `RNF-` não funcionais), **Desenho**, **Critérios de aceitação** e **Testes** com resultado (`pass`, `fail` ou `—` por correr).

## Níveis de teste

| Prefixo | Nível | O que cobre |
| --- | --- | --- |
| `U` | Unidade | Validação, formatação, peças soltas, com a Gateway falsa; e a lógica do JavaScript, com Node |
| `I` | Integração | O frontend contra Barrels, Gateway e Downloader reais, em portas efémeras |
| `R` | Contrato REST | O cliente do GitHub e da IA contra um servidor HTTP falso |
| `S`, `N`, `A` | Transversais | Segurança, não funcionais e acessibilidade |
| `E` | E2E | Browser real a usar o site (manual) |
| `M` | Manual | Telemóvel, HTTPS num browser, defesa |

## Como correr

```sh
sh tooling/scripts/setup.sh      # uma vez
sh services/frontend/tests/run_all.sh      # testes Python e JavaScript
(cd services/frontend && ../../shared/.venv/bin/ruff check . && ../../shared/.venv/bin/mypy)
```

Os testes do CI correm no job `frontend` (`.github/workflows/CI.yml`, ligado em `automation.config.yml`).

## Matriz de rastreio (checklist → specs)

| Requisito da checklist | Pts | Spec | Testes |
| --- | --- | --- | --- |
| Indexar novo URL | 10 | 01 | U-IDX-01..08, I-IDX-01..04 |
| Indexar iterativamente todos os URLs encontrados | 10 | 01 | I-IDX-05..08 |
| Pesquisar com um conjunto de palavras | 10 | 02 | U-SRCH-01..04, I-SRCH-01..05 |
| Páginas ordenadas por ligações recebidas | 10 | 02 | I-SRCH-06..07 |
| Lista de páginas com ligações para uma página | 10 | 02 | U-SRCH-08, I-SRCH-10..12 |
| Paginação de 10 em 10 | 6 | 02 | U-SRCH-05..07, I-SRCH-08..09 |
| WebSockets: top 10 pesquisas | 5 | 03 | U-WS-07..08, I-WS-02..03 |
| WebSockets: Barrels ativos e tamanhos | 5 | 03 | I-WS-04..06 |
| WebSockets: tempos em décimas de segundo | 5 | 03 | U-WS-01..02, I-WS-07 |
| REST: ficheiros do GitHub | 10 | 04 | R-GH-01..14, I-GH-01..02 |
| REST: texto com IA | 10 | 04 | R-AI-01..11, I-AI-01 |
| Relatório: testes | 2 | 00 a 06 | Estas tabelas |
| HTML e código separados | −5 | 00, 05 | N-NFR-01, N-ARQ-01 |
| Sem erros nem exceções | −5 | 05 | N-NFR-02..03 |
| Distribuído por várias máquinas | −5 | 06 | M-DEF-01..03 |
| HTTPS (extra) | 5 | 05 | M-NFR-05 |
| Telemóvel ou tablet (extra) | 2 | 05 | M-NFR-06..07 |

Stop words (`Grupos de 3`) não entram: o projeto é individual.
