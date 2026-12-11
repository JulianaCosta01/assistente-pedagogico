# D-17: Processo de versionamento

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

Cada avanço deve ser rastreável e reversível sem afetar o que já foi concluído.

## Decisão

Commits pequenos, uma unidade lógica cada, no formato `tipo: descrição` (Conventional Commits, sem escopo entre parênteses; descrição em português). Antes de cada commit: `git status`, revisão do diff, lint, tipos, testes pertinentes e varredura de segredos (hooks de pre-commit). `.gitignore` sem credenciais nem dados reais. Migrações com `downgrade` testado. Merge sem squash. Tag por etapa. Documentação aprovada versionada em `docs/`, com mudanças registradas como novos ADRs. Ver `CONTRIBUTING.md`.

## Consequências

Histórico granular e reversível, com um pouco mais de disciplina por commit.
