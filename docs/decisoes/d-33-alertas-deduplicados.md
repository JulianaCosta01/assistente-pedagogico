# D-33: Alertas registrados e deduplicados, sem entrega

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2-6 da etapa 2

## Contexto

A D-16 pede alertas críticos imediatos e deduplicados, mas a entrega depende do canal de mensagens.

## Decisão

Tabela `alerta` com chave de deduplicação e janela de silêncio: o mesmo alerta dentro da janela só incrementa a contagem. A entrega será acrescentada pela etapa da mensageria.

## Consequências

A regra de deduplicação fica pronta e testada antes do canal.
