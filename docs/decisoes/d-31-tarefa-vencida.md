# D-31: Tarefa vencida sem antecipar a mensageria

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2-4 da etapa 2

## Contexto

A D-12 manda consultar a professora antes de executar uma geração atrasada, mas o canal de mensagens só existe em etapa posterior.

## Decisão

Tarefa vencida vai para `aguardando_professora` quando o tipo exige consulta (a geração) e para `expirada` nos demais. Tarefa vencida nunca é reivindicada. A pergunta à professora será acrescentada pela etapa da mensageria.

## Consequências

Nada atrasado é executado em silêncio, mesmo antes de existir o canal.
