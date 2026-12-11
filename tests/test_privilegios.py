"""Privilégios dos papéis do banco (critérios RI-1 e RI-2 da D-22, parte da etapa 1)."""

import psycopg
import pytest

from assistente_pedagogico.banco.epoca import SQLSTATE_EPOCA_VENCIDA
from assistente_pedagogico.banco.papeis import (
    PAPEL_DONO,
    PAPEL_MIGRACAO,
    PAPEL_RETENCAO,
    PAPEL_SERVICO,
)
from suporte.cluster_postgres import ClusterPostgres

pytestmark = pytest.mark.integracao

TABELA_REAL = "principal.tarefa"

OPERACOES_PROIBIDAS_RI1 = {
    "desativar_trigger": f"ALTER TABLE {TABELA_REAL} DISABLE TRIGGER fencing_epoca",
    "desativar_todos_triggers": f"ALTER TABLE {TABELA_REAL} DISABLE TRIGGER ALL",
    "truncate": f"TRUNCATE {TABELA_REAL}",
    "drop": f"DROP TABLE {TABELA_REAL}",
    "alter": f"ALTER TABLE {TABELA_REAL} ADD COLUMN intrusa int",
    "create": "CREATE TABLE principal.intrusa (id int)",
    "replication_role": "SET session_replication_role = replica",
    "assumir_migracao": f"SET ROLE {PAPEL_MIGRACAO}",
    "assumir_dono": f"SET ROLE {PAPEL_DONO}",
    "trocar_funcao": "CREATE OR REPLACE FUNCTION principal.verificar_epoca() "
    "RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END $$",
}


@pytest.mark.parametrize("papel", [PAPEL_SERVICO, PAPEL_RETENCAO])
@pytest.mark.parametrize("operacao", sorted(OPERACOES_PROIBIDAS_RI1))
def test_ri1_operacoes_que_desligariam_a_protecao_falham(
    cluster_provisionado: ClusterPostgres, banco_migrado: str, papel: str, operacao: str
) -> None:
    with (
        cluster_provisionado.conectar(papel, banco_migrado) as c,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        c.execute(OPERACOES_PROIBIDAS_RI1[operacao])


@pytest.mark.parametrize("papel", [PAPEL_SERVICO, PAPEL_RETENCAO])
def test_ri1_papeis_de_execucao_nao_sao_donos_de_nada(
    cluster_provisionado: ClusterPostgres, banco_migrado: str, papel: str
) -> None:
    with cluster_provisionado.conectar(banco=banco_migrado) as c:
        objetos = c.execute(
            "SELECT relname FROM pg_class WHERE pg_get_userbyid(relowner) = %s "
            "UNION ALL SELECT nspname FROM pg_namespace WHERE pg_get_userbyid(nspowner) = %s "
            "UNION ALL SELECT proname FROM pg_proc WHERE pg_get_userbyid(proowner) = %s",
            (papel, papel, papel),
        ).fetchall()
    assert objetos == []


def test_ri1_servico_sem_truncate_trigger_references_em_nenhuma_tabela(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    with cluster_provisionado.conectar(banco=banco_migrado) as c:
        concedidos = c.execute(
            """
            SELECT c.relname, p.privilegio
              FROM pg_class c
              JOIN pg_namespace n ON n.oid = c.relnamespace
             CROSS JOIN unnest(ARRAY['TRUNCATE', 'TRIGGER', 'REFERENCES', 'DELETE'])
                        AS p(privilegio)
             WHERE n.nspname = 'principal' AND c.relkind = 'r'
               AND has_table_privilege(%s, c.oid, p.privilegio)
            """,
            (PAPEL_SERVICO,),
        ).fetchall()
    # DELETE não é concedido em nenhuma tabela da etapa 1 (registros são desativados).
    assert concedidos == []


def test_ri2_retencao_sem_privilegio_de_escrita_por_enquanto(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    """Privilégios por coluna entram com ia_bruto.chamada_ia (D-27)."""
    with cluster_provisionado.conectar(banco=banco_migrado) as c:
        por_tabela = c.execute(
            """
            SELECT c.relname, p.privilegio
              FROM pg_class c
              JOIN pg_namespace n ON n.oid = c.relnamespace
             CROSS JOIN unnest(ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE']) AS p(privilegio)
             WHERE n.nspname = 'principal' AND c.relkind = 'r'
               AND has_table_privilege(%s, c.oid, p.privilegio)
            """,
            (PAPEL_RETENCAO,),
        ).fetchall()
        por_coluna = c.execute(
            """
            SELECT c.relname, p.privilegio
              FROM pg_class c
              JOIN pg_namespace n ON n.oid = c.relnamespace
             CROSS JOIN unnest(ARRAY['INSERT', 'UPDATE']) AS p(privilegio)
             WHERE n.nspname = 'principal' AND c.relkind = 'r'
               AND has_any_column_privilege(%s, c.oid, p.privilegio)
            """,
            (PAPEL_RETENCAO,),
        ).fetchall()
    assert por_tabela == []
    assert por_coluna == []


def test_ri2_superusuario_nao_e_isento_do_fencing(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    """A isenção é exclusiva da sessão aberta por app_migracao, não de superusuário."""
    with cluster_provisionado.conectar(banco=banco_migrado) as c:
        with pytest.raises(psycopg.Error) as erro:
            c.execute(
                f"INSERT INTO {TABELA_REAL} (tipo, chave_idempotencia) VALUES ('x', 'y')"  # noqa: S608
            )
        assert erro.value.sqlstate == SQLSTATE_EPOCA_VENCIDA


def test_ri2_isencao_nao_e_obtida_por_set_role(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    """Assumir o dono (que tem todos os privilégios) não dá a isenção:
    session_user continua sendo quem abriu a sessão."""
    with cluster_provisionado.conectar(banco=banco_migrado) as c:
        c.execute(f"SET ROLE {PAPEL_DONO}")
        assert c.execute("SELECT current_user").fetchone() == (PAPEL_DONO,)
        with pytest.raises(psycopg.Error) as erro:
            c.execute(
                f"INSERT INTO {TABELA_REAL} (tipo, chave_idempotencia) VALUES ('x', 'y')"  # noqa: S608
            )
        assert erro.value.sqlstate == SQLSTATE_EPOCA_VENCIDA
