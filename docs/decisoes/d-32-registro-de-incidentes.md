# D-32: Registro de incidentes com alternativa local

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2-5 da etapa 2

## Contexto

A arquitetura pede o registro do incidente no encerramento seguro, com timeout de 5 s. Com a época vencida ou o banco fora do ar, o banco não aceita a escrita.

## Decisão

Tabela `incidente`, protegida pelo fencing. Se a escrita falhar ou exceder o timeout, o incidente vai para o log local.

## Consequências

Nenhum incidente se perde; com a época vencida, o banco corretamente recusa e o log guarda o registro.
