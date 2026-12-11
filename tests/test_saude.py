"""Testes dos indicadores de saúde (somente leitura)."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from assistente_pedagogico.operacao.registros import (
    Gravidade,
    registrar_alerta,
    registrar_heartbeat,
    registrar_incidente,
)
from assistente_pedagogico.operacao.saude import coletar_saude
from assistente_pedagogico.tarefas import repositorio
from assistente_pedagogico.tarefas.tipos import Fila, RegistroDeTipos, TipoTarefa
from suporte.cluster_postgres import ClusterPostgres
from suporte.instancias import InstanciaDeTeste

pytestmark = pytest.mark.integracao


@pytest.fixture
def instancia(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> Iterator[InstanciaDeTeste]:
    i = InstanciaDeTeste(cluster_provisionado, banco_migrado, "saude")
    i.iniciar()
    yield i
    i.encerrar()


def _registro() -> RegistroDeTipos:
    registro = RegistroDeTipos()
    registro.registrar(TipoTarefa("gerar", Fila.GERACAO, lambda _t, _c: None))
    return registro


def test_banco_recem_migrado(instancia: InstanciaDeTeste) -> None:
    with instancia.motor.connect() as c:
        saude = coletar_saude(c)
    assert saude["instancia"]["epoca"] == instancia.token
    assert saude["instancia"]["instancia_id"] == "saude"
    assert saude["tarefas"]["abertas_por_tipo"] == {}
    assert saude["tarefas"]["pronta_mais_antiga_s"] is None
    assert saude["heartbeats"] == []
    json.dumps(saude)  # serializável


def test_indicadores_preenchidos(instancia: InstanciaDeTeste) -> None:
    passado = datetime.now(UTC) - timedelta(minutes=10)
    with instancia.motor.begin() as c:
        repositorio.criar(c, "gerar", "g1", agendada_para=passado)
        repositorio.criar(c, "gerar", "g2")
        repositorio.criar(c, "outro", "o1")
        falha = repositorio.criar(c, "outro", "o2")
        quarentena = repositorio.criar(c, "outro", "o3")
        c.execute(
            text("UPDATE principal.tarefa SET estado = 'falhou', erro = :e WHERE id = :id"),
            [
                {"id": falha, "e": "erro comum"},
                {"id": quarentena, "e": repositorio.MOTIVO_QUARENTENA},
            ],
        )
        registrar_heartbeat(c, "agendador", instancia.token)
        registrar_alerta(c, "teste", Gravidade.AVISO, "alerta de teste", timedelta(hours=1))
    registrar_incidente(instancia.motor, "travamento", "geracao", instancia.token)

    with instancia.motor.connect() as c:
        c.exec_driver_sql("SET TRANSACTION READ ONLY")
        saude = coletar_saude(c, _registro())

    tarefas = saude["tarefas"]
    assert tarefas["abertas_por_tipo"] == {"gerar": {"pronta": 2}, "outro": {"pronta": 1}}
    assert tarefas["abertas_por_fila"] == {"geracao": {"pronta": 2}, "desconhecida": {"pronta": 1}}
    assert tarefas["pronta_mais_antiga_s"] >= 590
    assert (tarefas["falhou"], tarefas["quarentena"]) == (1, 1)
    assert saude["incidentes_24h"] == {"travamento": 1}
    assert [h["componente"] for h in saude["heartbeats"]] == ["agendador"]
    assert saude["heartbeats"][0]["idade_s"] >= 0
    assert [a["chave"] for a in saude["alertas_nao_entregues"]] == ["teste"]
    json.dumps(saude)
