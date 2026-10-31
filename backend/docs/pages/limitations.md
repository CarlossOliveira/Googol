# Limitações conhecidas

- **Um Barrel em baixo pára a indexação dos Downloaders** até ser expulso por eles, ao fim de `MAX_RETRIES` falhas (escolha deliberada: consistência antes de disponibilidade durante esse tempo; depois, consistência eventual com o PeerSync). As pesquisas continuam. Um Barrel atrasado só converge na ronda seguinte (até `SYNC_INTERVAL` s); até lá as pesquisas e as ligações são recusadas com "sistema a recuperar" (o cliente repete sozinho e explica o que se passa), em vez de devolverem resultados incompletos. Um Barrel em baixo não conta como atrasado: as pesquisas continuam com os outros.
- A fila de URLs tem um limite (`MAX_QUEUE`): com ela cheia perdem-se links, por isso o crawl pode ficar incompleto. Os URLs já aceites ficam num FIFO com teto (`MAX_SEEN`): um que a Gateway esqueceu e volta é perguntado a um Barrel (`Known`), por isso só um URL ainda sem commit (em trânsito) ou que falhou no descarregamento pode ser descarregado outra vez.
- A fila de URLs e os URLs já aceites vivem só na memória da Gateway: perdem-se se ela reiniciar. Com várias Gateways, cada uma tem a sua fila.
- Os URLs que um worker está a processar, e as páginas no buffer da `Outbox` ainda não entregues, perdem-se se o processo Downloader morrer (já saíram da fila e já estão marcados como aceites).
- Num Barrel, as escritas (`IndexPages`, `CommitPages`, PeerSync) correm uma de cada vez, mas as leituras (pesquisas, `Size`, PeerSync) têm ligações ZODB próprias e não esperam por elas. Uma pesquisa continua a ordenar todas as páginas encontradas (só devolve a página pedida), e `Size` e a contagem de ligações recebidas percorrem as árvores (O(n)).
- Uma Gateway pode mandar uma pesquisa a um Barrel que ainda não convergiu (entre duas rondas do PeerSync). Só um Barrel que nunca completou a primeira ronda é poupado, porque ainda não envia heartbeats.
- O PeerSync tem um custo de O(256) impressões por vizinho em cada ronda, e uma lista de URLs por grupo diferente; para um índice muito grande, uma caixa de saída por Barrel vizinho encurtaria o atraso.
- Um vizinho vivo mas que demora mais de `SYNC_PROBE_TIMEOUT` a responder a `Fingerprints` (por exemplo, sobrecarregado) é saltado nessa ronda: o Barrel pode ficar pronto sem ter sincronizado com ele, e a Gateway recusa as pesquisas ("sistema a recuperar") até à ronda seguinte.
- Só as primeiras 20 000 palavras de uma página são pesquisáveis.

---

<!-- navegação entre páginas -->
[← Anterior: Pontos de entrada](entry_points.md) · [Índice](index.md)
