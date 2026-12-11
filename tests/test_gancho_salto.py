"""Testes do gancho de salto de relógio integrado à recuperação (D-45)."""

import threading
import time
from collections.abc import Callable, Iterator
from datetime import timedelta

import pytest
from sqlalchemy import Connection, text

from assistente_pedagogico.banco.papeis import PAPEL_MIGRACAO
from assistente_pedagogico.operacao.batimentos import Batimentos
from assistente_pedagogico.operacao.gancho_salto import criar_gancho_de_salto
from assistente_pedagogico.operacao.inicializacao import CodigoSaida
from assistente_pedagogico.operacao.recuperacao import (
    ProcedimentoDeRecuperacao,
    recuperacao_padrao,
)
from assistente_pedagogico.operacao.relogio import DetectorDeSalto
from assistente_pedagogico.tarefas import repositorio
from assistente_pedagogico.tarefas.agendamento import Agendador
from assistente_pedagogico.tarefas.tipos import Fila, RegistroDeTipos, TipoTarefa
from assistente_pedagogico.tarefas.workers import ConjuntoDeWorkers
from suporte.cluster_postgres import ClusterPostgres
from suporte.instancias import InstanciaDeTeste

pytestmark = pytest.mark.integracao

JANELA = timedelta(hours=1)
Pedidos = list[tuple[CodigoSaida, str, str | None]]


def _aguardar(condicao: Callable[[], bool], limite_s: float = 10.0) -> None:
    fim = time.monotonic() + limite_s
    while not condicao():
        if time.monotonic() > fim:
            raise AssertionError("condição não ocorreu no limite de tempo")
        time.sleep(0.02)


@pytest.fixture
def abandonada(cluster_provisionado: ClusterPostgres, banco_migrado: str) -> int:
    """Tarefa deixada em execução por uma instância anterior que caiu."""
    antiga = InstanciaDeTeste(cluster_provisionado, banco_migrado, "antiga")
    antiga.iniciar()
    with antiga.motor.begin() as c:
        repositorio.criar(c, "sem_worker", "abandonada")
        tarefa = repositorio.reivindicar(c, antiga.token)
    antiga.encerrar()
    assert tarefa is not None
    return tarefa.id


@pytest.fixture
def instancia(
    cluster_provisionado: ClusterPostgres, banco_migrado: str, abandonada: int
) -> Iterator[InstanciaDeTeste]:
    i = InstanciaDeTeste(cluster_provisionado, banco_migrado, "atual")
    i.iniciar()
    yield i
    i.encerrar()


def _detector_que_salta() -> DetectorDeSalto:
    relogio = {"parede": 1_000_000.0, "mono": 0.0}
    detector = DetectorDeSalto(
        limite_s=120,
        intervalo_esperado_s=30,
        parede=lambda: relogio["parede"],
        monotonico=lambda: relogio["mono"],
    )
    detector.verificar()
    relogio["parede"] += 3600  # suspensão: a primeira volta do agendador detecta
    return detector


def test_salto_recupera_com_os_workers_ativos(instancia: InstanciaDeTeste, abandonada: int) -> None:
    registro = RegistroDeTipos()
    registro.registrar(TipoTarefa("outro", Fila.INTERATIVA, lambda _t, _c: None))
    parar = threading.Event()
    workers = ConjuntoDeWorkers(
        registro,
        instancia.motor,
        instancia.token,
        Batimentos(),
        lambda _f, _e: None,
        dict.fromkeys(Fila, 0.02),
        timedelta(minutes=20),
    )
    workers.iniciar()
    pedidos: Pedidos = []
    gancho = criar_gancho_de_salto(
        recuperacao_padrao(),
        instancia.motor,
        instancia.token,
        registro,
        lambda c, m, comp: pedidos.append((c, m, comp)),
        JANELA,
    )
    agendador = Agendador(
        registro,
        instancia.motor,
        Batimentos(),
        parar,
        lambda _n, _e: None,
        0.05,
        detector=_detector_que_salta(),
        ao_saltar=gancho,
    )
    agendador.iniciar()

    def travamentos() -> int:
        with instancia.motor.connect() as c:
            return int(
                c.execute(
                    text("SELECT travamentos FROM principal.tarefa WHERE id = :id"),
                    {"id": abandonada},
                ).scalar_one()
            )

    try:
        _aguardar(lambda: travamentos() == 1)
    finally:
        parar.set()
        workers.solicitar_parada()
        agendador.aguardar(5)
        workers.aguardar(5)
    assert pedidos == []


def _quebra(_c: Connection, _e: int, _r: RegistroDeTipos) -> None:
    raise RuntimeError("falha transitória")


def test_falha_comum_gera_alerta_e_nao_encerra(instancia: InstanciaDeTeste) -> None:
    recuperacao = recuperacao_padrao()
    recuperacao.acrescentar(ProcedimentoDeRecuperacao("quebra", _quebra))
    pedidos: Pedidos = []
    gancho = criar_gancho_de_salto(
        recuperacao,
        instancia.motor,
        instancia.token,
        RegistroDeTipos(),
        lambda c, m, comp: pedidos.append((c, m, comp)),
        JANELA,
    )
    gancho(3600.0)
    assert pedidos == []
    with instancia.motor.connect() as c:
        chave = c.execute(text("SELECT chave FROM principal.alerta")).scalar_one()
    assert chave == "falha_na_recuperacao_apos_salto"


def test_procedimento_que_nao_repete_nao_roda_apos_salto(instancia: InstanciaDeTeste) -> None:
    recuperacao = recuperacao_padrao()
    recuperacao.acrescentar(ProcedimentoDeRecuperacao("so_na_partida", _quebra, False))
    pedidos: Pedidos = []
    gancho = criar_gancho_de_salto(
        recuperacao,
        instancia.motor,
        instancia.token,
        RegistroDeTipos(),
        lambda c, m, comp: pedidos.append((c, m, comp)),
        JANELA,
    )
    gancho(3600.0)
    with instancia.motor.connect() as c:
        assert c.execute(text("SELECT count(*) FROM principal.alerta")).scalar() == 0


def test_epoca_vencida_solicita_encerramento(
    instancia: InstanciaDeTeste, cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    with cluster_provisionado.conectar(PAPEL_MIGRACAO, banco_migrado) as c:
        c.execute("SET ROLE app_dono")
        c.execute("UPDATE principal.controle_instancia SET epoca = epoca + 1")
    pedidos: Pedidos = []
    gancho = criar_gancho_de_salto(
        recuperacao_padrao(),
        instancia.motor,
        instancia.token,
        RegistroDeTipos(),
        lambda c, m, comp: pedidos.append((c, m, comp)),
        JANELA,
    )
    gancho(3600.0)
    assert [codigo for codigo, _, _ in pedidos] == [CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA]
