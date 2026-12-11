"""Cria os agendamentos recorrentes (arquitetura, seção 8; D-39).

Cada agendamento gera uma tarefa por ocorrência, com chave idempotente.
Ocorrências contam a partir de ``referencia``; ``ultima_materializada`` marca a
última ocorrência já transformada em tarefa.

Revisão: 0008
Anterior: 0007
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE principal.agendamento_recorrente (
            id                   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            nome                 text        NOT NULL UNIQUE CHECK (btrim(nome) <> ''),
            tipo                 text        NOT NULL CHECK (btrim(tipo) <> ''),
            dias_semana          smallint[]  NOT NULL CHECK (
                                     cardinality(dias_semana) > 0
                                     AND dias_semana <@ ARRAY[1, 2, 3, 4, 5, 6, 7]::smallint[]),
            hora                 time        NOT NULL,
            fuso                 text        NOT NULL DEFAULT 'America/Sao_Paulo',
            parametros           jsonb       NOT NULL DEFAULT '{}'::jsonb,
            ativo                boolean     NOT NULL DEFAULT true,
            referencia           timestamptz NOT NULL DEFAULT now(),
            ultima_materializada timestamptz,
            criado_em            timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "COMMENT ON COLUMN principal.agendamento_recorrente.dias_semana IS "
        "'ISO 8601: 1 = segunda-feira, 7 = domingo'"
    )
    op.execute("REVOKE ALL ON principal.agendamento_recorrente FROM PUBLIC")
    op.execute("GRANT SELECT, INSERT, UPDATE ON principal.agendamento_recorrente TO app_assistente")
    op.execute("SELECT principal.proteger_tabela_estado('principal.agendamento_recorrente')")


def downgrade() -> None:
    op.execute("DROP TABLE principal.agendamento_recorrente")
