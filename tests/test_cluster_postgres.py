"""Testes do cluster PostgreSQL temporário (D-25)."""

from pathlib import Path

import pytest

from suporte.cluster_postgres import (
    ClusterPostgres,
    ErroClusterPostgres,
    cluster_temporario,
    extrair_versao_principal,
    localizar_binarios,
    porta_em_uso,
)


def test_extrai_versao_principal() -> None:
    assert extrair_versao_principal("initdb (PostgreSQL) 16.15") == 16
    assert extrair_versao_principal("initdb (PostgreSQL) 17.2 (Debian)") == 17


def test_versao_irreconhecivel_gera_erro() -> None:
    with pytest.raises(ErroClusterPostgres):
        extrair_versao_principal("algo inesperado")


def test_pasta_invalida_em_ap_pg_bin_gera_erro_claro(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AP_PG_BIN", str(tmp_path))
    with pytest.raises(ErroClusterPostgres, match="não contém initdb"):
        localizar_binarios()


@pytest.mark.integracao
def test_cluster_da_sessao_e_postgresql_16(cluster_pg: ClusterPostgres) -> None:
    with cluster_pg.conectar() as conexao:
        linha = conexao.execute("SHOW server_version_num").fetchone()
    assert linha is not None
    assert int(linha[0]) // 10000 == 16


@pytest.mark.integracao
def test_cluster_escuta_so_em_localhost(cluster_pg: ClusterPostgres) -> None:
    with cluster_pg.conectar() as conexao:
        linha = conexao.execute("SHOW listen_addresses").fetchone()
    assert linha == ("127.0.0.1",)


@pytest.mark.integracao
def test_ciclo_completo_inicia_encerra_e_limpa() -> None:
    with cluster_temporario() as cluster:
        raiz, porta = cluster.raiz, cluster.porta
        assert raiz.exists()
        assert porta_em_uso(porta)

    assert not raiz.exists(), "a pasta temporária deveria ter sido removida"
    assert not porta_em_uso(porta), "a porta deveria ter sido liberada"
