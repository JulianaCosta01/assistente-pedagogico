"""Cria o controle de instância e o fencing por época (D-22).

- ``principal.controle_instancia``: uma única linha com a época monotônica.
- ``principal.assumir_epoca()``: incrementa a época; só funciona se a própria
  sessão detém o advisory lock da instância. O serviço não tem UPDATE direto
  na tabela, então não consegue fixar nem retroceder a época.
- ``principal.verificar_epoca()``: trigger que recusa (SQLSTATE AP001) toda
  escrita sem época declarada (falha fechada) ou com época diferente da atual.
  Lê a época com FOR SHARE, o que faz a troca de época esperar as transações
  em andamento. A única isenção é a sessão aberta por app_migracao
  (``session_user``, que não muda com SET ROLE).
- ``principal.proteger_tabela_estado()``: aplica a proteção a uma tabela.

Revisão: 0002
Anterior: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE principal.controle_instancia (
            id           smallint    PRIMARY KEY DEFAULT 1 CHECK (id = 1),
            epoca        bigint      NOT NULL DEFAULT 0 CHECK (epoca >= 0),
            instancia_id text,
            iniciada_em  timestamptz
        )
        """
    )
    op.execute("INSERT INTO principal.controle_instancia (id) VALUES (1)")
    op.execute("REVOKE ALL ON principal.controle_instancia FROM PUBLIC")
    op.execute("GRANT SELECT ON principal.controle_instancia TO app_assistente, app_retencao")

    op.execute(
        """
        CREATE FUNCTION principal.assumir_epoca(p_instancia text)
        RETURNS bigint
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, principal
        AS $$
        DECLARE
            nova bigint;
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_locks
                 WHERE locktype = 'advisory'
                   AND pid = pg_backend_pid()
                   AND database = (SELECT oid FROM pg_database
                                    WHERE datname = current_database())
                   AND classid = 41020 AND objid = 1 AND objsubid = 2
                   AND granted
            ) THEN
                RAISE EXCEPTION USING
                    ERRCODE = 'AP002',
                    MESSAGE = 'TRAVA_AUSENTE: a sessão não detém a trava de instância';
            END IF;

            UPDATE principal.controle_instancia
               SET epoca = epoca + 1, instancia_id = p_instancia, iniciada_em = now()
             WHERE id = 1
            RETURNING epoca INTO nova;
            RETURN nova;
        END
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION principal.assumir_epoca(text) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION principal.assumir_epoca(text) TO app_assistente")

    op.execute(
        """
        CREATE FUNCTION principal.verificar_epoca()
        RETURNS trigger
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, principal
        AS $$
        DECLARE
            declarada text;
            atual     bigint;
        BEGIN
            IF session_user = 'app_migracao' THEN
                RETURN COALESCE(NEW, OLD);
            END IF;

            declarada := current_setting('app.epoca', true);
            IF declarada IS NULL OR declarada !~ '^[0-9]{1,18}$' THEN
                RAISE EXCEPTION USING
                    ERRCODE = 'AP001',
                    MESSAGE = format('EPOCA_VENCIDA: época não declarada (tabela %s)',
                                     TG_TABLE_NAME);
            END IF;

            SELECT epoca INTO atual
              FROM principal.controle_instancia
             WHERE id = 1
               FOR SHARE;

            IF declarada::bigint <> atual THEN
                RAISE EXCEPTION USING
                    ERRCODE = 'AP001',
                    MESSAGE = format('EPOCA_VENCIDA: declarada %s, atual %s (tabela %s)',
                                     declarada, atual, TG_TABLE_NAME);
            END IF;

            RETURN COALESCE(NEW, OLD);
        END
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION principal.verificar_epoca() FROM PUBLIC")

    op.execute(
        """
        CREATE FUNCTION principal.proteger_tabela_estado(p_tabela regclass)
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
    )
    op.execute("REVOKE ALL ON FUNCTION principal.proteger_tabela_estado(regclass) FROM PUBLIC")


def downgrade() -> None:
    op.execute("DROP FUNCTION principal.proteger_tabela_estado(regclass)")
    op.execute("DROP FUNCTION principal.verificar_epoca()")
    op.execute("DROP FUNCTION principal.assumir_epoca(text)")
    op.execute("DROP TABLE principal.controle_instancia")
