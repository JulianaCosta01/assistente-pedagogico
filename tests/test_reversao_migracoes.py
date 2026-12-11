"""Toda migração tem downgrade implementado e testado (D-17)."""

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

from assistente_pedagogico.banco import migrar
from assistente_pedagogico.banco.papeis import PAPEL_MIGRACAO
from suporte.bancos import url
from suporte.cluster_postgres import ClusterPostgres

pytestmark = pytest.mark.integracao


def _revisoes_em_ordem() -> list[str]:
    config = Config()
    config.set_main_option("script_location", str(migrar.PASTA_MIGRACOES))
    roteiro = ScriptDirectory.from_config(config)
    return [r.revision for r in reversed(list(roteiro.walk_revisions()))]


def _objetos_da_aplicacao(cluster: ClusterPostgres, banco: str) -> list[tuple[str, str]]:
    with cluster.conectar(banco=banco) as c:
        return [
            (str(tipo), str(nome))
            for tipo, nome in c.execute(
                """
                SELECT 'schema', nspname FROM pg_namespace WHERE nspname = 'principal'
                UNION ALL
                SELECT 'tabela', c.relname FROM pg_class c
                  JOIN pg_namespace n ON n.oid = c.relnamespace
                 WHERE n.nspname = 'principal'
                UNION ALL
                SELECT 'funcao', p.proname FROM pg_proc p
                  JOIN pg_namespace n ON n.oid = p.pronamespace
                 WHERE n.nspname = 'principal'
                 ORDER BY 1, 2
                """
            ).fetchall()
        ]


def test_revisoes_formam_cadeia_linear() -> None:
    revisoes = _revisoes_em_ordem()
    assert revisoes == sorted(revisoes), "revisões fora de ordem ou com ramificação"
    assert revisoes[0] == "0001"


def test_ciclo_completo_sobe_desce_e_sobe(
    cluster_provisionado: ClusterPostgres, banco_vazio: str
) -> None:
    endereco = url(cluster_provisionado, PAPEL_MIGRACAO, banco_vazio)
    migrar.aplicar(endereco)
    assert _objetos_da_aplicacao(cluster_provisionado, banco_vazio) != []

    migrar.reverter(endereco, "base")
    assert _objetos_da_aplicacao(cluster_provisionado, banco_vazio) == []

    migrar.aplicar(endereco)
    assert _objetos_da_aplicacao(cluster_provisionado, banco_vazio) != []


def test_cada_migracao_sobe_desce_e_sobe_de_novo(
    cluster_provisionado: ClusterPostgres, banco_vazio: str
) -> None:
    endereco = url(cluster_provisionado, PAPEL_MIGRACAO, banco_vazio)
    anterior = "base"
    for revisao in _revisoes_em_ordem():
        migrar.aplicar(endereco, revisao)
        depois_de_subir = _objetos_da_aplicacao(cluster_provisionado, banco_vazio)

        migrar.reverter(endereco, anterior)
        migrar.aplicar(endereco, revisao)

        assert _objetos_da_aplicacao(cluster_provisionado, banco_vazio) == depois_de_subir, (
            f"a revisão {revisao} não volta ao mesmo estado após reverter e reaplicar"
        )
        anterior = revisao
