# Guia de contribuição

Regras obrigatórias de desenvolvimento ([D-17](docs/decisoes/d-17-versionamento.md)
e [D-18](docs/decisoes/d-18-branch-por-etapa.md)).

## Preparação do ambiente

```bash
uv sync                      # instala Python 3.12 e dependências fixadas
uv run pre-commit install    # ativa as verificações antes de cada commit
```

O hook `gitleaks` compila com Go na primeira execução; isso é automático em
máquinas com acesso normal à internet.

## Branches

- Cada etapa é desenvolvida em `etapa/NN-nome` (ex.: `etapa/01-fundacao`).
- **Ninguém commita direto na `main`** (o hook `no-commit-to-branch` bloqueia).
- O merge na `main` e a tag (`vN.N-nome`) só acontecem depois da aprovação do
  relatório da etapa.
- Merge **sem squash**, preservando os commits individuais.

## Commits

Uma unidade lógica concluída = um commit. Etapas ou funcionalidades diferentes
nunca vão no mesmo commit. Se a descrição precisa de "e" para juntar duas
mudanças, são dois commits.

### Formato

```
tipo: descrição no imperativo, minúscula, sem ponto final
```

Sem escopo entre parênteses. Tipos: `feat`, `fix`, `refactor`, `test`, `docs`,
`chore`, `build`, `ci`, `perf`.

```
feat: cria tabela de instrucao pontual vinculada ao planejamento
test: adiciona testes de isolamento entre instituicoes
fix: impede reexecucao de tarefa com lease ainda valido
docs: registra arquitetura tecnica aprovada
```

### Antes de cada commit

1. `git status`: só os arquivos esperados aparecem.
2. `git diff --staged`: revisão linha a linha.
3. Hooks automáticos: ruff, formatação, mypy, testes rápidos, varredura de
   segredos e verificações de arquivo.
4. Antes do merge: suíte completa, incluindo testes `integracao` com
   PostgreSQL real.

Código que não passou nas verificações só pode ser commitado numa branch de
trabalho, com o problema descrito no corpo do commit e informado no relatório.
Nunca chega à `main` assim.

## O que nunca entra no repositório

- `.env`, credenciais, chaves, tokens (use `.env.exemplo` sem valores reais)
- Modelos das escolas, planejamentos, PDFs reais e qualquer material do acervo
- Dumps do banco e arquivos de backup
- Nomes ou dados de estudantes

Testes usam apenas fixtures fictícias em `tests/fixtures/`.

## Banco de dados

- Toda migração tem `downgrade` implementado e testado.
- Toda tabela de estado mutável recebe a proteção de fencing
  ([critérios da D-22](docs/criterios-aceite-d22.md)); o teste de catálogo falha
  se faltar.

## Documentação

- Documentação técnica aprovada fica em `docs/` e é commitada após aprovação.
- Decisão aprovada não é editada para mudar de sentido: a mudança vira um novo
  registro em `docs/decisoes/` que substitui o anterior.

## Relatório ao fim de cada etapa

```
Etapa: <nome>
Branch: <nome>  →  status: aguardando aprovação | integrada na main

Commits:
  <hash>  <mensagem>

Arquivos principais:  <lista>
Testes executados:    <comando> → <resultado>
Verificações:         ruff, mypy, gitleaks, hooks
Pendências/problemas: <nenhum | descrição clara>
```
