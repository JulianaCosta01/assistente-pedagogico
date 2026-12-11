"""Fixtures compartilhadas pelos testes."""

from collections.abc import Iterator

import pytest
from pydantic import SecretStr

from assistente_pedagogico.banco.papeis import SenhasPapeis, provisionar
from suporte.cluster_postgres import ClusterPostgres, cluster_temporario

BANCO_TESTE = "assistente_teste"

# Senhas fictícias, válidas só no cluster temporário (autenticação trust).
SENHAS_TESTE = SenhasPapeis(
    migracao=SecretStr("migracao-ficticia"),
    servico=SecretStr("servico-ficticio"),
    retencao=SecretStr("retencao-ficticia"),
)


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
