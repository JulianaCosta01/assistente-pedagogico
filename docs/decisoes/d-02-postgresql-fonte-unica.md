# D-02: PostgreSQL como fonte única

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

Recuperação de falhas e prevenção de duplicidades exigem que o estado de negócio e o estado de execução mudem juntos.

## Decisão

O PostgreSQL guarda dados de negócio, fila de tarefas, outbox de envios, eventos do canal e controle de instância.

## Consequências

Mudanças de estado e criação de tarefas ou envios ocorrem na mesma transação. A vazão é menor que a de um broker dedicado, irrelevante no volume previsto.
