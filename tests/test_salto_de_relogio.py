"""Testes da detecção de salto de relógio."""

import threading
import time
from collections.abc import Callable, Iterator

import pytest
from sqlalchemy import text

from assistente_pedagogico.operacao.batimentos import Batimentos
from assistente_pedagogico.operacao.relogio import DetectorDeSalto
from assistente_pedagogico.tarefas.agendamento import Agendador
from assistente_pedagogico.tarefas.tipos import RegistroDeTipos
from suporte.cluster_postgres import ClusterPostgres
from suporte.instancias import InstanciaDeTeste


class Relogios:
    """Relógios controlados pelo teste."""

    def __init__(self) -> None:
        self.parede = 1_800_000_000.0
        self.monotonico = 1_000.0

    def avancar(self, parede: float, monotonico: float) -> None:
        self.parede += parede
        self.monotonico += monotonico


@pytest.fixture
def relogios() -> Relogios:
    return Relogios()


def _detector(r: Relogios) -> DetectorDeSalto:
    return DetectorDeSalto(
        limite_s=120,
        intervalo_esperado_s=30,
        parede=lambda: r.parede,
        monotonico=lambda: r.monotonico,
    )


def test_primeira_verificacao_e_a_referencia(relogios: Relogios) -> None:
    assert _detector(relogios).verificar() is None


def test_volta_normal_nao_e_salto(relogios: Relogios) -> None:
    detector = _detector(relogios)
    detector.verificar()
    relogios.avancar(30.2, 30.0)
    assert detector.verificar() is None


@pytest.mark.parametrize(
    ("descricao", "parede", "monotonico", "minimo"),
    [
        ("relógio adiantado", 3600, 30, 3500),
        ("relógio atrasado", -600, 30, 600),
        ("suspensão no Linux", 3600, 0.1, 3500),
        ("suspensão no Windows", 3600, 3600, 3500),
    ],
)
def test_saltos_sao_detectados(
    relogios: Relogios, descricao: str, parede: float, monotonico: float, minimo: float
) -> None:
    detector = _detector(relogios)
    detector.verificar()
    relogios.avancar(parede, monotonico)
    salto = detector.verificar()
    assert salto is not None, descricao
    assert salto >= minimo


def test_cada_salto_e_informado_uma_vez(relogios: Relogios) -> None:
    detector = _detector(relogios)
    detector.verificar()
    relogios.avancar(3600, 30)
    assert detector.verificar() is not None
    relogios.avancar(30, 30)
    assert detector.verificar() is None


def test_configuracao_invalida_e_recusada() -> None:
    with pytest.raises(ValueError, match="positivos"):
        DetectorDeSalto(limite_s=0, intervalo_esperado_s=30)


@pytest.fixture
def instancia(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> Iterator[InstanciaDeTeste]:
    i = InstanciaDeTeste(cluster_provisionado, banco_migrado, "a")
    i.iniciar()
    yield i
    i.encerrar()


def _aguardar(condicao: Callable[[], bool], limite_s: float = 10.0) -> None:
    fim = time.monotonic() + limite_s
    while not condicao():
        if time.monotonic() > fim:
            raise AssertionError("condição não ocorreu no limite de tempo")
        time.sleep(0.02)


@pytest.mark.integracao
def test_agendador_dispara_o_gancho_e_segue_o_ciclo(
    instancia: InstanciaDeTeste, relogios: Relogios
) -> None:
    detector = _detector(relogios)
    detector.verificar()  # referência
    relogios.avancar(3600, 0.1)  # suspensão: a primeira volta do agendador detecta

    saltos: list[float] = []
    parar = threading.Event()
    agendador = Agendador(
        RegistroDeTipos(),
        instancia.motor,
        Batimentos(),
        parar,
        lambda _n, _e: None,
        0.05,
        detector=detector,
        ao_saltar=saltos.append,
    )
    agendador.iniciar()
    try:
        _aguardar(lambda: len(saltos) == 1)
        with instancia.motor.connect() as c:  # o ciclo continua funcionando
            assert c.execute(text("SELECT 1")).scalar() == 1
    finally:
        parar.set()
        assert agendador.aguardar(5)
    assert saltos[0] >= 3500
    assert len(saltos) == 1
