# D-35: Quarentena de tarefas que derrubam o processo

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2-8 (com ajuste) da etapa 2

## Contexto

Uma tarefa que derruba o processo repetidamente não pode causar reinícios infinitos. Desligamentos normais não podem ser confundidos com quedas.

## Decisão

O contador `travamentos` só é incrementado na recuperação de uma tarefa deixada em `executando` por uma instância anterior, o que só acontece em **encerramento abrupto**. Desligamento gracioso, SIGTERM e encerramento normal liberam os leases antes de sair e **não** incrementam o contador. Com 2 travamentos, a tarefa vai para `falhou` com motivo `quarentena`. A recuperação na inicialização é uma lista ordenada de procedimentos, à qual etapas futuras acrescentam os seus sem reescrever a rotina central.

## Consequências

Implementação dividida: contador e funções de repositório na etapa 2A; rotina de recuperação na 2B.
