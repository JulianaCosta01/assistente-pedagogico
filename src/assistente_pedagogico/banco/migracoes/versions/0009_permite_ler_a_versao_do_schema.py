"""Permite ao serviço ler a versão do schema (D-36, D-52).

Revisão: 0009
Anterior: 0008
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT SELECT ON public.alembic_version TO app_assistente")


def downgrade() -> None:
    op.execute("REVOKE SELECT ON public.alembic_version FROM app_assistente")
