# D-05: Instrução pontual e preferência permanente em tabelas separadas

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

'Só desta vez' deve valer apenas para o planejamento em questão; 'Sempre' deve gerar preferência permanente com confirmação e escopo.

## Decisão

`instrucao_pontual` (vinculada a `planejamento_id NOT NULL`) e `preferencia` (escopável, com estados `proposta`, `confirmada`, `revogada`, `substituida`, `expirada`) são tabelas distintas. 'Sempre' cria preferência proposta, pergunta o escopo, mostra o texto final e confirma; também cria instrução pontual para aplicar já.

## Consequências

Uma instrução pontual não consegue vazar para planejamentos futuros, porque essa consulta não existe. Exige um pouco mais de modelagem. A detecção automática de padrões recorrentes fica para depois.
