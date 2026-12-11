"""Cria a tabela de tarefas com lease e época do dono (D-02, D-22).

Uma tarefa ``executando`` sempre tem ``epoca_dono`` e ``lease_ate``. Tarefas
de época anterior podem ser retomadas imediatamente, sem esperar o lease, porque
a instância antiga já não consegue gravar (fencing).

Revisão: 0005
Anterior: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE principal.tarefa (
            id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tipo               text        NOT NULL CHECK (btrim(tipo) <> ''),
            chave_idempotencia text        NOT NULL UNIQUE,
            parametros         jsonb       NOT NULL DEFAULT '{}'::jsonb,
            estado             text        NOT NULL DEFAULT 'pronta' CHECK (estado IN (
                                   'agendada', 'pronta', 'executando', 'concluida',
                                   'falhou', 'expirada', 'aguardando_professora')),
            agendada_para      timestamptz NOT NULL DEFAULT now(),
            valida_ate         timestamptz,
            epoca_dono         bigint      CHECK (epoca_dono IS NULL OR epoca_dono >= 1),
            lease_ate          timestamptz,
            tentativas         integer     NOT NULL DEFAULT 0 CHECK (tentativas >= 0),
            criada_em          timestamptz NOT NULL DEFAULT now(),
            concluida_em       timestamptz,
            erro               text,
            CHECK (estado <> 'executando' OR (epoca_dono IS NOT NULL AND lease_ate IS NOT NULL)),
            CHECK (estado <> 'concluida' OR concluida_em IS NOT NULL)
        )
        """
    )
    op.execute(
        "CREATE INDEX tarefa_disponiveis ON principal.tarefa (agendada_para, id) "
        "WHERE estado IN ('pronta', 'executando')"
    )
    op.execute("REVOKE ALL ON principal.tarefa FROM PUBLIC")
    op.execute("GRANT SELECT, INSERT, UPDATE ON principal.tarefa TO app_assistente")
    op.execute("SELECT principal.proteger_tabela_estado('principal.tarefa')")


def downgrade() -> None:
    op.execute("DROP TABLE principal.tarefa")
