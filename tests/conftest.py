"""Fixtures compartilhadas pelos testes."""

from collections.abc import Iterator

import pytest

from suporte.cluster_postgres import ClusterPostgres, cluster_temporario


@pytest.fixture(scope="session")
def cluster_pg() -> Iterator[ClusterPostgres]:
    """Um cluster PostgreSQL 16 temporário por sessão de testes."""
    with cluster_temporario() as cluster:
        yield cluster
