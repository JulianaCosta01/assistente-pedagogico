# D-18: Branch por etapa; aprovação controla o merge

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

Mudanças não aprovadas não podem chegar à linha principal, mas o trabalho precisa de commits pequenos.

## Decisão

Cada etapa é desenvolvida em `etapa/NN-nome`. O merge na `main` e a tag só acontecem após a aprovação do relatório da etapa.

## Consequências

A `main` contém apenas trabalho aprovado; o trabalho em andamento continua versionado.
