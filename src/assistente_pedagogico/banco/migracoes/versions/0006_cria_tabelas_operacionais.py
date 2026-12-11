"""Cria as tabelas operacionais: heartbeat, incidente e alerta (D-32, D-33).

Tabelas operacionais, sem dados pedagógicos. Todas protegidas pelo fencing.

Revisão: 0006
Anterior: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

PERMISSOES = {
    "heartbeat_componente": "SELECT, INSERT, UPDATE",
    "incidente": "SELECT, INSERT",
    "alerta": "SELECT, INSERT, UPDATE",
}


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE principal.heartbeat_componente (
            componente    text        PRIMARY KEY CHECK (btrim(componente) <> ''),
            epoca         bigint      NOT NULL CHECK (epoca >= 1),
            atualizado_em timestamptz NOT NULL DEFAULT now(),
            detalhe       jsonb       NOT NULL DEFAULT '{}'::jsonb
        )
        """
    )
    op.execute(
        """
        CREATE TABLE principal.incidente (
            id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tipo        text        NOT NULL CHECK (btrim(tipo) <> ''),
            componente  text,
            epoca       bigint,
            detalhe     jsonb       NOT NULL DEFAULT '{}'::jsonb,
            ocorrido_em timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE principal.alerta (
            id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            chave       text        NOT NULL CHECK (btrim(chave) <> ''),
            gravidade   text        NOT NULL CHECK (gravidade IN ('critico', 'aviso')),
            resumo      text        NOT NULL CHECK (btrim(resumo) <> ''),
            primeira_em timestamptz NOT NULL DEFAULT now(),
            ultima_em   timestamptz NOT NULL DEFAULT now(),
            ocorrencias integer     NOT NULL DEFAULT 1 CHECK (ocorrencias >= 1),
            entregue_em timestamptz
        )
        """
    )
    op.execute("CREATE INDEX alerta_por_chave ON principal.alerta (chave, ultima_em DESC)")

    for tabela, permissoes in PERMISSOES.items():
        op.execute(f"REVOKE ALL ON principal.{tabela} FROM PUBLIC")
        op.execute(f"GRANT {permissoes} ON principal.{tabela} TO app_assistente")
        op.execute(f"SELECT principal.proteger_tabela_estado('principal.{tabela}')")


def downgrade() -> None:
    for tabela in reversed(list(PERMISSOES)):
        op.execute(f"DROP TABLE principal.{tabela}")
