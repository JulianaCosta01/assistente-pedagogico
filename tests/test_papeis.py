"""Testes do provisionamento dos papéis do banco."""

import psycopg
import pytest

from assistente_pedagogico.banco.papeis import (
    PAPEIS_COM_LOGIN,
    PAPEL_DONO,
    PAPEL_MIGRACAO,
    PAPEL_RETENCAO,
    PAPEL_SERVICO,
    provisionar,
)
from conftest import BANCO_TESTE
from suporte.bancos import SENHAS_TESTE
from suporte.cluster_postgres import ClusterPostgres

pytestmark = pytest.mark.integracao

TODOS = (PAPEL_DONO, *PAPEIS_COM_LOGIN)


def _atributos(cluster: ClusterPostgres, papel: str) -> dict[str, bool]:
    with cluster.conectar() as c:
        linha = c.execute(
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls, "
            "rolcanlogin, rolinherit FROM pg_roles WHERE rolname = %s",
            (papel,),
        ).fetchone()
    assert linha is not None, f"papel {papel} não existe"
    nomes = ("super", "createdb", "createrole", "replication", "bypassrls", "login", "inherit")
    return dict(zip(nomes, linha, strict=True))


@pytest.mark.parametrize("papel", TODOS)
def test_nenhum_papel_tem_privilegio_de_administracao(
    cluster_provisionado: ClusterPostgres, papel: str
) -> None:
    atributos = _atributos(cluster_provisionado, papel)
    for nome in ("super", "createdb", "createrole", "replication", "bypassrls"):
        assert atributos[nome] is False, f"{papel} não deveria ter {nome}"


def test_dono_nao_faz_login(cluster_provisionado: ClusterPostgres) -> None:
    assert _atributos(cluster_provisionado, PAPEL_DONO)["login"] is False
    with pytest.raises(psycopg.OperationalError, match="not permitted to log in"):
        cluster_provisionado.conectar(PAPEL_DONO, BANCO_TESTE)


@pytest.mark.parametrize("papel", PAPEIS_COM_LOGIN)
def test_papeis_de_aplicacao_fazem_login(cluster_provisionado: ClusterPostgres, papel: str) -> None:
    with cluster_provisionado.conectar(papel, BANCO_TESTE) as c:
        assert c.execute("SELECT current_user").fetchone() == (papel,)


def test_somente_migracao_pode_assumir_o_dono(cluster_provisionado: ClusterPostgres) -> None:
    with cluster_provisionado.conectar() as c:
        membros = c.execute(
            "SELECT m.rolname, a.set_option, a.inherit_option FROM pg_auth_members a "
            "JOIN pg_roles r ON r.oid = a.roleid JOIN pg_roles m ON m.oid = a.member "
            "WHERE r.rolname = %s",
            (PAPEL_DONO,),
        ).fetchall()
    assert membros == [(PAPEL_MIGRACAO, True, False)]


@pytest.mark.parametrize("papel", [PAPEL_SERVICO, PAPEL_RETENCAO])
def test_servico_e_retencao_nao_assumem_o_dono(
    cluster_provisionado: ClusterPostgres, papel: str
) -> None:
    with (
        cluster_provisionado.conectar(papel, BANCO_TESTE) as c,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        c.execute(f"SET ROLE {PAPEL_DONO}")


def test_banco_pertence_ao_dono(cluster_provisionado: ClusterPostgres) -> None:
    with cluster_provisionado.conectar() as c:
        dono = c.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = %s", (BANCO_TESTE,)
        ).fetchone()
    assert dono == (PAPEL_DONO,)


def test_servico_nao_cria_objetos_no_schema_public(cluster_provisionado: ClusterPostgres) -> None:
    with (
        cluster_provisionado.conectar(PAPEL_SERVICO, BANCO_TESTE) as c,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        c.execute("CREATE TABLE public.intrusa (id int)")


def test_servico_nao_cria_tabela_temporaria(cluster_provisionado: ClusterPostgres) -> None:
    with (
        cluster_provisionado.conectar(PAPEL_SERVICO, BANCO_TESTE) as c,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        c.execute("CREATE TEMP TABLE temporaria (id int)")


def test_conexao_do_servico_sem_timeout_de_inatividade(
    cluster_provisionado: ClusterPostgres,
) -> None:
    with cluster_provisionado.conectar(PAPEL_SERVICO, BANCO_TESTE) as c:
        assert c.execute("SHOW idle_session_timeout").fetchone() == ("0",)


def test_provisionamento_e_idempotente(cluster_provisionado: ClusterPostgres) -> None:
    with cluster_provisionado.conectar() as c:
        provisionar(c, BANCO_TESTE, SENHAS_TESTE)
    test_somente_migracao_pode_assumir_o_dono(cluster_provisionado)


def test_provisionamento_exige_autocommit(cluster_provisionado: ClusterPostgres) -> None:
    with (
        psycopg.connect(cluster_provisionado.dsn()) as c,
        pytest.raises(ValueError, match="autocommit"),
    ):
        provisionar(c, BANCO_TESTE, SENHAS_TESTE)
