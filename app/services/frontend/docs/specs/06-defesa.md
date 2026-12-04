# 06 · Entrega e ensaio da defesa

A checklist pede duas máquinas, 15 minutos de preparação e tudo a funcionar sem erros. Este spec define como se prepara e se ensaia. Depende de todos os anteriores.

## Requisitos

| Id | Requisito | Checklist |
| --- | --- | --- |
| RF-DEF-01 | O projeto corre distribuído por duas máquinas: na #1 a Gateway, 1 Barrel, 1 Downloader e o cliente RPC; na #2 1 Barrel, o servidor Web e um browser. | −5 |
| RF-DEF-02 | Quem chega 15 minutos antes prepara tudo só com o `README.md` do frontend e o do backend, sem editar código: só os `googol.properties` (IPs reais em `GATEWAYS` e `BARRELS`, nunca `localhost`). | −10 (pontualidade) |
| RF-DEF-03 | `scripts/preflight.sh host:porta` verifica o servidor, as páginas, uma pesquisa pelas Gateways e as integrações, e diz `READY` ou `NOT READY`. Uma integração desligada é um aviso, não uma falha. | |
| RF-DEF-04 | O roteiro mostra cada requisito da checklist por ordem, no browser e no cliente RPC, com o mesmo resultado nos dois. | |
| RF-DEF-05 | Durante o roteiro não aparece nenhum erro nem exceção: nem no ecrã, nem na consola do browser, nem nos logs. | −5 |
| RF-DEF-06 | O README do frontend segue a ordem fixa: propósito, arquitetura (Mermaid), requisitos, configuração, deploy, operação, *troubleshooting*, limites. | −5 (código legível) |
| RF-DEF-07 | Todos os testes automáticos passam (`sh tests/run_all.sh`) e a tabela de testes do relatório sai destes specs (descrição e *pass/fail* de cada teste). | Relatório 2 pts |

## Desenho

| Peça | Ficheiro |
| --- | --- |
| Instalação, configuração, deploy em duas máquinas, operação, *troubleshooting* | `README.md` |
| Verificação antes da demonstração | `scripts/preflight.sh` |
| Configuração por máquina | `resources/googol.properties` do frontend e `app/services/backend/resources/googol.properties` |
| Testes e resultados | `docs/specs/` |

| Máquina | Corre | Configuração |
| --- | --- | --- |
| #1 | Gateway, 1 Barrel, 1 Downloader, cliente RPC | `GATEWAYS` e `BARRELS` do backend com o IP da #1 e o da #2 |
| #2 | 1 Barrel, servidor Web, browser | `BARRELS` do backend igual ao da #1; `GATEWAYS` do frontend com o IP da #1 |

## Roteiro de demonstração

| # | Passo | Requisito | Esperado |
| --- | --- | --- | --- |
| 1 | Abrir as estatísticas | WebSockets | 2 Barrels `synced`, top vazio |
| 2 | Indexar um URL | Indexar URL | Confirmação |
| 3 | Esperar a recursão | Indexação recursiva | Tamanhos a subir sem *refresh* |
| 4 | Pesquisar duas palavras | Pesquisa | Só páginas com ambas |
| 5 | Ver a ordem | Ligações recebidas | Mais ligadas primeiro |
| 6 | Paginar | 10 em 10 | Páginas de 10 |
| 7 | "Páginas que ligam aqui" | Lista de ligações | Lista correta |
| 8 | Voltar às estatísticas | Top 10 e décimas de segundo | Pesquisas feitas, tempos por Barrel |
| 9 | "Indexar ficheiros do GitHub" | OAuth 2.0 e REST | 5 ficheiros enviados |
| 10 | Ver a análise | REST (IA) | Texto no ecrã |
| 11 | Parar um Barrel | *Failover* | A pesquisa continua; o Barrel aparece "Em baixo" |
| 12 | Cliente RPC (menu de texto) | Interoperabilidade | Mesmos dados que o browser |
| 13 | Telemóvel (se houver) | Extra | Funciona |

## Testes

| Id | Requisito | Passos | Esperado | Resultado |
| --- | --- | --- | --- | --- |
| A-DEF-01 | RF-DEF-03 | `preflight.sh` contra o servidor real, sem Gateway | 4 `OK`, a pesquisa `FAIL` (503), integrações `WARN`, `NOT READY` e saída 1; sem argumento, ajuda e saída 2 | pass |
| A-DEF-02 | RF-DEF-07 | `sh tests/run_all.sh` | `ALL TESTS PASSED` | pass |
| M-DEF-01 | RF-DEF-02 | Máquinas sem processos; seguir só os README; cronometrar | Tudo a correr em ≤ 15 min, sem editar código | — |
| M-DEF-02 | RF-DEF-01 | A #2 usa o IP da #1 para a Gateway; *firewalls* abertas | Os logs mostram ligações entre máquinas | — |
| M-DEF-03 | RF-DEF-01 | Indexar pelo browser (#2) | Os dois Barrels crescem, em tempo real | — |
| M-DEF-04 | RF-DEF-05 | Correr o roteiro todo | Zero erros no ecrã, na consola e nos logs | — |
| M-DEF-05 | RF-DEF-04 | Chaves do GitHub e da IA testadas no próprio dia; páginas de teste locais sem Internet | Se a IA falhar, o resto continua | — |
| M-DEF-06 | RF-DEF-03 | `preflight.sh` nas duas máquinas, com o sistema todo a correr | `READY` | — |

Os testes `E-*` (browser) correm com `scripts/e2e/`: `server.py` arranca um sistema pequeno e o servidor Web, e `run.py` percorre o roteiro num Chromium com Playwright (`pip install playwright`) e diz `PASS` ou `FAIL` por teste. Ficam por fazer à mão, com o sistema todo a funcionar: Barrel a parar no ecrã, reconexão, GitHub e IA com chaves reais, telemóvel e a auditoria (Lighthouse, axe).
