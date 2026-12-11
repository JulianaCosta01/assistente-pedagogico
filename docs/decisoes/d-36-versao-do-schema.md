# D-36: Verificação da versão do schema na inicialização

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2-9 da etapa 2

## Contexto

Migrações só são aplicadas pelo procedimento de atualização (D-22). O serviço precisa saber se o banco está na versão que o código espera.

## Decisão

O serviço compara a revisão em `alembic_version` com a revisão do código e não inicia se forem diferentes (código de saída 12). Para isso, recebe `SELECT` em `alembic_version`.

## Consequências

Implementação na etapa 2B.
