# D-08: Estruturas da Escola B provisórias

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

O modelo e a grade da Escola B ainda não foram analisados, mas a arquitetura deve contemplar as duas escolas desde o início.

## Decisão

`atendimento`, `planejamento_turma`, `chave_unidade`, `unidade_documental` e `mapa_campos` ficam marcados como provisórios, com só os campos usados pela Escola A e relações N:N que não fecham possibilidades. Nada de `jsonb` genérico. Mudanças por migração versionada.

## Consequências

Evita fechar abstrações erradas; exige migrações quando a Escola B for analisada.
