# D-21: Progressão curricular sem regressão

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

A geração nunca pode regredir um conteúdo confirmado como ministrado, nem sobrescrever uma confirmação recebida simultaneamente.

## Decisão

Eventos imutáveis em `registro_progressao`, projeção `estado_progressao` versionada, controle otimista com `FOR UPDATE` na persistência e trigger de última barreira. Correções são novos eventos. Retomada não é regressão.

## Consequências

Conflitos raros exigem regeneração; a professora nunca é bloqueada.
