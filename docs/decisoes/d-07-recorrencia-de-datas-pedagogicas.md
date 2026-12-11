# D-07: Datas pedagógicas pontuais e recorrentes

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

É preciso registrar tanto datas únicas quanto datas que se repetem todo ano.

## Decisão

`tipo_recorrencia` em `pontual`, `anual_fixa` e `anual_por_regra` (n-ésimo dia da semana do mês), com campos próprios garantidos por `CHECK`. Ocorrências calculadas por período; exceções por ano. Datas ligadas à Páscoa são cadastradas como pontuais a cada ano. Em 29 de fevereiro de ano não bissexto, o sistema pergunta ou pula.

## Consequências

Cobre os casos comuns sem um motor de regras complexo.
