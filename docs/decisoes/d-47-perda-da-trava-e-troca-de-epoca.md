# D-47: Perda da trava e troca de época

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2B-6 (com ajuste) da etapa 2B

## Contexto

A perda da conexão da trava e a troca efetiva de época são eventos diferentes. Entre os dois há uma janela em que a época antiga ainda é a atual no banco.

## Decisão

**Perda da trava:** ao detectá-la, a instância interrompe **imediatamente** novas operações (nenhuma nova reivindicação nem novo ciclo do agendador) e encerra com código `21`. **Troca de época:** a garantia de fencing contra a instância antiga passa a valer quando a nova instância incrementa a época; a partir daí, toda escrita da antiga é recusada pelo banco. A janela entre os dois eventos é coberta pela parada imediata da instância antiga e por teste de concorrência. Com a época vencida nada pode ser gravado, então as tarefas em andamento contam travamento no próximo início. **Limitação aceita:** duas perdas de conexão durante a mesma tarefa a levam à quarentena.

## Consequências

A parada imediata é responsabilidade da instância; a garantia definitiva é do banco.
