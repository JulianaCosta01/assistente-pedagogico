# D-43: Barreira de recuperação por construção

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2B-2 da etapa 2B

## Contexto

A D-40 exige que nenhum worker reivindique tarefas antes da recuperação bem-sucedida.

## Decisão

O runtime é o único lugar que cria os workers, e só depois de a recuperação devolver sucesso. Se ela falhar, nenhum worker é instanciado e o processo sai com `13`.

## Consequências

A garantia não depende de disciplina de quem chama.
