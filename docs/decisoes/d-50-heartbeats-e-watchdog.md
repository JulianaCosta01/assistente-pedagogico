# D-50: Heartbeats persistidos e watchdog do sistema

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2B-9 (com ajuste) da etapa 2B

## Contexto

Os heartbeats precisam estar no banco para diagnóstico, e o sistema operacional precisa supervisionar o vigia.

## Decisão

A cada ciclo, o vigia: (1) verifica a trava e a época quando devido; (2) confere a idade dos heartbeats dos componentes ativos; (3) grava todos os heartbeats em `heartbeat_componente`, numa transação com a época declarada; (4) grava o arquivo de heartbeat com escrita atômica. **Somente se todas essas etapas tiverem sucesso**, envia `WATCHDOG=1` ao systemd.

## Consequências

Um vigia vivo mas com o banco inacessível ou a época vencida deixa de alimentar o watchdog, e o sistema operacional age.
