# D-30: Política padrão de tentativas

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2-3 (com ajuste) da etapa 2

## Contexto

Falhas transitórias devem se resolver sozinhas; falhas permanentes devem parar rápido.

## Decisão

Uma execução inicial e até **três novas tentativas**, com esperas de **1, 5 e 15 minutos**: no máximo **quatro execuções**. Depois da quarta falha, a tarefa fica `falhou`. Cada tipo pode sobrescrever a política. Uma execução interrompida por desligamento gracioso não conta como execução.

## Consequências

Uma falha permanente leva cerca de 21 minutos para ser declarada.
