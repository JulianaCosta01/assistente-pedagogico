"""Testes do bloqueio de TRUNCATE nas tabelas de estado (RI-1)."""

import psycopg
import pytest

from assistente_pedagogico.banco.epoca import SQLSTATE_TRUNCATE_PROIBIDO
from assistente_pedagogico.banco.papeis import PAPEL_MIGRACAO
from suporte.bancos import criar_tabela_protegida
from suporte.cluster_postgres import ClusterPostgres

pytestmark = pytest.mark.integracao


def _truncar(conexao: psycopg.Connection, tabela: str) -> None:
    conexao.execute(f"TRUNCATE {tabela}")


def test_truncate_recusado_ate_para_superusuario(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    tabela = criar_tabela_protegida(cluster_provisionado, banco_migrado)
    with (
        cluster_provisionado.conectar(banco=banco_migrado) as c,
        pytest.raises(psycopg.Error) as erro,
    ):
        _truncar(c, tabela)
    assert erro.value.sqlstate == SQLSTATE_TRUNCATE_PROIBIDO


def test_controle_de_instancia_nao_pode_ser_truncado(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    with cluster_provisionado.conectar(banco=banco_migrado) as c:
        with pytest.raises(psycopg.Error) as erro:
            _truncar(c, "principal.controle_instancia")
        assert erro.value.sqlstate == SQLSTATE_TRUNCATE_PROIBIDO
        assert c.execute("SELECT count(*) FROM principal.controle_instancia").fetchone() == (1,)


def test_sessao_de_migracao_pode_truncar(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    tabela = criar_tabela_protegida(cluster_provisionado, banco_migrado)
    with cluster_provisionado.conectar(PAPEL_MIGRACAO, banco_migrado) as c:
        c.execute("SET ROLE app_dono")
        _truncar(c, tabela)
