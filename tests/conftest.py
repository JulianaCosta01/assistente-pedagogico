"""Fixtures compartilhadas pelos testes."""

from collections.abc import Iterator

import pytest

from assistente_pedagogico.banco import migrar
from assistente_pedagogico.banco.papeis import PAPEL_MIGRACAO, provisionar
from suporte import bancos
from suporte.bancos import SENHAS_TESTE
from suporte.cluster_postgres import ClusterPostgres, cluster_temporario

BANCO_TESTE = "assistente_teste"
BANCO_MODELO = "assistente_modelo"


@pytest.fixture(scope="session")
def cluster_pg() -> Iterator[ClusterPostgres]:
    """Um cluster PostgreSQL 16 temporário por sessão de testes."""
    with cluster_temporario() as cluster:
        yield cluster


@pytest.fixture(scope="session")
def cluster_provisionado(cluster_pg: ClusterPostgres) -> ClusterPostgres:
    """Cluster com os papéis da aplicação e o banco de teste provisionados."""
    with cluster_pg.conectar() as conexao:
        provisionar(conexao, BANCO_TESTE, SENHAS_TESTE)
    return cluster_pg


@pytest.fixture
def banco_vazio(cluster_provisionado: ClusterPostgres) -> Iterator[str]:
    """Banco provisionado e ainda sem migrações, exclusivo do teste."""
    with bancos.banco_vazio(cluster_provisionado) as nome:
        yield nome


@pytest.fixture(scope="session")
def banco_modelo(cluster_provisionado: ClusterPostgres) -> str:
    """Banco migrado até a última revisão, usado como modelo pelos testes."""
    with cluster_provisionado.conectar() as conexao:
        provisionar(conexao, BANCO_MODELO, SENHAS_TESTE)
    migrar.aplicar(bancos.url(cluster_provisionado, PAPEL_MIGRACAO, BANCO_MODELO))
    return BANCO_MODELO


@pytest.fixture
def banco_migrado(cluster_provisionado: ClusterPostgres, banco_modelo: str) -> Iterator[str]:
    """Cópia exclusiva do banco-modelo migrado."""
    with bancos.banco_a_partir_de_modelo(cluster_provisionado, banco_modelo) as nome:
        yield nome
