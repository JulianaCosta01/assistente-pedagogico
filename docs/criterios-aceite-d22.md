# Critérios de aceite da D-22: exclusão mútua com fencing

**Situação:** aprovado · **Data:** 2026-12-11 ·
**Decisão:** [D-22](decisoes/d-22-execucao-local-e-fencing.md)

Estes critérios são **formais**: a etapa que criar o banco de dados só pode ser
aprovada se todos estiverem implementados e com os testes passando. Eles
existem para que nenhuma alteração futura contorne, por acidente, a garantia
de que uma instância com época vencida não grava no banco.

---

## Garantia

Toda transação de escrita declara a sua época com `SET LOCAL app.epoca`. O
trigger `verificar_epoca()`, presente em todas as tabelas de estado, lê a
linha de `controle_instancia` com `FOR SHARE` e recusa a escrita
(`EPOCA_VENCIDA`) quando a época não foi declarada ou difere da atual. A nova
instância incrementa a época antes de qualquer recuperação.

## Requisitos de implementação

### RI-1: o serviço não consegue desligar a proteção

- As tabelas pertencem ao papel `app_dono`, **sem login**.
- O serviço usa o papel `app_assistente`, que:
  - tem apenas `SELECT`, `INSERT`, `UPDATE` (e `DELETE` onde a arquitetura prevê);
  - **não** é dono de nenhuma tabela;
  - **não** tem `TRUNCATE`, `TRIGGER`, `REFERENCES` desnecessário nem `CREATE` em schemas;
  - **não** é superusuário nem tem `BYPASSRLS` (só superusuário altera
    `session_replication_role`, que desativaria triggers).
- Todas as tabelas de estado têm também um trigger de instrução
  `BEFORE TRUNCATE` que recusa a operação, como reforço, já que `TRUNCATE`
  não dispara triggers de linha.

**Teste:** conectado como `app_assistente`, cada uma das operações abaixo deve falhar:
`ALTER TABLE … DISABLE TRIGGER`, `TRUNCATE`, `DROP TABLE`, `ALTER TABLE`,
`CREATE TABLE`, `SET session_replication_role = replica`.

### RI-2: exceções estritamente limitadas

- `app_migracao` é a **única** exceção ao fencing. É usada apenas pelo
  procedimento de atualização; a credencial **não** fica na configuração do
  serviço.
- A rotina de retenção **não** tem isenção: roda dentro do serviço, com época
  válida, como qualquer outra escrita.
- O papel usado pela retenção tem `UPDATE` **somente** nas colunas `payload` e
  `resposta_bruta` de `ia_bruto.chamada_ia` (privilégio por coluna), e nenhuma
  outra permissão de escrita.

**Testes:**
- Conectado como papel de retenção, alterar outra coluna ou outra tabela deve falhar.
- Retenção executada com época vencida deve ser recusada.
- A função `verificar_epoca()` só reconhece a isenção para `app_migracao`.

### RI-3: nenhuma tabela de estado sem proteção

- Toda tabela que armazene estado mutável recebe o trigger de fencing e o
  trigger de `TRUNCATE`.
- Um teste lê o catálogo do PostgreSQL e exige ambos os triggers em **toda**
  tabela dos schemas de estado.
- Exceções (tabelas de referência somente leitura, como `bncc_habilidade`)
  ficam numa lista explícita dentro do próprio teste, com justificativa por
  tabela.

**Teste:** o teste de catálogo roda em toda verificação. Uma tabela nova sem
proteção e fora da lista de exceções quebra a suíte.

## Testes de concorrência

Executados contra PostgreSQL real (container), com barreiras e eventos para
forçar a intercalação exata, sem `sleep`.

| # | Cenário | Resultado esperado |
|---|---|---|
| T1 | A (época 1) reivindica uma tarefa e para numa barreira. A conexão da trava de A é encerrada com `pg_terminate_backend`. B sobe (época 2), retoma e conclui a tarefa. A é liberada e tenta concluir, gravar resultado e reivindicar outra tarefa | Todas as escritas de A recebem `EPOCA_VENCIDA`; só o resultado de B existe; A inicia o encerramento |
| T2 | A abre transação de escrita e para antes do commit; B tenta incrementar a época | O incremento de B espera o commit de A; a recuperação de B enxerga o que A gravou |
| T3 | Escrita sem `app.epoca` declarada | Recusada (falha fechada) |
| T4 | A grava envio como `enviando` e perde a trava antes da chamada HTTP | B classifica o envio como `incerto` e não reenvia antes da janela de reconciliação |
| T5 | 200 repetições com pontos de perda de trava aleatórios | Nenhuma tarefa concluída duas vezes; nenhum resultado de época vencida gravado; projeção de progressão igual à reconstrução pelos eventos |
