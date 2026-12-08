# Limitações conhecidas

- **Os ficheiros do GitHub entram como a página do GitHub, não como código.** O servidor envia à Gateway o `html_url` de cada ficheiro, que é HTML, porque o Downloader do backend só indexa `text/html`. O que se indexa é o texto dessa página (a interface do GitHub, a rodear o ficheiro), e não só o conteúdo do ficheiro, e parte dele pode vir de *scripts* que o Downloader ignora.
- **As sessões vivem em memória.** Um reinício do servidor Web termina todas (o utilizador volta a iniciar sessão no GitHub). Com dois servidores Web, o mesmo browser tem de falar sempre com o mesmo (*sticky sessions*).
- **A pesquisa não conta o total.** O Barrel não devolve quantos resultados há, por isso não há número de páginas: só se sabe se existe a seguinte, por pedir duas páginas à Gateway de cada vez.
- **A paginação é limitada** por `MAX_PAGE`: uma página acima disso é recusada antes de chegar a uma Gateway.
- **O tempo de resposta das estatísticas** é o que cada Barrel mediu a servir as pesquisas, e não o que a Gateway mediu a chamá-lo (decisão do backend). O enunciado fala em "medido pela Gateway".
- **Só há um stream de estatísticas por servidor Web.** Se nenhuma Gateway responde, todos os browsers veem "indisponível" até o hub conseguir seguir uma (`STATS_RETRY`). Mais de `WS_MAX_CLIENTS` browsers recebem "tente mais tarde".
- **A análise por IA depende de um serviço externo**: sem chave, sem rede ou com o limite de pedidos atingido, a pesquisa continua e só o bloco da análise mostra o erro. O texto das páginas vai à IA, que pode ser enganada por conteúdo malicioso; o *prompt* avisa-a, mas não é uma garantia.
- **A resposta de uma chamada REST é lida até 1 MiB** (`RestClient`), e o servidor não segue redireccionamentos, para um `Authorization` nunca ir parar a outro servidor.
- **Os testes no browser** cobrem o roteiro principal (`tests/e2e/`). O telemóvel, o GitHub e a IA com chaves reais ficam por testar à mão.
- **O servidor Web não é um Downloader nem uma Gateway**: não indexa nem guarda nada. Sem Gateways, só responde às páginas e a `/healthz`.

---

<!-- navegação entre páginas -->
[← Anterior: Pontos de entrada](entry_points.md)
