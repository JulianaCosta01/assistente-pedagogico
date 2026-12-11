# D-40: Barreira entre a recuperação e os workers

**Situação:** Aprovada · **Data:** 2026-12-11 · Complementa: [D-35](d-35-quarentena.md)

## Contexto

`reivindicar()` (etapa 1) retoma imediatamente tarefas de época anterior sem
contar travamento. Se um worker reivindicasse antes da recuperação, uma tarefa
abandonada por queda escaparia da quarentena.

## Decisão

`reivindicar()` e os testes aprovados da etapa 1 não são alterados. Na
inicialização (etapa 2B), uma **barreira explícita** impede que qualquer worker
reivindique tarefas antes da conclusão bem-sucedida de
`recuperar_abandonadas()`. Se a recuperação falhar, os workers não iniciam.

## Consequências

A garantia da quarentena passa a depender da barreira, que terá teste próprio
na etapa 2B.
