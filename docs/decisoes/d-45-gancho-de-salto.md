# D-45: Salto de relógio reexecuta a recuperação

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2B-4 da etapa 2B

## Contexto

A arquitetura determina que um salto de relógio dispare a recuperação.

## Decisão

Ao detectar um salto, o agendador reexecuta os procedimentos marcados com `repetir_apos_salto`, inclusive os dois padrões, com os workers ativos. É seguro porque `recuperar_abandonadas` só alcança épocas anteriores, que o fencing impede de gravar.

## Consequências

Falha na reexecução é registrada e alertada, mas não derruba o serviço, salvo época vencida.
