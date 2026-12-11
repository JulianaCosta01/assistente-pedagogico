# D-41: Encerramento de descendentes no Windows com Job Objects

**Situação:** Aprovada · **Data:** 2026-12-11 · Complementa: execução de subprocessos (arquitetura, seção 8)

## Contexto

O trabalho pesado roda em subprocesso, e timeout, cancelamento ou encerramento
seguro precisam matar a árvore inteira. No Windows, `taskkill /T` não encontra
descendentes cujo processo-pai já terminou.

## Decisão

No Windows, cada subprocesso é criado **suspenso**, associado a um **Job
Object** com `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` e só então retomado. Todo
descendente pertence ao mesmo Job. O encerramento usa `TerminateJobObject`, que
mata todos os membros, inclusive descendentes de um pai já encerrado; ao fim de
toda execução, o Job é encerrado e fechado. Se o Job não puder ser criado, a
execução é recusada (falha fechada), sem recorrer a `taskkill`. A implementação
usa `ctypes`, sem nova dependência.

## Consequências

O requisito só é considerado validado após execução dos testes no Windows. Até
lá, os relatórios informam que a implementação existe mas não foi executada.
