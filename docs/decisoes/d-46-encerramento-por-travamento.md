# D-46: Encerramento por travamento penaliza só a tarefa travada

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2B-5 da etapa 2B

## Contexto

Desligamentos e encerramentos não podem contar travamento para tarefas que não causaram o problema (D-35).

## Decisão

No encerramento com código `20`, os workers saudáveis têm o prazo de graça para concluir. Os que não concluírem têm sua tarefa liberada individualmente, sem contar travamento (`liberar_tarefa`). A tarefa do componente travado permanece `executando` e conta travamento no próximo início.

## Consequências

Requer saber qual tarefa cada worker executa no momento.
