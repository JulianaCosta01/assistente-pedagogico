"""Cria o schema principal, pertencente ao dono.

Revisão: 0001
Anterior: nenhuma
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA principal AUTHORIZATION app_dono")
    op.execute("REVOKE ALL ON SCHEMA principal FROM PUBLIC")
    op.execute("GRANT USAGE ON SCHEMA principal TO app_assistente, app_retencao")


def downgrade() -> None:
    op.execute("DROP SCHEMA principal")
