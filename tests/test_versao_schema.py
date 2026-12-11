"""Testes da comparação de versão do schema (D-36, D-52)."""

import pytest
from sqlalchemy import create_engine, text

from assistente_pedagogico.banco import migrar
from assistente_pedagogico.banco.papeis import PAPEL_MIGRACAO, PAPEL_SERVICO
from assistente_pedagogico.banco.versao import comparar_versao, revisao_esperada
from suporte.bancos import url
from suporte.cluster_postgres import ClusterPostgres

pytestmark = pytest.mark.integracao


def test_revisao_esperada_e_a_ultima_migracao() -> None:
    assert revisao_esperada() == "0009"


def test_banco_atualizado_e_compativel(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    motor = create_engine(url(cluster_provisionado, PAPEL_SERVICO, banco_migrado))
    with motor.connect() as c:
        comparacao = comparar_versao(c)
    motor.dispose()
    assert comparacao.compativel
    assert comparacao.no_banco == "0009"


def test_banco_desatualizado_e_incompativel(
    cluster_provisionado: ClusterPostgres, banco_vazio: str
) -> None:
    migrar.aplicar(url(cluster_provisionado, PAPEL_MIGRACAO, banco_vazio), "0008")
    with cluster_provisionado.conectar(PAPEL_MIGRACAO, banco_vazio) as c:
        c.execute("SET ROLE app_dono")
        c.execute("GRANT SELECT ON public.alembic_version TO app_assistente")
    motor = create_engine(url(cluster_provisionado, PAPEL_SERVICO, banco_vazio))
    with motor.connect() as c:
        comparacao = comparar_versao(c)
    motor.dispose()
    assert not comparacao.compativel
    assert comparacao.no_banco == "0008"


def test_banco_sem_migracoes_e_incompativel(
    cluster_provisionado: ClusterPostgres, banco_vazio: str
) -> None:
    motor = create_engine(url(cluster_provisionado, PAPEL_SERVICO, banco_vazio))
    with motor.connect() as c:
        comparacao = comparar_versao(c)
        assert c.execute(text("SELECT 1")).scalar() == 1  # conexão segue utilizável
    motor.dispose()
    assert comparacao.no_banco is None
    assert not comparacao.compativel


def test_servico_le_mas_nao_altera_a_versao(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    import psycopg

    with (
        cluster_provisionado.conectar(PAPEL_SERVICO, banco_migrado) as c,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        c.execute("UPDATE public.alembic_version SET version_num = '9999'")
