# D-04: Isolamento entre instituições com escopo explícito

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

Os dados de cada escola precisam ficar isolados, mas algumas preferências e datas pedagógicas têm escopo geral. Um `instituicao_id` anulável com o sentido de 'geral' é a forma mais comum de vazamento.

## Decisão

Três classes de tabela: institucional estrita (`instituicao_id NOT NULL`), escopável (coluna `escopo` + chaves anuláveis + `CHECK` de consistência) e referência pública. Chaves estrangeiras compostas `(pai_id, instituicao_id)`, uma única função `escopos_aplicaveis` e testes de isolamento com dados fictícios das duas escolas.

## Consequências

Referências entre escolas são recusadas pelo próprio banco. Chaves ficam mais verbosas. Row-level security fica como reforço futuro.
