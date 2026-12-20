# Contribuir para o Googol

Obrigado por quereres ajudar. Lê primeiro o [README](../README.md) e a página de [instalação](../app/services/backend/docs/pages/installation.md).

## Preparar o ambiente

Corre este comando a partir da pasta `app/`. Ele cria o `.venv` partilhado, instala as dependências, gera o código gRPC e copia os `googol.properties` em falta.

```sh
sh tooling/scripts/setup.sh
```

O Python tem de ser a versão 3.14. O Node 20 ou superior só é preciso para os testes de JavaScript do frontend.

## Issue primeiro

Todo o trabalho começa num issue. Uma pull request só se pode juntar à `main` se estiver ligada a um issue: escreve `Closes #<número>` na descrição. O check `issue-link` falha sem isso. Se ligares o issue depois, volta a correr o check.

## Antes de abrir uma pull request

Corre estas verificações. O CI repete-as e uma falha parte o build.

| Onde | Comando |
| --- | --- |
| `app/services/backend/` | `ruff check .`, `ruff format --check .`, `mypy` e `sh tests/run_all.sh` |
| `app/services/frontend/` | `ruff check .`, `ruff format --check .`, `mypy` e `sh tests/run_all.sh` |

Acrescenta um teste a cada requisito ou componente novo. Os testes vivem em `tests/<nome>.test.py` (só `unittest`, sem pytest).

## Regras do código

- **Camadas, dependências só para baixo:** `common/` (genérico) → `components/` (peças de cada serviço) → ficheiros que só ligam as peças. Uma classe por ficheiro. Ver [estrutura do código](../app/services/backend/docs/pages/code_structure.md).
- **Tudo distribuído:** qualquer componente pode ter várias instâncias e qualquer uma pode falhar. Desenha cada operação para repetir sem estragar (*at-least-once*, idempotente).
- **Tipagem forte:** anotações em todas as assinaturas, sem `Any` por preguiça. O `mypy --strict` verifica.
- **Estilo simples:** sem `lambda`s nem truques. Prefere `if/else` e ciclos `while` explícitos.
- **Configuração:** todo o valor ajustável vai para o `googol.properties`, no `.example` e na página de configuração. O código só guarda valores por omissão.
- **Entrada externa:** valida-a onde entra (URLs só `http`/`https`, com `is_safe_url`). Nunca insiras texto do servidor com `innerHTML`.
- **Logs:** nunca `print` no backend. Usa `logging` com os dados em `extra={...}`.
- **Atalhos deliberados** levam um comentário `# ponytail:` com o limite conhecido.
- **Automação:** hooks e jobs ligam-se e desligam-se só em `automation.config.yml`. Um job novo leva a chave no YAML e no esquema (`SHAPE`).

Código, nomes e comentários em inglês. Documentação em português de Portugal.

## Documentação

- Docstrings em inglês, no padrão PEP 257 com secções Google, nas funções públicas. O `ruff` falha se faltarem.
- Se mudares um comportamento, atualiza a página de `docs/pages/` e o README do serviço. Uma página nova entra no `nav` do `mkdocs.yml`, no índice do README e na cadeia Anterior/Seguinte.
- Valida com `sh services/backend/resources/scripts/build_docs.sh` (o `mkdocs --strict` falha se uma ligação estiver partida).
- Depois de mudar o `googol.proto`, corre `app/shared/src/stubs/proto/generate.sh`.

## Commits

Usa [Conventional Commits](https://www.conventionalcommits.org/): `<tipo>(<âmbito>): <assunto>`.

- Tipos: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`, `revert`.
- O cabeçalho tem até 72 caracteres, no imperativo, em minúsculas e sem ponto final.
- Se a mudança não é trivial, o corpo diz o quê e porquê (linhas até 100 caracteres).

Este repositório não tem *commitlint*: o formato verifica-se à mão. Nunca uses `--no-verify`.

## Branches e rulesets

Qualquer pessoa pode abrir uma pull request, desde que ela feche um issue. A `main` não pode ser apagada, reescrita à força nem recebe commits diretos: só se junta por pull request, com uma aprovação dos donos do código e os checks `lint`, `types`, `tests`, `frontend` e `issue-link` a verde. Só os donos do código conseguem juntar, e só eles têm bypass dos rulesets, sempre: podem fazer push direto para a `main` e mexer nas tags. Os utilizadores estão em `bypass_actors` pelo número de conta (`gh api users/<login> --jq .id`). As tags não mudam depois de criadas. As regras vivem em [`.github/rulesets/`](rulesets) (um JSON por ruleset) e esses ficheiros são a fonte de verdade. Para mudar uma regra, edita o JSON e aplica-o:

```sh
gh api -X PUT repos/CarlossOliveira/Googol/rulesets/<id> --input .github/rulesets/main.json
```

Para criar um ruleset novo usa `-X POST repos/CarlossOliveira/Googol/rulesets`. O `<id>` vem de `gh api repos/CarlossOliveira/Googol/rulesets`. O teste `app/tooling/tests/rulesets.test.py` valida a forma dos ficheiros.

## Donos do código

O [`CODEOWNERS`](CODEOWNERS) põe os dois autores como donos de todo o repositório. O ruleset da `main` exige a aprovação de um dono, por isso cada pull request precisa da aprovação do outro autor. Só os donos mudam o que está em `.github/rulesets/`, `.github/workflows/`, `.github/CODEOWNERS` e `automation.config.yml`: o `CODEOWNERS` tem uma linha para cada um.

## Segurança e licença

Vulnerabilidades: ver a [política de segurança](../SECURITY.md); não abras um *issue* público. Ao contribuíres, aceitas que o teu código fica sob a [licença MIT](../LICENSE).
