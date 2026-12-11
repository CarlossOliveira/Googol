# Configuração (`app/services/frontend/resources/googol.properties`)

O ficheiro é local e não vai para o git. O modelo é `googol.properties.example`, na mesma pasta; o `setup.sh` copia-o se o ficheiro faltar. O formato é o do backend: `chave=valor`, com comentários `#` ou `!`.

Cada serviço tem o seu `googol.properties`. O do servidor Web usa os mesmos nomes do backend para o que os dois partilham (`GATEWAYS`, `PAGE_SIZE`, `MAX_QUERY_LENGTH`, `MAX_URL_LENGTH`, `RECONNECT_BACKOFF`), e os valores têm de coincidir com os das Gateways.

Um valor pode usar variáveis de ambiente: `${NOME}` é a variável, `${NOME:-omissão}` é a variável ou o valor por omissão, e `$$` é um `$` literal. Uma variável que não existe e não tem valor por omissão pára o arranque e diz o nome. É útil para segredos: `GITHUB_CLIENT_SECRET=${GITHUB_CLIENT_SECRET}`.

Um ficheiro pode importar outros com `include=<caminho>` (relativo ao ficheiro; pode haver vários, lidos por ordem). As linhas depois do `include` sobrepõem o que ele deu. É útil para pôr à parte o que muda por máquina.

O servidor lê o ficheiro quando arranca. Só `GATEWAYS` é relido em runtime (a cada pedido): acrescentar, tirar ou mudar uma Gateway conta sem reiniciar.

```properties
# Instâncias: todas as Gateways que o servidor Web usa (as mesmas do backend)
GATEWAYS=localhost:9090,localhost:9091
```

## Gateways e limites

| Definição | Significado | Exemplo |
| --------- | ----------- | ------- |
| `GATEWAYS` | Gateways que o servidor usa (`host:port`, separadas por vírgulas); passa à seguinte quando uma falha. Relida a cada pedido. | `localhost:10000` |
| `GATEWAY_TIMEOUT` | Segundos até uma chamada a uma Gateway contar como falhada | `10` |
| `GATEWAY_ROUNDS` | Voltas por todas as Gateways antes de um pedido falhar | `3` |
| `GATEWAY_PAUSE_MAX` | Maior pausa, em segundos, entre duas voltas (parte de 1 s e duplica); também é o `Retry-After` de um 503 | `4` |
| `RECONNECT_BACKOFF` | Segundos entre tentativas de religar a uma Gateway em baixo (ver o `googol.properties` do backend; não pôr abaixo de 1) | `1` |
| `PAGE_SIZE` | Resultados por página. As Gateways e o servidor Web têm de usar o mesmo valor | `10` |
| `MAX_QUERY_LENGTH` | Maior pesquisa aceite, em caracteres (a Gateway usa o mesmo limite) | `200` |
| `MAX_URL_LENGTH` | Maior URL aceite, em caracteres (igual ao do backend) | `2048` |
| `MAX_PAGE` | Maior número de página (a partir de 0) que uma pesquisa aceita; uma maior é recusada antes de chegar a uma Gateway | `1000` |
| `STATS_RETRY` | Segundos que as estatísticas esperam antes de seguir a Gateway outra vez, depois de o stream acabar | `2` |
| `MAX_BODY_BYTES` | Maior corpo de pedido aceite, em bytes; um pedido que declare mais recebe 413 sem ser lido | `65536` |
| `WS_MAX_CLIENTS` | Máximo de browsers com o WebSocket das estatísticas aberto; os seguintes recebem "tente mais tarde" (1013) | `100` |

## HTTPS

| Definição | Significado | Exemplo |
| --------- | ----------- | ------- |
| `HTTPS_ENABLED` | `true` serve HTTPS (as estatísticas usam `wss://` e o cookie é `Secure`); `false` serve HTTP | `false` |
| `SSL_CERT` | Caminho do certificado PEM, relativo a `app/services/frontend/`. Só se lê com `HTTPS_ENABLED=true` | `data/secrets/cert.pem` |
| `SSL_KEY` | Caminho da chave privada PEM, igual ao anterior. `data/` está fora do git, por isso a chave nunca vai para o repositório | `data/secrets/key.pem` |
| `HTTP_REDIRECT_PORT` | Porta HTTP simples que responde a todos os pedidos com um redirecionamento (308) para o HTTPS. `0` = sem redirecionamento. Só se usa com `HTTPS_ENABLED=true` e lê-se no arranque | `0` |

## Sessões

| Definição | Significado | Exemplo |
| --------- | ----------- | ------- |
| `SESSION_TTL` | Segundos que uma sessão vive sem ser usada. A sessão guarda o token do GitHub no servidor | `3600` |
| `SESSION_MAX` | Máximo de sessões guardadas; passado isto, as menos usadas recentemente saem | `1000` |

## GitHub (OAuth 2.0 e REST)

A integração fica desligada enquanto `GITHUB_CLIENT_ID` ou `GITHUB_CLIENT_SECRET` estiverem vazios.

| Definição | Significado | Exemplo |
| --------- | ----------- | ------- |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | A *OAuth App* registada em https://github.com/settings/developers | |
| `GITHUB_REDIRECT_URI` | Para onde o GitHub devolve o utilizador. Tem de ser igual ao registado na *OAuth App* | `http://localhost:8000/auth/github/callback` |
| `GITHUB_AUTH_URL`, `GITHUB_TOKEN_URL` | Os dois endereços do fluxo OAuth 2.0 | `https://github.com/login/oauth/authorize` |
| `GITHUB_API_URL` | Endereço base da API REST | `https://api.github.com` |
| `GITHUB_API_VERSION` | Valor do cabeçalho `X-GitHub-Api-Version` | `2026-03-10` |
| `GITHUB_WEB_URL` | O site do GitHub: só se indexam as páginas de ficheiros deste site (o `html_url` de cada resultado) | `https://github.com` |
| `GITHUB_FILES` | Ficheiros que se indexam depois de uma pesquisa | `5` |
| `GITHUB_TIMEOUT` | Segundos até uma chamada ao GitHub contar como falhada | `10` |

## Análise por IA

Qualquer serviço com o formato *chat completions* da OpenAI: OpenAI, um Ollama local (`http://localhost:11434/v1/chat/completions`, sem chave) ou o endereço compatível do Gemini. Desligada enquanto `AI_ENABLED` não for `true`.

| Definição | Significado | Exemplo |
| --------- | ----------- | ------- |
| `AI_ENABLED` | Liga a análise por IA | `false` |
| `AI_API_URL` | Endereço do serviço | `https://api.openai.com/v1/chat/completions` |
| `AI_API_KEY` | A chave (vazia, não se envia o cabeçalho `Authorization`) | |
| `AI_MODEL` | O modelo | `gpt-4o-mini` |
| `AI_MAX_TOKENS` | Máximo de tokens da resposta | `300` |
| `AI_TIMEOUT` | Segundos até uma chamada à IA contar como falhada | `30` |
| `AI_MAX_RESULTS` | Resultados enviados à IA | `5` |
| `AI_MAX_SNIPPET` | Caracteres de cada citação enviados à IA | `300` |

## Logs

| Definição | Significado | Exemplo |
| --------- | ----------- | ------- |
| `LOG_DIR` | Pasta (dentro de `app/services/frontend/`) com um ficheiro de logs JSON (uma linha por evento): `web-<host>-<porta>.jsonl` | `data/logs` |
| `LOG_MAX_BYTES` | Bytes de um ficheiro de logs antes de ser rodado | `5242880` |
| `LOG_BACKUPS` | Ficheiros de logs rodados que se guardam ao lado do atual | `3` |

Uma chave em falta dá `KeyError` no arranque, com o nome da chave. Ao acrescentar uma, atualiza o `googol.properties.example` e esta tabela. O `GITHUB_CLIENT_SECRET` e a `AI_API_KEY` ficam neste ficheiro (fora do git) e nunca vão para o browser.

---

<!-- navegação entre páginas -->
[← Anterior: Fluxos e algoritmos](flows.md) · [Seguinte: Contrato da API Web →](contract.md)
