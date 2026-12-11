# D-26: PostgreSQL 16

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

A arquitetura não fixava a versão do PostgreSQL. Testes de concorrência,
privilégios e triggers dependem de comportamento específico de versão.

## Decisão

O projeto usa PostgreSQL 16, em desenvolvimento, testes e produção. A fixture
de testes recusa outras versões.

## Consequências

Todos os recursos do desenho (triggers de instrução, `FOR SHARE`, advisory
locks, privilégios por coluna, `idle_session_timeout`) estão disponíveis. Uma
futura atualização de versão exige novo registro de decisão e a suíte completa
passando na nova versão.
