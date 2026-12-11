# D-24: Envios incertos e eventos do canal

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

Não saber se a plataforma recebeu uma mensagem exige equilibrar risco de duplicidade e risco de perda. Eventos de status podem chegar repetidos e fora de ordem.

## Decisão

Deduplicação em `evento_canal`; estado de entrega que só avança; `entrega` lógica ligando original e reenvio via `biz_opaque_callback_data`; reconciliação antes de reenviar; política por criticidade; no máximo um reenvio marcado; botões com id da versão para ações idempotentes.

## Consequências

No Telegram não há status para reconciliar, então mensagens críticas incertas são reenviadas uma vez com marcação.
