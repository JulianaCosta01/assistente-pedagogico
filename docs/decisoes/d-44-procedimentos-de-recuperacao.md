# D-44: Procedimentos de recuperação extensíveis

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2B-3 da etapa 2B

## Contexto

Etapas futuras precisam acrescentar seus procedimentos (chamadas de IA incertas, envios incertos) sem reescrever a rotina central (D-35).

## Decisão

Cada procedimento tem `nome`, `executar(conexao, epoca, registro)` e `repetir_apos_salto`. A lista padrão é `recuperar_abandonadas` e depois `aplicar_validade`. Etapas futuras acrescentam procedimentos ao fim. A ordem é fixa e qualquer falha interrompe a recuperação.

## Consequências

Novos procedimentos precisam ser idempotentes.
