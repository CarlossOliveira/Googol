# Configuração (`app/services/backend/resources/googol.properties`)

O ficheiro é local e não vai para o git. O modelo é `googol.properties.example`, na mesma pasta; o `setup.sh` copia-o se o ficheiro faltar.

Um valor pode usar variáveis de ambiente: `${NOME}` é a variável, `${NOME:-omissão}` é a variável ou o valor por omissão se não existir ou estiver vazia, e `$$` é um `$` literal. Uma variável que não existe e não tem valor por omissão pára o arranque e diz o nome (útil para segredos: `GITHUB_CLIENT_SECRET=${GITHUB_CLIENT_SECRET}`).

Cada ponto de entrada aceita `--config FICHEIRO` para usar outro ficheiro (ver `installation`). Cada serviço tem o seu `googol.properties` (o do backend aqui; o do servidor Web em `app/services/frontend/resources/`). Um ficheiro pode importar outros com `include=<caminho>` (relativo ao ficheiro; pode haver vários, lidos por ordem): as linhas depois do `include` sobrepõem o que ele deu, e uma mudança em qualquer ficheiro da cadeia conta sem reiniciar. Serve para separar a configuração em vários ficheiros.

O modelo traz valores que funcionam numa só máquina (`localhost`). Noutras máquinas, muda `GATEWAYS` e `BARRELS`. O formato é `chave=valor`, com comentários `#` ou `!`.

O sistema relê o ficheiro enquanto corre, por isso acrescentar, tirar ou mudar uma instância de sítio conta sem reiniciar nada. As definições dos limites e da recuperação são lidas quando cada processo arranca.

Cada instância arranca com a sua localização na rede, `host:port` (ver [Instalação e execução](installation.md)). A configuração lista as Gateways e os Barrels, e cada instância usa todas as do tipo com que fala:

```properties
# Instâncias: todas as Gateways e todos os Barrels
GATEWAYS=localhost:9090,localhost:9091
BARRELS=localhost:9101,localhost:9102,localhost:9105
```

| Quem        | Usa                                                                              |
| ----------- | -------------------------------------------------------------------------------- |
| Downloader  | Todas as Gateways (de onde tira URLs) e todos os Barrels (onde escreve, com ACK de todos) |
| Gateway     | Todos os Barrels onde pesquisa que lhe enviem heartbeats                         |
| Barrel      | Todas as Gateways (para onde envia heartbeats) e todos os outros Barrels (PeerSync) |
| Cliente     | Todas as Gateways                                                                |

| Definição             | Significado                                                                                                                                  | Exemplo  |
| ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- | -------- |
| `BARREL_DATA`         | Pasta (dentro de `app/services/backend/`) com um ficheiro de índice por Barrel                                                                         | `data` |
| `LOG_DIR`             | Pasta (dentro de `app/services/backend/`) com um ficheiro de logs JSON (uma linha por evento) por processo: `<tipo>-<host>-<porta>.jsonl`                | `data/logs` |
| `LOG_MAX_BYTES`       | Bytes de um ficheiro de logs antes de ser rodado                                                                                             | `10000000` |
| `LOG_BACKUPS`         | Ficheiros de logs rodados que se guardam ao lado do atual                                                                                    | `3`    |
| `WORKERS`             | Threads worker por processo Downloader                                                                                                       | `8`    |
| `BUFFER_SIZE`         | Páginas por worker que o Downloader guarda no buffer da `Outbox` (partilhado: `BUFFER_SIZE` × `WORKERS`) à espera de entrega; cheio, os workers deixam de pedir URLs | `20`   |
| `PUBLISHERS`          | Threads Publisher por Downloader que entregam as páginas da Outbox aos Barrels (a espera pelos ACKs não pára o crawl)                              | `4`    |
| `GATEWAY_MAX_THREADS` | Máximo de chamadas que uma Gateway atende ao mesmo tempo (uma thread cada); acima disso recusa e o cliente/worker passa à Gateway seguinte | `200`  |
| `MAX_QUEUE`           | Máximo de URLs à espera na fila de uma Gateway (limite rígido de memória); cheia, os links encontrados são descartados e o `IndexUrl` responde `RESOURCE_EXHAUSTED` | `1000000` |
| `NEXT_URL_WAIT`       | Segundos que a Gateway segura um pedido de URL com a fila vazia                                                                              | `10`   |
| `HEARTBEAT_INTERVAL`  | Segundos entre heartbeats dos Barrels; 3 em falta = morto                                                                                    | `5`    |
| `BARREL_TIMEOUT`      | Segundos até uma chamada gRPC a um Barrel ou Gateway contar como falhada                                                                    | `5`    |
| `FETCH_TIMEOUT`       | Segundos até um servidor Web que não responde contar como link morto                                                                       | `10`   |
| `FETCH_DEADLINE`      | Segundos que um descarregamento inteiro (corpo incluído) pode demorar; passado o prazo a página é link morto (o `FETCH_TIMEOUT` só limita cada espera por dados) | `60` |

Limites e pausas, lidos no arranque de cada processo. No código ficam só os valores que são o formato dos dados ou do protocolo, como os 256 grupos do PeerSync:

| Definição              | Quem                | Significado                                                                                                              | Exemplo |
| ---------------------- | ------------------- | ------------------------------------------------------------------------------------------------------------------------ | ------- |
| `PAGE_SIZE`          | Gateway, cliente    | Resultados por página de uma pesquisa (a Gateway e o cliente têm de usar o mesmo valor)                                  | `10`  |
| `MAX_SEARCH_PAGES`   | Gateway             | Mais páginas que um `Search` devolve de uma vez (um pedido de mais páginas, ou de `all`, é cortado a este valor)         | `50`  |
| `MAX_SEARCH_PAGE`    | Gateway             | Maior primeira página (a contar de 0) que uma `Search` pode pedir; acima dela a resposta é vazia, como para uma página depois da última | `100000` |
| `MAX_SEEN`           | Gateway             | URLs que a Gateway se lembra de ter aceitado (FIFO: esquece os mais antigos). Um URL esquecido que volta é perguntado a um Barrel | `1000000` |
| `KNOWN_BATCH`        | Gateway, Barrel     | Mais URLs numa chamada `Known` da Gateway a um Barrel (o Barrel recusa mais com `INVALID_ARGUMENT`)                      | `500` |
| `SEARCH_FETCH_PAGES` | cliente             | Páginas que o cliente pede em cada chamada `Search` e guarda em memória (as setas só chamam a Gateway ao passar do que tem) | `5`   |
| `MAX_QUERY_LENGTH`   | Gateway             | Maior pesquisa aceite, em caracteres (uma maior é recusada com `INVALID_ARGUMENT`)                                       | `200` |
| `MAX_URL_LENGTH`     | Gateway, Downloader, Barrel | Maior URL aceite, em caracteres (todos os processos têm de usar o mesmo valor)                                   | `2048` |
| `DISCONNECT_CHECK`   | Gateway             | Segundos entre as verificações de que o worker (`NextUrl`) ou o cliente (`WatchStats`) ainda está ligado                | `1`   |
| `BARREL_WAIT_MAX`    | Downloader          | Maior pausa, em segundos, entre tentativas de entrega enquanto um Barrel não responde                                  | `30`  |
| `GATEWAY_RETRY`      | Downloader          | Segundos que um worker espera depois de uma Gateway não responder (ou de um erro inesperado)                            | `1`   |
| `MAX_WORDS`          | Downloader          | Palavras de uma página que se guardam (e onde uma pesquisa as encontra); mantém a página abaixo dos 4 MB do gRPC      | `20000` |
| `FETCH_RETRY_PAUSES` | Downloader          | Pausas, em segundos, entre as tentativas de um download com erro temporário do servidor (502/503/504); vazio = sem repetições | `1,2` |
| `MAX_TITLE`          | Downloader          | Caracteres do título de uma página que se guardam                                                                        | `200` |
| `MAX_SNIPPET`        | Downloader          | Caracteres da citação (snippet) de uma página que se guardam                                                             | `200` |
| `MAX_TEXT`           | Barrel              | Caracteres de título e de snippet que um Barrel guarda, venha a página de um Downloader ou de outro Barrel              | `300` |
| `FETCH_RETRY_CODES`  | Downloader          | Códigos de erro HTTP tratados como temporários (repetidos segundo `FETCH_RETRY_PAUSES`); os outros são link morto         | `502,503,504` |
| `USER_AGENT`         | Downloader          | `User-Agent` enviado aos servidores Web (e o que as regras do `robots.txt` são lidas para)                               | `Mozilla/5.0 (...)` |
| `ROBOTS_TTL`         | Gateway             | Segundos que a Gateway guarda o `robots.txt` de um site (publicado pelos Downloaders); passado o prazo, um worker descarrega-o e publica-o outra vez | `3600` |
| `ROBOTS_MAX_SITES`   | Gateway             | Máximo de sites cujo `robots.txt` a Gateway guarda; ao passar, sai o publicado há mais tempo (ninguém consegue encher a memória publicando sites) | `10000` |
| `ROBOTS_LOCAL_TTL`   | Downloader          | Segundos que o Downloader (todos os seus workers partilham a cache) guarda as regras do `robots.txt` de um site antes de voltar a perguntar à Gateway (menor que `ROBOTS_TTL`) | `300` |
| `CONSISTENCY_INTERVAL` | Gateway           | Segundos entre duas verificações de que os Barrels vivos têm as mesmas páginas; duas seguidas com diferenças tiram o Barrel atrasado das pesquisas (só se nenhum está sincronizado é que `Search` e `Inlinks` são recusados com "sistema a recuperar"); 0 = verifica em cada pedido | `2` |
| `SEARCH_STATS_TOP`   | Barrel              | Quantas das pesquisas mais comuns um Barrel devolve em `SearchStats` (a Gateway soma as de todos e mostra as 10 primeiras) | `100` |
| `SEARCH_STATS_FLUSH` | Barrel              | Segundos entre as gravações das estatísticas de pesquisa no ficheiro do Barrel (também gravam ao parar com Ctrl+C; só escreve se mudaram) | `10`  |
| `PUBLISH_BATCH`      | Downloader          | Máximo de páginas por chamada de entrega aos Barrels (`IndexPages`/`CommitPages`)                                         | `10` |
| `PUBLISH_BATCH_BYTES` | Downloader         | Máximo de bytes de páginas (aproximado) por chamada de entrega; abaixo dos 4 MB do gRPC. Uma página maior vai sozinha       | `2000000` |
| `CALL_TIMEOUT`       | Cliente             | Segundos por chamada de um cliente a uma Gateway (uma pesquisa pode tentar vários Barrels)                              | `30`  |
| `GATEWAY_ROUNDS`     | Cliente             | Vezes que o cliente tenta todas as suas Gateways antes de mostrar o erro (pausas exponenciais: 1 s, 2 s, 4 s…)         | `5`   |
| `GATEWAY_PAUSE_MAX`  | Cliente             | Maior pausa, em segundos, entre duas voltas do cliente às suas Gateways                                                | `10`  |
| `ESCAPE_WAIT`        | Cliente             | Segundos que o cliente espera depois de um ESC pelo resto de uma seta; se não vier nada, foi a tecla Esc (aumentar em ssh lento) | `0.05` |

Definições da recuperação de Barrels, lidas no arranque de cada processo:

| Definição          | Significado                                                                                                                  | Exemplo |
| ------------------ | ---------------------------------------------------------------------------------------------------------------------------- | ------- |
| `SYNC_INTERVAL`  | Segundos até repetir uma ronda do PeerSync que não completou (arranque ou `Resync`) e entre verificações de pertença a `BARRELS`. Não há rondas periódicas                         | `30`  |
| `SYNC_BATCH`     | Páginas que um Barrel pede a outro de cada vez (e que responde de cada vez); todos os Barrels têm de usar o mesmo valor    | `10`  |
| `SYNC_PROBE_TIMEOUT` | Segundos que um Barrel espera pela primeira pergunta de uma ronda (`Fingerprints`): um vizinho em baixo custa isto, não o `BARREL_TIMEOUT` | `2`   |
| `RECONNECT_BACKOFF` | Segundos entre tentativas de religar a um processo em baixo (todos os tipos). Sem isto o gRPC espera cada vez mais, até 120 s | `1`   |
| `MIN_BARRELS`    | Mínimo de Barrels no conjunto. Menos listados em `BARRELS`, ou menos não expulsos, e o Downloader não entrega: guarda as páginas e repete. Um Barrel que falha só é expulso se ficarem pelo menos `MIN_BARRELS` (com 2 de 2, se um cai, a indexação pára e espera por ele). Relido a cada entrega | `2`   |
| `MAX_RETRIES`    | Falhas seguidas (no máximo uma contada por `ROUND_GAP`) ao fim das quais um Downloader expulsa um Barrel                    | `5`   |
| `ROUND_GAP`      | Segundos: falhas de um Barrel mais juntas do que isto contam como uma (os workers de um Downloader falham juntos)           | `1`   |
| `PROBE_INTERVAL` | Segundos entre as sondagens com que um Downloader vê se um Barrel expulso já voltou                                         | `30`  |

---

<!-- navegação entre páginas -->
[← Anterior: Fluxos e algoritmos](flows.md) · [Seguinte: Contrato gRPC →](contract.md)
