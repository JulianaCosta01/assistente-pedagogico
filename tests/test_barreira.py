"""Testes da barreira entre a recuperação e os workers (D-40, D-43)."""

import threading
from collections.abc import Iterator
from datetime import timedelta

import pytest
from sqlalchemy import Connection, text

from assistente_pedagogico.operacao.barreira import BarreiraDeRecuperacao, codigo_da_falha
from assistente_pedagogico.operacao.batimentos import Batimentos
from assistente_pedagogico.operacao.inicializacao import CodigoSaida
from assistente_pedagogico.operacao.recuperacao import (
    FalhaNaRecuperacao,
    ProcedimentoDeRecuperacao,
    recuperacao_padrao,
)
from assistente_pedagogico.tarefas.tipos import Fila, RegistroDeTipos, TipoTarefa, criar_tarefa
from assistente_pedagogico.tarefas.workers import ConjuntoDeWorkers
from suporte.cluster_postgres import ClusterPostgres
from suporte.instancias import InstanciaDeTeste

pytestmark = pytest.mark.integracao


@pytest.fixture
def instancia(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> Iterator[InstanciaDeTeste]:
    i = InstanciaDeTeste(cluster_provisionado, banco_migrado, "a")
    i.iniciar()
    yield i
    i.encerrar()


def _registro_com_tipo(executadas: list[int]) -> RegistroDeTipos:
    registro = RegistroDeTipos()
    registro.registrar(TipoTarefa("ok", Fila.INTERATIVA, lambda t, _c: executadas.append(t.id)))
    return registro


def _quebra(_c: Connection, _e: int, _r: RegistroDeTipos) -> None:
    raise RuntimeError("banco instável")


def test_fabrica_so_e_chamada_depois_da_recuperacao(instancia: InstanciaDeTeste) -> None:
    ordem: list[str] = []
    recuperacao = recuperacao_padrao()
    recuperacao.acrescentar(
        ProcedimentoDeRecuperacao("marca", lambda _c, _e, _r: ordem.append("recuperou"))
    )
    barreira = BarreiraDeRecuperacao(
        recuperacao, instancia.motor, instancia.token, RegistroDeTipos()
    )

    def fabricar() -> str:
        ordem.append("workers")
        return "conjunto"

    resultado = barreira.atravessar(fabricar)
    assert ordem == ["recuperou", "workers"]
    assert resultado == "conjunto"
    assert barreira.liberada


def test_recuperacao_que_falha_impede_os_workers(instancia: InstanciaDeTeste) -> None:
    """Cuidado obrigatório 1: se a recuperação falhar, os workers não iniciam."""
    executadas: list[int] = []
    registro = _registro_com_tipo(executadas)
    with instancia.motor.begin() as c:
        tarefa_id = criar_tarefa(c, registro, "ok", "pendente")

    recuperacao = recuperacao_padrao()
    recuperacao.acrescentar(ProcedimentoDeRecuperacao("quebra", _quebra))
    barreira = BarreiraDeRecuperacao(recuperacao, instancia.motor, instancia.token, registro)
    fabricados: list[ConjuntoDeWorkers] = []

    def fabricar() -> ConjuntoDeWorkers:
        conjunto = ConjuntoDeWorkers(
            registro,
            instancia.motor,
            instancia.token,
            Batimentos(),
            lambda _f, _e: None,
            dict.fromkeys(Fila, 0.01),
            timedelta(minutes=20),
        )
        fabricados.append(conjunto)
        conjunto.iniciar()
        return conjunto

    threads_antes = threading.active_count()
    with pytest.raises(FalhaNaRecuperacao) as erro:
        barreira.atravessar(fabricar)

    assert fabricados == []
    assert not barreira.liberada
    assert threading.active_count() == threads_antes
    assert codigo_da_falha(erro.value) is CodigoSaida.FALHA_NA_RECUPERACAO
    assert executadas == []
    with instancia.motor.connect() as c:
        estado = c.execute(
            text("SELECT estado, tentativas FROM principal.tarefa WHERE id = :id"),
            {"id": tarefa_id},
        ).one()
    assert tuple(estado) == ("pronta", 0), "nenhuma tarefa pode ter sido reivindicada"


def test_epoca_vencida_na_recuperacao_e_codigo_21(
    instancia: InstanciaDeTeste, cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    instancia.trava.liberar()
    nova = InstanciaDeTeste(cluster_provisionado, banco_migrado, "b")
    nova.iniciar()
    try:
        recuperacao = recuperacao_padrao()

        def escreve(c: Connection, _e: int, _r: RegistroDeTipos) -> None:
            c.execute(
                text("INSERT INTO principal.tarefa (tipo, chave_idempotencia) VALUES ('x', 'y')")
            )

        recuperacao.acrescentar(ProcedimentoDeRecuperacao("escreve", escreve))
        barreira = BarreiraDeRecuperacao(
            recuperacao, instancia.motor, instancia.token, RegistroDeTipos()
        )
        with pytest.raises(FalhaNaRecuperacao) as erro:
            barreira.atravessar(lambda: None)
    finally:
        nova.encerrar()
    assert codigo_da_falha(erro.value) is CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA


def test_barreira_so_e_atravessada_uma_vez(instancia: InstanciaDeTeste) -> None:
    barreira = BarreiraDeRecuperacao(
        recuperacao_padrao(), instancia.motor, instancia.token, RegistroDeTipos()
    )
    barreira.atravessar(lambda: None)
    with pytest.raises(RuntimeError, match="uma vez"):
        barreira.atravessar(lambda: None)
