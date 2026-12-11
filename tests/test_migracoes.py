"""Testes do procedimento de migração."""

import pytest

from assistente_pedagogico.banco import migrar
from assistente_pedagogico.banco.papeis import PAPEL_DONO, PAPEL_MIGRACAO, PAPEL_SERVICO
from suporte.bancos import url
from suporte.cluster_postgres import ClusterPostgres

pytestmark = pytest.mark.integracao


def _dono_do_schema(cluster: ClusterPostgres, banco: str, schema: str) -> str | None:
    with cluster.conectar(banco=banco) as c:
        linha = c.execute(
            "SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname = %s", (schema,)
        ).fetchone()
    return None if linha is None else str(linha[0])


def test_migracao_cria_schema_principal_do_dono(
    cluster_provisionado: ClusterPostgres, banco_vazio: str
) -> None:
    migrar.aplicar(url(cluster_provisionado, PAPEL_MIGRACAO, banco_vazio))

    assert _dono_do_schema(cluster_provisionado, banco_vazio, "principal") == PAPEL_DONO


def test_tabela_de_versao_pertence_ao_dono(
    cluster_provisionado: ClusterPostgres, banco_vazio: str
) -> None:
    migrar.aplicar(url(cluster_provisionado, PAPEL_MIGRACAO, banco_vazio))

    with cluster_provisionado.conectar(banco=banco_vazio) as c:
        dono = c.execute(
            "SELECT tableowner FROM pg_tables WHERE tablename = 'alembic_version'"
        ).fetchone()
    assert dono == (PAPEL_DONO,)


@pytest.mark.parametrize("papel", [PAPEL_SERVICO, "superusuario_teste"])
def test_migracao_recusa_outro_papel(
    cluster_provisionado: ClusterPostgres, banco_vazio: str, papel: str
) -> None:
    with pytest.raises(RuntimeError, match="app_migracao"):
        migrar.aplicar(url(cluster_provisionado, papel, banco_vazio))

    assert _dono_do_schema(cluster_provisionado, banco_vazio, "principal") is None


def test_reversao_remove_o_schema(cluster_provisionado: ClusterPostgres, banco_vazio: str) -> None:
    endereco = url(cluster_provisionado, PAPEL_MIGRACAO, banco_vazio)
    migrar.aplicar(endereco)
    migrar.reverter(endereco, "base")

    assert _dono_do_schema(cluster_provisionado, banco_vazio, "principal") is None
