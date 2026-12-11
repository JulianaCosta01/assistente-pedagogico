# D-34: Códigos de saída do serviço

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2-7 da etapa 2

## Contexto

O sistema operacional decide reiniciar ou não pelo código de saída. Reiniciar em erros permanentes geraria loop.

## Decisão

`0` normal; `10` outra instância ativa; `11` banco indisponível; `12` schema incompatível; `20` travamento detectado pelo vigia; `21` perda da trava ou época vencida. O serviço é reiniciado em `11`, `20` e `21`; não é reiniciado em `10` e `12`.

## Consequências

Implementação na etapa 2B.
