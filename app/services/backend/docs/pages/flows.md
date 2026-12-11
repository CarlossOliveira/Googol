# Fluxos e algoritmos

Como cada parte do sistema funciona por dentro: a pesquisa, a fila de URLs, o reliable multicast, a sincronização
entre Barrels, a entrada e saída de Barrels e o failover.

## Pesquisa

As palavras de uma página e de uma pesquisa são separadas da mesma forma (letras, dígitos e `_`, em minúsculas). Uma pesquisa devolve as páginas que têm **todas** as palavras, em qualquer ordem e em qualquer sítio: `carlos OLIVEIRA` devolve páginas com `carlos` e `oliveira`, seguidas ou não. O índice invertido dá essas páginas pela interseção dos conjuntos de cada palavra (só contam as primeiras 20 000 palavras da página). Os resultados vêm ordenados pelo número de ligações recebidas de outras páginas, 10 por página.

Um pedido `Search` pode trazer várias páginas (`page_count`) ou todas a partir de uma (`all`), numa lista só e com um único RPC ao Barrel. A Gateway corta o pedido a `MAX_SEARCH_PAGES` páginas, para a resposta ficar longe dos 4 MB do gRPC.

O cliente pede `SEARCH_FETCH_PAGES` páginas de cada vez e guarda-as em memória. As setas só chamam a Gateway ao chegar a uma página que o cliente não tem.

## Fila de URLs e workers

- Os URLs pedidos pelos clientes (`IndexUrl`) e os links dos workers (`AddUrls`) vão para o fim da mesma fila. Só entram se a Gateway ainda não os conhece: nem no `Seen` (os últimos `MAX_SEEN` URLs aceites) nem num Barrel (`Known`).
- Sem Barrel utilizável, a Gateway aceita tudo, porque os Barrels ignoram um URL repetido.
- A fila entrega cada URL a um só worker.
- A fila tem um limite (`MAX_QUEUE`). Cheia, a Gateway descarta e esquece os links encontrados, por isso podem voltar mais tarde. O `IndexUrl` de um cliente responde `RESOURCE_EXHAUSTED`.
- `NextUrl` **bloqueia** na Gateway enquanto a fila está vazia (sem espera ativa) e responde `""` ao fim de `NEXT_URL_WAIT` segundos, para o worker voltar a pedir.
- Um worker nunca morre por causa de um URL: um link morto ou um erro é registado e o worker passa ao seguinte.

## Reliable multicast (todos os ACKs)

Cada página passa por dois passos, enviados pelo worker a **todos** os Barrels (os de `BARRELS`):

1. `IndexPages`: o Barrel guarda as páginas como **pendentes** (não pesquisáveis), numa só transação; a resposta é o ACK.
2. Só se **todos** responderam, `CommitPages`: as páginas passam a ser pesquisáveis em todos.

Os Barrels são chamados ao mesmo tempo em cada passo (a entrega demora o tempo do mais lento, não a soma) e cada chamada leva até `PUBLISH_BATCH` páginas (e `PUBLISH_BATCH_BYTES`), o que poupa idas à rede e escritas no disco.

Se faltar um ACK ou um commit, o estado é inconsistente e nada de novo fica pesquisável. A página fica no buffer da `Outbox`, partilhado pelos workers do Downloader. As threads `PUBLISHERS` tentam outra vez, com pausas crescentes (1 s, 2 s, 4 s… até 30 s) que todas respeitam.

Entretanto os workers continuam a descarregar para o buffer. Quando enche (`BUFFER_SIZE` por worker), deixam de pedir URLs e dormem até uma página sair. Com os Barrels saudáveis, o buffer deixa os workers descarregar enquanto os ACKs chegam.

Um lote que falha repete-se inteiro. Repetir é seguro, porque o URL identifica a página e os dois passos são idempotentes.

**Um Barrel em baixo pára a indexação dos Downloaders**, mas só durante algum tempo. As pesquisas continuam, sobre o que já tem commit.

- Ao fim de `MAX_RETRIES` falhas seguidas, o Downloader **expulsa** o Barrel e a indexação continua com os outros. Conta-se no máximo uma falha por `ROUND_GAP`, porque os workers falham juntos.
- A cada `PROBE_INTERVAL` segundos, o Downloader chama `Size` ao Barrel expulso. Quando ele responde, o Downloader chama-lhe `Resync` (que lhe pede uma ronda do PeerSync) e ele volta a receber páginas.
- Também podes tirar o endereço de `BARRELS` à mão, com o sistema a correr.
- As páginas que o Barrel perdeu chegam-lhe pelo PeerSync.

## Recuperação e sincronização entre Barrels (PeerSync)

Um Barrel novo, reposto de um ficheiro antigo ou expulso por um Downloader não tem as páginas que os outros têm. O PeerSync só serve para **reintegrar** um Barrel: não há rondas periódicas, porque o reliable multicast já põe cada página em todos. Uma ronda corre no arranque (repete-se de `SYNC_INTERVAL` em `SYNC_INTERVAL` segundos até completar) e quando um Downloader readmite o Barrel e chama `Resync`. A Gateway também lhe chama `Resync` quando vê o Barrel atrasado (duas verificações seguidas com impressões digitais diferentes), no máximo uma vez por `CONSISTENCY_INTERVAL`. Em cada ronda, o Barrel fala com cada um dos outros (todos os de `BARRELS`):

1. Os URLs confirmados dividem-se em 256 grupos (`hash64(url) % 256`, um hash de 64 bits igual em todas as máquinas, o `blake2b`). Cada grupo tem uma **impressão digital**, o XOR dos hashes dos seus URLs, guardada no ZODB na mesma transação do `commit`.
2. O Barrel pede as 256 impressões do vizinho (`Fingerprints`) e só nos grupos diferentes pede os URLs (`GroupUrls`). Filtra os que lhe faltam e pede essas páginas, 10 de cada vez (`GetPages`). Cada página entra com `Index.add`, que também promove uma página que ficou só pendente (ACK dado, `Commit` nunca recebido).
3. Como cada Barrel puxa dos outros o que lhe falta, todos convergem. O URL é a identidade da página e as páginas não mudam, por isso uma ronda pode ser repetida ou interrompida sem estragar nada. O que vem de outro Barrel é limpo como o que vem de um Downloader (URL seguro, texto sem caracteres de controlo, só links seguros).

O heartbeat de um Barrel só começa depois da primeira ronda completa (um vizinho que não responde conta como saltado até a ronda ser repetida; a primeira pergunta a cada vizinho, `Fingerprints`, só espera `SYNC_PROBE_TIMEOUT` segundos, por isso um vizinho em baixo atrasa pouco o primeiro heartbeat), por isso a Gateway não lhe manda pesquisas enquanto ele está a pôr-se em dia. Depois disso, se um Barrel vivo volta a ficar atrás dos outros (um que foi expulso e regressou, por exemplo), a Gateway **recusa as pesquisas e as ligações** com *"o sistema está a recuperar"* até os Barrels ficarem iguais (ver "Failover e heartbeats").

## Entrada e saída de Barrels

O `BARRELS` do `googol.properties` diz quem faz parte do sistema, e é relido em runtime:

- **Acrescentar** um endereço: as Gateways usam o Barrel a partir do primeiro heartbeat (que só sai depois de ele se sincronizar), os Downloaders passam a escrever nele e os outros Barrels passam a sincronizar com ele. Pode-se acrescentar o endereço antes ou depois de arrancar o processo.
- **Tirar** um endereço, com o Barrel ainda a correr: as Gateways deixam de lhe mandar pesquisas, os Downloaders deixam de lhe escrever, os outros Barrels deixam de sincronizar com ele, e o próprio Barrel **fica parado** (não envia heartbeats nem sincroniza). Se o listarem outra vez, tem de completar uma ronda de sync antes de voltar a ser usado.
- Um Barrel arrancado com um endereço que não está em `BARRELS` fica parado do mesmo modo.

O endereço compara-se como texto (`localhost:8001` e `127.0.0.1:8001` são diferentes): tem de ser igual ao que se passa a `src/barrel.py`. Se a lista `BARRELS` não se consegue ler, o Barrel não se desliga.

## Failover e heartbeats

- **Barrels:** a Gateway reparte as pesquisas pelos Barrels de `BARRELS` com heartbeat recente (**balanceamento de carga**): escolhe o que tem menos chamadas em curso e os empates vão ao de menor tempo médio de processamento de pesquisas, o que o próprio Barrel mediu e devolve na resposta (não o tempo de ida e volta, para um Barrel perto da Gateway não ser favorecido). Esse tempo começa a 0 para cada Barrel novo receber logo uma pesquisa. Um Barrel lento tem chamadas pendentes mais tempo, por isso recebe menos. Se falhar a ligação, retira o Barrel e repete o pedido no seguinte. Os Barrels enviam um *heartbeat* a todas as Gateways (chamam `RegisterBarrel`) a cada `HEARTBEAT_INTERVAL` segundos; sem heartbeat durante 3 intervalos deixam de ser usados, e um Barrel retirado ou reiniciado volta com o heartbeat seguinte.
- **Sistema a recuperar:** a cada `CONSISTENCY_INTERVAL` s a Gateway compara as impressões digitais (`Fingerprints`) dos Barrels vivos. Uma diferença isolada é ignorada (os Barrels diferem por milissegundos sempre que uma página é confirmada); se duas verificações seguidas os encontram diferentes, `Search` e `Inlinks` respondem `UNAVAILABLE "system recovering"` até ficarem iguais. O cliente tenta as outras Gateways e repete (`GATEWAY_ROUNDS` voltas) e, se continuar assim, mostra "O sistema está a recuperar". As estatísticas continuam a funcionar, para se ver a recuperação.
- **Gateways:** um worker que não consegue falar com uma Gateway espera 1 s e passa à seguinte das suas.
- **Reconexão:** todo o canal gRPC (Gateway, Barrel, Downloader e cliente) tenta religar a um processo em baixo a cada `RECONNECT_BACKOFF` segundos. Sem isso o gRPC espera cada vez mais entre tentativas (até 120 s), e um Barrel ou uma Gateway que já voltou continuava a falhar durante minutos, mesmo com o heartbeat a chegar. Cada tentativa de ligação também fica limitada a esse tempo, por isso não convém pôr menos de 1 s em redes lentas.
- **Gateway:** `Health()` devolve `{healthy, barrels, queued}`.
- **Threads da Gateway:** cada chamada recebida tem uma thread nova, que termina quando a chamada acaba: respondida, ou porque quem chamou se desligou (um `NextUrl` à espera repara nisso em até 1 s). Nenhuma thread fica parada entre chamadas. No máximo `GATEWAY_MAX_THREADS` ao mesmo tempo; acima disso a chamada é recusada logo (`RESOURCE_EXHAUSTED`) e o cliente ou o worker passa à Gateway seguinte. Cada worker à espera de um URL ocupa uma thread, por isso o limite deve ficar bem acima do número de workers.
- **Cliente:** se uma Gateway não responde (ou não tem Barrels), passa à seguinte das suas; ao fim de `GATEWAY_ROUNDS` voltas, com pausas exponenciais (1 s, 2 s, 4 s… até `GATEWAY_PAUSE_MAX`), mostra o erro e volta ao menu. **Ctrl+C** no menu sai do cliente; dentro de uma opção (incluindo as estatísticas) volta ao menu.

---

<!-- navegação entre páginas -->
[← Anterior: Visão geral](overview.md) · [Seguinte: Configuração →](configuration.md)
