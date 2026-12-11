"""Adiciona o contador de travamentos às tarefas (D-35).

Incrementado só na recuperação de tarefa deixada em ``executando`` por uma
instância anterior (encerramento abrupto). Com 2, a tarefa vai para quarentena.

Revisão: 0007
Anterior: 0006
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE principal.tarefa "
        "ADD COLUMN travamentos integer NOT NULL DEFAULT 0 CHECK (travamentos >= 0)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE principal.tarefa DROP COLUMN travamentos")
