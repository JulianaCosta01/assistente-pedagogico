"""Bloqueia TRUNCATE nas tabelas de estado (D-22, RI-1).

TRUNCATE não dispara triggers de linha, então escaparia do fencing. Um trigger
de instrução BEFORE TRUNCATE recusa a operação (SQLSTATE AP003) para qualquer
sessão, inclusive de superusuário, exceto a sessão de migração.

``proteger_tabela_estado()`` passa a aplicar os dois triggers. A tabela
``controle_instancia`` (a própria cerca) recebe o bloqueio de TRUNCATE.

Revisão: 0003
Anterior: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

_PROTEGER_SO_FENCING = """
CREATE OR REPLACE FUNCTION principal.proteger_tabela_estado(p_tabela regclass)
RETURNS void
LANGUAGE plpgsql
SET search_path = pg_catalog, principal
AS $$
BEGIN
    EXECUTE format(
        'CREATE TRIGGER fencing_epoca BEFORE INSERT OR UPDATE OR DELETE ON %s '
        'FOR EACH ROW EXECUTE FUNCTION principal.verificar_epoca()',
        p_tabela);
END
$$
"""

_PROTEGER_COMPLETO = """
CREATE OR REPLACE FUNCTION principal.proteger_tabela_estado(p_tabela regclass)
RETURNS void
LANGUAGE plpgsql
SET search_path = pg_catalog, principal
AS $$
BEGIN
    EXECUTE format(
        'CREATE TRIGGER fencing_epoca BEFORE INSERT OR UPDATE OR DELETE ON %s '
        'FOR EACH ROW EXECUTE FUNCTION principal.verificar_epoca()',
        p_tabela);
    EXECUTE format(
        'CREATE TRIGGER bloqueio_truncate BEFORE TRUNCATE ON %s '
        'FOR EACH STATEMENT EXECUTE FUNCTION principal.bloquear_truncate()',
        p_tabela);
END
$$
"""


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION principal.bloquear_truncate()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog, principal
        AS $$
        BEGIN
            IF session_user = 'app_migracao' THEN
                RETURN NULL;
            END IF;
            RAISE EXCEPTION USING
                ERRCODE = 'AP003',
                MESSAGE = format('TRUNCATE_PROIBIDO: tabela de estado %s', TG_TABLE_NAME);
        END
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION principal.bloquear_truncate() FROM PUBLIC")
    op.execute(_PROTEGER_COMPLETO)
    op.execute(
        "CREATE TRIGGER bloqueio_truncate BEFORE TRUNCATE ON principal.controle_instancia "
        "FOR EACH STATEMENT EXECUTE FUNCTION principal.bloquear_truncate()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER bloqueio_truncate ON principal.controle_instancia")
    op.execute(_PROTEGER_SO_FENCING)
    op.execute("DROP FUNCTION principal.bloquear_truncate()")
