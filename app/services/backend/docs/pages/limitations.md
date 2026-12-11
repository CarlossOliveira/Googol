# Limitações conhecidas

- **Um Barrel em baixo pára a indexação dos Downloaders** até eles o expulsarem, ao fim de `MAX_RETRIES` falhas. É uma escolha deliberada: consistência antes de disponibilidade. Depois o PeerSync dá consistência eventual. As pesquisas continuam.
- Um Barrel atrasado só converge quando corre uma ronda do PeerSync: no arranque ou quando um Downloader o readmite (`Resync`). Um Barrel que ficou atrasado sem ser expulso (por exemplo, um Downloader morreu entre o commit num Barrel e no outro) é posto igual quando a Gateway o vê atrasado nas duas verificações seguidas e lhe chama `Resync`, no máximo uma vez por `CONSISTENCY_INTERVAL`. Até lá, as pesquisas e as ligações usam os Barrels sincronizados. Se nenhum está sincronizado, são recusadas com "sistema a recuperar" e o cliente repete sozinho.
- A fila de URLs tem um limite (`MAX_QUEUE`). Com a fila cheia perdem-se links e o crawl pode ficar incompleto.
- Os URLs aceites ficam num FIFO com teto (`MAX_SEEN`). A Gateway pergunta a um Barrel (`Known`) por um URL que esqueceu. Por isso só se descarrega outra vez um URL em trânsito (ainda sem commit) ou que falhou no download.
- A fila de URLs e os URLs aceites vivem só na memória da Gateway e perdem-se se ela reiniciar. Cada Gateway tem a sua fila.
- Se o Downloader morrer, perdem-se os URLs que os workers processam e as páginas por entregar no buffer da `Outbox`. Já saíram da fila e a Gateway já os marcou como aceites.
- Num Barrel, as escritas (`IndexPages`, `CommitPages`, PeerSync) correm uma de cada vez. As leituras têm ligações ZODB próprias e não esperam por elas.
- Uma pesquisa ordena todas as páginas encontradas, mesmo que só devolva uma página. A contagem de ligações recebidas percorre as árvores (O(n)).
- A Gateway tolera a primeira diferença entre Barrels (`CONSISTENCY_INTERVAL` s), por isso nesse tempo uma pesquisa ainda pode devolver resultados incompletos.
- Cada ronda do PeerSync pede 256 impressões digitais por vizinho e uma lista de URLs por grupo diferente. Num índice muito grande, uma caixa de saída por vizinho encurtaria o atraso.
- Um vizinho vivo que demora mais de `SYNC_PROBE_TIMEOUT` a responder a `Fingerprints` é saltado nessa ronda. O Barrel pode ficar pronto sem sincronizar com ele.
- O Downloader só indexa páginas `text/html` (`web.py`). Os ficheiros *raw* do GitHub são `text/plain` e são descartados, por isso a indexação de ficheiros do GitHub pelo frontend não chega ao índice.
- Só as primeiras 20 000 palavras de uma página são pesquisáveis.

---

<!-- navegação entre páginas -->
[← Anterior: Pontos de entrada](entry_points.md)
