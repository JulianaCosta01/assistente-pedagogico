# D-20: Classificação de documentos e custódia

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

Documentos que não podem ir para a IA são diferentes de documentos que não podem sair do notebook.

## Decisão

Três campos: `status_classificacao`, `permissao_ia` (`permitido`, `somente_trechos`, `proibido`) e `custodia` (`livre`, `backup_externo_cifrado`, `somente_local`). Política efetiva mais restritiva enquanto pendente. Limites concretos para `somente_trechos`. Separação física em pastas e schemas. Teste de vazamento em arquivos, banco e após restauração.

## Consequências

Classificação por regras de instituição e categoria evita trabalho manual por arquivo.
