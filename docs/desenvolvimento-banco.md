# Banco de dados no ambiente de desenvolvimento

Como instalar, testar e operar o PostgreSQL do projeto. Decisões de origem:
[D-22](decisoes/d-22-execucao-local-e-fencing.md),
[D-25](decisoes/d-25-cluster-temporario-para-testes.md),
[D-26](decisoes/d-26-postgresql-16.md),
[D-27](decisoes/d-27-validacao-da-d22-por-etapa.md).

## 1. Instalar o PostgreSQL 16

O projeto exige **PostgreSQL 16** (D-26). Os testes de integração recusam outra versão.

**Windows:** instale pelo instalador oficial do PostgreSQL 16. Os binários
ficam normalmente em `C:\Program Files\PostgreSQL\16\bin`, que a fixture
encontra sozinha.

**Linux (Debian/Ubuntu):** `sudo apt install postgresql-16`. Os binários ficam
em `/usr/lib/postgresql/16/bin`.

Se os binários estiverem em outro lugar, informe a pasta:

```bash
export AP_PG_BIN=/caminho/para/postgresql/16/bin        # Linux
$env:AP_PG_BIN = "D:\PostgreSQL\16\bin"                  # Windows (PowerShell)
```

## 2. Rodar os testes

```bash
uv run pytest -m "not integracao"   # rápidos, sem banco (também rodam no pre-commit)
uv run pytest                       # suíte completa, com PostgreSQL real
```

Os testes de integração criam um **cluster temporário** (D-25): `initdb` numa
pasta temporária, porta livre, escuta só em `127.0.0.1`, sem Docker. Ao final
o servidor é parado, a pasta é removida e a porta é liberada; em caso de erro,
a mensagem traz o final do log do servidor.

**Rodando como root no Linux** (CI, containers): o PostgreSQL não aceita root.
Indique um usuário do sistema para executar o servidor:

```bash
export AP_PG_EXECUTAR_COMO=postgres
```

## 3. Papéis do banco

| Papel | Login | Uso |
|---|---|---|
| `app_dono` | não | Dono de todos os objetos |
| `app_migracao` | sim | Aplica migrações (`SET ROLE app_dono`); única exceção ao fencing |
| `app_assistente` | sim | Serviço; nunca é dono de nada; sem `TRUNCATE`, `TRIGGER`, `CREATE`, `DELETE` |
| `app_retencao` | sim | Rotina de retenção; **sem isenção de fencing**; privilégios por coluna virão com `ia_bruto.chamada_ia` |

Nenhum papel é superusuário nem tem `CREATEDB`, `CREATEROLE`, `REPLICATION` ou
`BYPASSRLS`.

## 4. Instalação do banco (uma vez)

Com uma conexão de **superusuário** em autocommit, chame
`assistente_pedagogico.banco.papeis.provisionar(conexao, "assistente", senhas)`.
Cria os papéis e o banco, e pode ser repetido sem efeito colateral.

## 5. Migrações

Aplicadas só pelo procedimento de atualização, com a credencial de
`app_migracao` (variáveis `AP_MIGRACAO_*`, veja `.env.exemplo`). O serviço não
carrega essa credencial.

```bash
uv run alembic upgrade head
```

O `env.py` recusa rodar com qualquer papel que não seja `app_migracao`. Toda
migração tem `downgrade` testado (`tests/test_reversao_migracoes.py`).

## 6. Fencing por época (D-22)

- Ao iniciar, a instância obtém o advisory lock numa conexão dedicada
  (`TravaInstancia`) e, antes de qualquer recuperação, chama
  `principal.assumir_epoca()`, que só funciona com a trava e devolve o
  fencing token.
- Toda transação do serviço declara `app.epoca` (motor criado por
  `criar_motor`).
- O trigger `principal.verificar_epoca()` recusa (SQLSTATE `AP001`) escrita sem
  época ou com época vencida. `TRUNCATE` é recusado (`AP003`).

### Toda tabela nova de estado

Na migração que a cria:

```sql
REVOKE ALL ON principal.<tabela> FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON principal.<tabela> TO app_assistente;
SELECT principal.proteger_tabela_estado('principal.<tabela>');
```

O teste de catálogo (`tests/test_catalogo_fencing.py`) falha se alguma tabela
de estado ficar sem os dois triggers. Exceções exigem justificativa no próprio
teste.

## 7. Situação da validação da D-22

Conforme a [D-27](decisoes/d-27-validacao-da-d22-por-etapa.md), a D-22 está
**parcialmente validada** após a etapa 1.

| Critério | Situação |
|---|---|
| RI-1 | Concluído |
| RI-2 | Parcial: falta o privilégio por coluna da retenção (etapa de `ia_bruto.chamada_ia`) |
| RI-3 | Concluído |
| T1, T2, T3 | Concluídos |
| T4 | Pendente (etapa da mensageria) |
| T5 | Parcial: invariantes de tarefas concluídos; projeção da progressão pendente (etapa do currículo) |
