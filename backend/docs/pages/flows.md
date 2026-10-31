# Fluxos e algoritmos

Como cada parte do sistema funciona por dentro: a pesquisa, a fila de URLs, o reliable multicast, a sincronização
entre Barrels, a entrada e saída de Barrels, o failover e, no fim, a ordem dos pedidos gRPC em cada fluxo.

## Pesquisa

As palavras de uma página e de uma pesquisa são separadas da mesma forma (letras, dígitos e `_`, em minúsculas). Uma pesquisa devolve as páginas que têm **todas** as palavras, em qualquer ordem e em qualquer sítio: `carlos OLIVEIRA` devolve páginas com `carlos` e `oliveira`, seguidas ou não. O índice invertido dá essas páginas pela interseção dos conjuntos de cada palavra (só contam as primeiras 20 000 palavras da página). Os resultados vêm ordenados pelo número de ligações recebidas de outras páginas, 10 por página.

Para haver menos chamadas, um pedido `Search` pode trazer várias páginas de uma vez (`page_count`) ou todas a partir de uma (`all`), numa lista só e com um único RPC ao Barrel; a Gateway corta o pedido a `MAX_SEARCH_PAGES` páginas, para a resposta ficar longe dos 4 MB do gRPC. O cliente pede `SEARCH_FETCH_PAGES` páginas de cada vez e guarda-as em memória: as setas só voltam a chamar a Gateway quando chegam a uma página que não tem.

## Fila de URLs e workers

- Os URLs pedidos pelos clientes (`IndexUrl`) e os links encontrados pelos workers (`AddUrls`) vão para o fim da mesma fila, se a Gateway ainda não os conhece: nem no `Seen` (os últimos `MAX_SEEN` URLs aceites; o mais antigo é esquecido quando enche) nem num Barrel (`Known`: um URL esquecido que já está indexado não volta à fila). Sem Barrel utilizável aceita-se tudo, porque um URL repetido é ignorado pelos Barrels. A fila entrega cada URL a um só worker. Tem um limite (`MAX_QUEUE`): cheia, os links encontrados são descartados (e esquecidos, por isso podem voltar a ser aceites mais tarde) e o `IndexUrl` de um cliente responde `RESOURCE_EXHAUSTED`.
- `NextUrl` **bloqueia** na Gateway enquanto a fila está vazia (sem espera ativa) e responde `""` ao fim de `NEXT_URL_WAIT` segundos, para o worker voltar a pedir.
- Um worker nunca morre por causa de um URL: um link morto ou um erro é registado e o worker passa ao seguinte.

## Reliable multicast (todos os ACKs)

Cada página passa por dois passos, enviados pelo worker a **todos** os Barrels (os de `BARRELS`):

1. `IndexPages`: o Barrel guarda as páginas como **pendentes** (não pesquisáveis), numa só transação; a resposta é o ACK.
2. Só se **todos** responderam, `CommitPages`: as páginas passam a ser pesquisáveis em todos.

Os Barrels são chamados ao mesmo tempo em cada passo (a entrega demora o tempo do mais lento, não a soma) e cada chamada leva até `PUBLISH_BATCH` páginas (e `PUBLISH_BATCH_BYTES`), o que poupa idas à rede e escritas no disco.

Se faltar um ACK (ou um commit), o estado é inconsistente e nada de novo fica pesquisável. A página fica no buffer da `Outbox` (partilhado pelos workers do Downloader) e as suas threads `PUBLISHERS` tentam outra vez, com pausas crescentes (1 s, 2 s, 4 s… até 30 s) que todas respeitam. Entretanto os workers continuam a descarregar para o buffer; quando enche (`BUFFER_SIZE` por worker), deixam de pedir URLs e dormem até uma página sair. Com os Barrels saudáveis o buffer também deixa os workers descarregar enquanto os ACKs chegam. Um lote que falha repete-se inteiro. Os dois passos podem ser repetidos sem efeito (uma página é identificada pelo seu URL), por isso tentar de novo é sempre seguro.

**Um Barrel em baixo pára a indexação dos Downloaders** (as pesquisas continuam, sobre o que já tem commit), mas só durante algum tempo: ao fim de `MAX_RETRIES` falhas seguidas (no máximo uma contada por `ROUND_GAP`, para os workers que falham juntos contarem como uma) o Downloader **expulsa** o Barrel e a indexação continua com os restantes. A cada `PROBE_INTERVAL` segundos pergunta-lhe o tamanho (`Size`) e, quando responde, o Barrel volta a receber páginas. Também se pode tirar o endereço de `BARRELS` à mão, com o sistema a correr. As páginas que o Barrel perdeu entretanto chegam-lhe pelo PeerSync.

## Recuperação e sincronização entre Barrels (PeerSync)

Um Barrel novo, reposto de um ficheiro antigo ou expulso por um Downloader não tem as páginas que os outros têm. Por isso cada Barrel faz, no arranque e a cada `SYNC_INTERVAL` segundos, uma ronda com cada um dos outros Barrels (todos os de `BARRELS`):

1. Os URLs confirmados dividem-se em 256 grupos (`hash64(url) % 256`, um hash de 64 bits igual em todas as máquinas, o `blake2b`). Cada grupo tem uma **impressão digital**, o XOR dos hashes dos seus URLs, guardada no ZODB na mesma transação do `commit`.
2. O Barrel pede as 256 impressões do vizinho (`Fingerprints`) e só nos grupos diferentes pede os URLs (`GroupUrls`). Filtra os que lhe faltam e pede essas páginas, 10 de cada vez (`GetPages`). Cada página entra com `Index.add`, que também promove uma página que ficou só pendente (ACK dado, `Commit` nunca recebido).
3. Como cada Barrel puxa dos outros o que lhe falta, todos convergem. O URL é a identidade da página e as páginas não mudam, por isso uma ronda pode ser repetida ou interrompida sem estragar nada. O que vem de outro Barrel é limpo como o que vem de um Downloader (URL seguro, texto sem caracteres de controlo, só links seguros).

O heartbeat de um Barrel só começa depois da primeira ronda completa (um vizinho que não responde conta como saltado até à ronda seguinte; a primeira pergunta a cada vizinho, `Fingerprints`, só espera `SYNC_PROBE_TIMEOUT` segundos, por isso um vizinho em baixo atrasa pouco o primeiro heartbeat), por isso a Gateway não lhe manda pesquisas enquanto ele está a pôr-se em dia. Depois disso, se um Barrel vivo volta a ficar atrás dos outros (um que foi expulso e regressou, por exemplo), a Gateway **recusa as pesquisas e as ligações** com *"o sistema está a recuperar"* até os Barrels ficarem iguais (ver "Failover e heartbeats").

## Entrada e saída de Barrels

O `BARRELS` do `googol.properties` diz quem faz parte do sistema, e é relido em runtime:

- **Acrescentar** um endereço: as Gateways usam o Barrel a partir do primeiro heartbeat (que só sai depois de ele se sincronizar), os Downloaders passam a escrever nele e os outros Barrels passam a sincronizar com ele. Pode-se acrescentar o endereço antes ou depois de arrancar o processo.
- **Tirar** um endereço, com o Barrel ainda a correr: as Gateways deixam de lhe mandar pesquisas, os Downloaders deixam de lhe escrever, os outros Barrels deixam de sincronizar com ele, e o próprio Barrel **fica parado** (não envia heartbeats nem sincroniza). Se o listarem outra vez, tem de completar uma ronda de sync antes de voltar a ser usado.
- Um Barrel arrancado com um endereço que não está em `BARRELS` fica parado do mesmo modo.

O endereço compara-se como texto (`localhost:8001` e `127.0.0.1:8001` são diferentes): tem de ser igual ao que se passa a `src/barrel.py`. Se a lista `BARRELS` não se consegue ler, o Barrel não se desliga.

## Failover e heartbeats

- **Barrels:** a Gateway reparte as pesquisas pelos Barrels de `BARRELS` com heartbeat recente (**balanceamento de carga**): escolhe o que tem menos chamadas em curso e os empates vão ao de menor tempo médio de resposta, que começa a 0 para cada Barrel novo receber logo uma pesquisa (um Barrel lento tem chamadas pendentes mais tempo, por isso recebe menos). Se falhar a ligação, retira o Barrel e repete o pedido no seguinte. Os Barrels enviam um *heartbeat* a todas as Gateways (chamam `RegisterBarrel`) a cada `HEARTBEAT_INTERVAL` segundos; sem heartbeat durante 3 intervalos deixam de ser usados, e um Barrel retirado ou reiniciado volta com o heartbeat seguinte.
- **Sistema a recuperar:** a cada `CONSISTENCY_INTERVAL` s a Gateway compara as impressões digitais (`Fingerprints`) dos Barrels vivos. Uma diferença isolada é ignorada (os Barrels diferem por milissegundos sempre que uma página é confirmada); se duas verificações seguidas os encontram diferentes, `Search` e `Inlinks` respondem `UNAVAILABLE "system recovering"` até ficarem iguais. O cliente tenta as outras Gateways e repete (`GATEWAY_ROUNDS` voltas) e, se continuar assim, mostra "O sistema está a recuperar". As estatísticas continuam a funcionar, para se ver a recuperação.
- **Gateways:** um worker que não consegue falar com uma Gateway espera 1 s e passa à seguinte das suas.
- **Reconexão:** todo o canal gRPC (Gateway, Barrel, Downloader e cliente) tenta religar a um processo em baixo a cada `RECONNECT_BACKOFF` segundos. Sem isso o gRPC espera cada vez mais entre tentativas (até 120 s), e um Barrel ou uma Gateway que já voltou continuava a falhar durante minutos, mesmo com o heartbeat a chegar. Cada tentativa de ligação também fica limitada a esse tempo, por isso não convém pôr menos de 1 s em redes lentas.
- **Gateway:** `Health()` devolve `{healthy, barrels, queued}`.
- **Threads da Gateway:** cada chamada recebida tem uma thread nova, que termina quando a chamada acaba: respondida, ou porque quem chamou se desligou (um `NextUrl` à espera repara nisso em até 1 s). Nenhuma thread fica parada entre chamadas. No máximo `GATEWAY_MAX_THREADS` ao mesmo tempo; acima disso a chamada é recusada logo (`RESOURCE_EXHAUSTED`) e o cliente ou o worker passa à Gateway seguinte. Cada worker à espera de um URL ocupa uma thread, por isso o limite deve ficar bem acima do número de workers.
- **Cliente:** se uma Gateway não responde (ou não tem Barrels), passa à seguinte das suas; ao fim de `GATEWAY_ROUNDS` voltas, com pausas exponenciais (1 s, 2 s, 4 s… até `GATEWAY_PAUSE_MAX`), mostra o erro e volta ao menu. **Ctrl+C** no menu sai do cliente; dentro de uma opção (incluindo as estatísticas) volta ao menu.

## Timelines dos pedidos

A ordem dos pedidos gRPC nos três fluxos mais complexos. O tempo corre de cima para baixo; `par` são chamadas ao mesmo tempo.

### Reliable multicast (um lote de páginas)

O worker entrega a página à `Outbox` e volta logo a descarregar; é uma thread de entrega (`PUBLISHERS`) que fala com os Barrels. As páginas só saem do buffer, e o `Indexed` só é dito, depois do commit em **todos**.

```mermaid
sequenceDiagram
    autonumber
    participant W as Worker
    participant G as Gateway
    participant O as Outbox (thread de entrega)
    participant B1 as Barrel 1
    participant B2 as Barrel 2

    W->>G: NextUrl (bloqueia até haver URL)
    G-->>W: url
    W->>W: robots.txt, fetch, parse
    W->>G: AddUrls (links da página)
    W->>O: submit(página, callback)
    Note over W,O: o worker volta a pedir URLs sem esperar pelos ACKs

    O->>O: tira até PUBLISH_BATCH páginas do buffer
    par passo 1 (a todos os Barrels de BARRELS, menos os expulsos)
        O->>B1: IndexPages (guarda como pendentes)
        B1-->>O: ACK
    and
        O->>B2: IndexPages (guarda como pendentes)
        B2-->>O: ACK
    end
    Note over O,B2: só com o ACK de todos se passa ao commit
    par passo 2
        O->>B1: CommitPages (passam a pesquisáveis)
        B1-->>O: OK
    and
        O->>B2: CommitPages (passam a pesquisáveis)
        B2-->>O: OK
    end
    O->>O: tira as páginas do buffer, acorda os workers
    O->>G: Indexed(url) (acorda os WatchStats da Gateway)

    rect rgb(255, 235, 235)
    Note over O,B2: se um Barrel não dá ACK ou commit
    O->>B2: IndexPages (sem resposta ou erro)
    O->>O: Backoff 1 s, 2 s, 4 s... até BARREL_WAIT_MAX
    O->>B1: IndexPages (o lote inteiro repete-se, é idempotente)
    O->>B2: IndexPages
    Note over O,B2: MAX_RETRIES falhas seguidas expulsam o Barrel, PROBE_INTERVAL depois a Outbox pergunta Size e readmite-o
    end
```

### PeerSync (um Barrel a pôr-se em dia)

Corre no arranque e a cada `SYNC_INTERVAL` s, contra cada um dos outros Barrels. O primeiro heartbeat só sai depois da primeira ronda completa.

```mermaid
sequenceDiagram
    autonumber
    participant N as Barrel novo ou atrasado
    participant P as Barrel vizinho
    participant G as Gateway

    Note over N: _sync_step, só se o seu endereço está em BARRELS
    N->>P: Fingerprints
    P-->>N: 256 impressões digitais (XOR dos hash64 de cada grupo)
    N->>N: compara com as suas, 256 grupos

    loop só nos grupos diferentes
        N->>P: GroupUrls(grupo)
        P-->>N: URLs confirmados do grupo
        N->>N: missing(urls), is_safe_url
        loop lotes de SYNC_BATCH (10) páginas
            N->>P: GetPages(urls)
            P-->>N: páginas
            N->>N: clean_page, Index.add (uma transação por página)
        end
    end

    Note over N: um vizinho que não responde em SYNC_PROBE_TIMEOUT é saltado até à ronda seguinte
    N->>N: primeira ronda completa, ready
    N->>G: RegisterBarrel (heartbeat logo a seguir)
    Note over N,G: daí em diante, um heartbeat a cada HEARTBEAT_INTERVAL
    Note over N: dorme SYNC_INTERVAL e repete a ronda
```

### Estatísticas em tempo real (`WatchStats`)

O stream ocupa uma thread da Gateway enquanto o cliente ouve. Só se envia uma mensagem quando as estatísticas mudam.

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente
    participant G as Gateway
    participant B1 as Barrel 1
    participant B2 as Barrel 2
    participant X as Pesquisa ou Indexed (esta Gateway)

    C->>G: WatchStats (stream, sem prazo)
    par estado atual
        G->>B1: Size, SearchStats
        B1-->>G: tamanho, pesquisas e tempos
    and
        G->>B2: Size, SearchStats
        B2-->>G: tamanho, pesquisas e tempos
    end
    G-->>C: mensagem 1 (soma dos Barrels)

    loop enquanto o cliente está ligado (is_active)
        G->>G: espera na Condition até DISCONNECT_CHECK (1 s)
        opt uma pesquisa ou um Indexed desta Gateway
            X->>G: _bump (version + notify_all, acorda logo)
        end
        G->>G: pausa até passarem STATS_INTERVAL s desde a última
        par pergunta aos Barrels (reaproveita respostas com menos de STATS_INTERVAL s)
            G->>B1: Size, SearchStats
            B1-->>G: resposta
        and
            G->>B2: Size, SearchStats
            B2-->>G: resposta
        end
        alt diferente da última mensagem
            G-->>C: nova mensagem
        else igual
            Note over G,C: nada é enviado
        end
    end

    rect rgb(255, 235, 235)
    Note over C,G: se a Gateway morre a meio
    G--xC: UNAVAILABLE
    C->>C: GatewayClient.watch passa à Gateway seguinte
    C->>G: WatchStats (outra Gateway, primeira mensagem é o estado completo)
    end
    C->>G: Ctrl+C, call.cancel() (a thread da Gateway termina em até 1 s)
```
