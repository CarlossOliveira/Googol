# Política de segurança

O Googol não tem versões publicadas: só o ramo `main` recebe correções.

## Como reportar uma vulnerabilidade

1. Abre o separador **Security** do repositório no GitHub.
2. Escolhe **Report a vulnerability** e descreve o problema.
3. Não abras um *issue* público nem uma *pull request* com os detalhes.

Inclui o componente afetado (Gateway, Downloader, Barrel, cliente ou servidor Web), os passos para reproduzir e o impacto que esperas. O autor responde assim que puder; não há prazo garantido.

## O que está dentro do âmbito

- Validação de entrada: URLs (`is_safe_url`), pedidos gRPC e API JSON do servidor Web.
- XSS e injeção no servidor Web e no JavaScript do browser.
- Sessões, OAuth do GitHub e tratamento de segredos (`googol.properties`, `data/secrets/`).
- Fugas de segredos no repositório ou nos logs.

## O que são limites conhecidos

Estes pontos são escolhas documentadas e não contam como vulnerabilidades novas.

- O canal gRPC entre Gateway, Downloaders, Barrels e cliente não tem autenticação nem TLS. Corre só em redes de confiança.
- O Downloader não bloqueia `localhost` nem endereços da rede interna: o SSRF para dentro da rede não está tratado.
- Quem alcança a Gateway por gRPC pode publicar um `robots.txt` que fecha um site ao crawl.
- As sessões do servidor Web vivem em memória e o HTTPS é opcional (`HTTPS_ENABLED`).

## Segredos

Nunca faças commit de `googol.properties`, certificados, chaves nem tokens: o `.gitignore` já os exclui. Se um segredo chegou ao Git, considera-o comprometido e gera um novo.
