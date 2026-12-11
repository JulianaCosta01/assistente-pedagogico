"""Testes do registro de tipos de tarefa (D-29, D-30, D-31)."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from assistente_pedagogico.tarefas.repositorio import Tarefa
from assistente_pedagogico.tarefas.tipos import (
    ESPERAS_PADRAO,
    AoVencer,
    ContextoExecucao,
    Fila,
    RegistroDeTipos,
    TipoDesconhecido,
    TipoTarefa,
    criar_tarefa,
)
from suporte.cluster_postgres import ClusterPostgres
from suporte.instancias import InstanciaDeTeste


def _nada(_tarefa: Tarefa, _contexto: ContextoExecucao) -> None:
    return None


def _registro() -> RegistroDeTipos:
    registro = RegistroDeTipos()
    registro.registrar(TipoTarefa("ingestao", Fila.PESADA, _nada))
    registro.registrar(
        TipoTarefa(
            "gerar_semana",
            Fila.GERACAO,
            _nada,
            validade_padrao=timedelta(days=2),
            ao_vencer=AoVencer.CONSULTAR_PROFESSORA,
        )
    )
    registro.registrar(TipoTarefa("lembrete", Fila.INTERATIVA, _nada))
    return registro


def test_politica_padrao_e_de_quatro_execucoes() -> None:
    tipo = TipoTarefa("x", Fila.ENVIO, _nada)
    assert tipo.max_execucoes == 4
    assert tipo.esperas == ESPERAS_PADRAO
    assert (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15)) == ESPERAS_PADRAO
    assert tipo.ao_vencer is AoVencer.EXPIRAR


def test_politica_pode_ser_sobrescrita() -> None:
    tipo = TipoTarefa("x", Fila.ENVIO, _nada, max_execucoes=2, esperas=(timedelta(seconds=30),))
    assert tipo.max_execucoes == 2


@pytest.mark.parametrize(
    ("max_execucoes", "esperas"),
    [(4, ESPERAS_PADRAO[:2]), (0, ()), (1, (timedelta(minutes=1),))],
)
def test_politica_incoerente_e_recusada(max_execucoes: int, esperas: tuple[timedelta, ...]) -> None:
    with pytest.raises(ValueError, match=r"max_execucoes|uma espera"):
        TipoTarefa("x", Fila.ENVIO, _nada, max_execucoes=max_execucoes, esperas=esperas)


def test_tipo_duplicado_e_recusado() -> None:
    registro = _registro()
    with pytest.raises(ValueError, match="já registrado"):
        registro.registrar(TipoTarefa("ingestao", Fila.PESADA, _nada))


def test_tipo_desconhecido_e_recusado() -> None:
    with pytest.raises(TipoDesconhecido):
        _registro().obter("inexistente")


def test_tipos_agrupados_por_fila_e_acao() -> None:
    registro = _registro()
    assert registro.tipos_da_fila(Fila.PESADA) == ["ingestao"]
    assert registro.tipos_da_fila(Fila.ENVIO) == []
    assert registro.tipos_por_acao_ao_vencer(AoVencer.CONSULTAR_PROFESSORA) == ["gerar_semana"]
    assert registro.tipos_por_acao_ao_vencer(AoVencer.EXPIRAR) == ["ingestao", "lembrete"]


@pytest.fixture
def instancia(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> Iterator[InstanciaDeTeste]:
    i = InstanciaDeTeste(cluster_provisionado, banco_migrado, "a")
    i.iniciar()
    yield i
    i.encerrar()


@pytest.mark.integracao
def test_criar_tarefa_recusa_tipo_nao_registrado(instancia: InstanciaDeTeste) -> None:
    with instancia.motor.begin() as c, pytest.raises(TipoDesconhecido):
        criar_tarefa(c, _registro(), "inexistente", "k1")
    with instancia.motor.connect() as c:
        assert c.execute(text("SELECT count(*) FROM principal.tarefa")).scalar() == 0


@pytest.mark.integracao
def test_validade_padrao_conta_do_horario_agendado(instancia: InstanciaDeTeste) -> None:
    agendada = datetime(2027, 3, 5, 17, 0, tzinfo=UTC)
    with instancia.motor.begin() as c:
        tarefa_id = criar_tarefa(c, _registro(), "gerar_semana", "k1", agendada_para=agendada)
        valida_ate = c.execute(
            text("SELECT valida_ate FROM principal.tarefa WHERE id = :id"), {"id": tarefa_id}
        ).scalar_one()
    assert valida_ate == agendada + timedelta(days=2)


@pytest.mark.integracao
def test_tipo_sem_validade_padrao_nao_vence(instancia: InstanciaDeTeste) -> None:
    with instancia.motor.begin() as c:
        tarefa_id = criar_tarefa(c, _registro(), "ingestao", "k1")
        valida_ate = c.execute(
            text("SELECT valida_ate FROM principal.tarefa WHERE id = :id"), {"id": tarefa_id}
        ).scalar_one()
    assert valida_ate is None
