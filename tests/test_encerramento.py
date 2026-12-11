"""Testes do encerramento seguro e do desligamento gracioso (D-46, D-47)."""

import json
import logging
import threading
import time
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import text

from assistente_pedagogico.operacao.batimentos import Batimentos
from assistente_pedagogico.operacao.encerramento import Encerramento
from assistente_pedagogico.operacao.inicializacao import CodigoSaida
from assistente_pedagogico.operacao.logs import LOGGER_RAIZ, configurar_logs
from assistente_pedagogico.operacao.subprocessos import GruposAtivos
from assistente_pedagogico.tarefas.repositorio import Tarefa
from assistente_pedagogico.tarefas.tipos import (
    ContextoExecucao,
    Fila,
    RegistroDeTipos,
    TipoTarefa,
    criar_tarefa,
)
from assistente_pedagogico.tarefas.workers import ConjuntoDeWorkers, ExecucaoInterrompida
from suporte.cluster_postgres import ClusterPostgres
from suporte.instancias import InstanciaDeTeste

pytestmark = pytest.mark.integracao


def _aguardar(condicao: Callable[[], bool], limite_s: float = 10.0) -> None:
    fim = time.monotonic() + limite_s
    while not condicao():
        if time.monotonic() > fim:
            raise AssertionError("condição não ocorreu no limite de tempo")
        time.sleep(0.02)


class GruposEspioes(GruposAtivos):
    def __init__(self) -> None:
        super().__init__()
        self.chamadas = 0

    def matar_todos(self) -> int:
        self.chamadas += 1
        return super().matar_todos()


class Cenario:
    def __init__(self, cluster: ClusterPostgres, banco: str) -> None:
        self.instancia = InstanciaDeTeste(cluster, banco, "a")
        self.instancia.iniciar()
        self.soltar = threading.Event()  # libera threads presas no fim do teste
        self.comecou: dict[str, threading.Event] = {
            nome: threading.Event() for nome in ("travada", "lenta", "cooperativa")
        }
        self.registro = RegistroDeTipos()
        self.registro.registrar(TipoTarefa("travada", Fila.GERACAO, self._ignora("travada")))
        self.registro.registrar(TipoTarefa("lenta", Fila.INTERATIVA, self._ignora("lenta")))
        self.registro.registrar(TipoTarefa("cooperativa", Fila.ENVIO, self._coopera))
        self.grupos = GruposEspioes()
        self.encerramento = Encerramento(
            self.instancia.motor,
            self.instancia.token,
            self.instancia.trava,
            graca_s=0.3,
            espera_desligamento_s=0.3,
            timeout_incidente_s=3,
            grupos=self.grupos,
        )
        self.workers = ConjuntoDeWorkers(
            self.registro,
            self.instancia.motor,
            self.instancia.token,
            Batimentos(),
            lambda _f, _e: None,
            dict.fromkeys(Fila, 0.02),
            timedelta(minutes=20),
        )
        self.encerramento.workers = self.workers

    def _ignora(self, nome: str) -> Callable[[Tarefa, ContextoExecucao], None]:
        def executar(_t: Tarefa, _c: ContextoExecucao) -> None:
            self.comecou[nome].set()
            self.soltar.wait(60)  # ignora o pedido de parada

        return executar

    def _coopera(self, _t: Tarefa, contexto: ContextoExecucao) -> None:
        self.comecou["cooperativa"].set()
        contexto.cancelado.wait(60)
        raise ExecucaoInterrompida

    def criar(self, tipo: str) -> int:
        with self.instancia.motor.begin() as c:
            tarefa_id = criar_tarefa(c, self.registro, tipo, tipo)
        assert tarefa_id is not None
        return tarefa_id

    def situacao(self, tarefa_id: int) -> tuple[object, ...]:
        with self.instancia.motor.connect() as c:
            return tuple(
                c.execute(
                    text(
                        "SELECT estado, tentativas, travamentos FROM principal.tarefa "
                        "WHERE id = :id"
                    ),
                    {"id": tarefa_id},
                ).one()
            )

    def fechar(self) -> None:
        self.soltar.set()
        self.workers.solicitar_parada()
        for worker in self.workers.workers:
            if worker.ativo:
                worker.aguardar(5)
        self.instancia.encerrar()


@pytest.fixture
def cenario(cluster_provisionado: ClusterPostgres, banco_migrado: str) -> Iterator[Cenario]:
    c = Cenario(cluster_provisionado, banco_migrado)
    yield c
    c.fechar()


def test_somente_o_primeiro_pedido_vale(cenario: Cenario) -> None:
    resultados: list[bool] = []
    barreira = threading.Barrier(2)

    def pedir(codigo: CodigoSaida) -> None:
        barreira.wait()
        resultados.append(cenario.encerramento.solicitar(codigo, "teste"))

    threads = [
        threading.Thread(target=pedir, args=(c,))
        for c in (CodigoSaida.TRAVAMENTO, CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(resultados) == [False, True]


def test_pedido_para_novas_operacoes_na_hora(cenario: Cenario) -> None:
    paradas: list[str] = []
    cenario.encerramento.registrar_paravel(lambda: paradas.append("agendador"))
    cenario.workers.iniciar()
    cenario.encerramento.solicitar(CodigoSaida.TRAVAMENTO, "teste", "geracao")
    assert paradas == ["agendador"]
    assert cenario.workers.parar.is_set()


def test_travamento_penaliza_so_a_tarefa_travada(cenario: Cenario) -> None:
    """D-46: tarefa do worker saudável é liberada; a do travado fica executando."""
    travada = cenario.criar("travada")
    lenta = cenario.criar("lenta")
    cenario.workers.iniciar()
    assert cenario.comecou["travada"].wait(10)
    assert cenario.comecou["lenta"].wait(10)

    cenario.encerramento.solicitar(CodigoSaida.TRAVAMENTO, "geracao parada", "geracao")
    codigo = cenario.encerramento.executar()

    assert codigo == 20
    assert cenario.grupos.chamadas == 1
    assert cenario.situacao(travada) == ("executando", 1, 0)
    assert cenario.situacao(lenta) == ("pronta", 0, 0)
    assert cenario.instancia.trava.verificar() is False, "a trava deve ser devolvida"
    with cenario.instancia.motor.connect() as c:
        incidente = c.execute(text("SELECT tipo, componente FROM principal.incidente")).one()
    assert tuple(incidente) == ("travamento", "geracao")


def test_travamento_libera_tarefa_interrompida_por_worker_saudavel(cenario: Cenario) -> None:
    """D-46: a tarefa que um worker saudável interrompeu ao parar não é penalizada."""
    travada = cenario.criar("travada")
    cooperativa = cenario.criar("cooperativa")
    cenario.workers.iniciar()
    assert cenario.comecou["travada"].wait(10)
    assert cenario.comecou["cooperativa"].wait(10)

    cenario.encerramento.solicitar(CodigoSaida.TRAVAMENTO, "geracao parada", "geracao")
    assert cenario.encerramento.executar() == 20

    assert cenario.situacao(travada) == ("executando", 1, 0)
    assert cenario.situacao(cooperativa) == ("pronta", 0, 0)


def test_travamento_fora_dos_workers_libera_todas(cenario: Cenario) -> None:
    """Componente travado sem tarefa (o agendador): nenhuma tarefa é penalizada."""
    cooperativa = cenario.criar("cooperativa")
    cenario.workers.iniciar()
    assert cenario.comecou["cooperativa"].wait(10)

    cenario.encerramento.solicitar(CodigoSaida.TRAVAMENTO, "agendador parado", "agendador")
    assert cenario.encerramento.executar() == 20

    assert cenario.situacao(cooperativa) == ("pronta", 0, 0)


def test_perda_da_epoca_nao_grava_nada(
    cenario: Cenario, cluster_provisionado: ClusterPostgres, banco_migrado: str, tmp_path: Path
) -> None:
    arquivo_log = configurar_logs(tmp_path)
    lenta = cenario.criar("lenta")
    cenario.workers.iniciar()
    assert cenario.comecou["lenta"].wait(10)
    cenario.instancia.trava.liberar()
    nova = InstanciaDeTeste(cluster_provisionado, banco_migrado, "b")
    nova.iniciar()
    try:
        cenario.encerramento.solicitar(CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA, "trava perdida")
        assert cenario.encerramento.executar() == 21
    finally:
        nova.encerrar()

    assert cenario.situacao(lenta) == ("executando", 1, 0)
    for manipulador in logging.getLogger(LOGGER_RAIZ).handlers:
        manipulador.flush()
    eventos = [json.loads(linha)["event"] for linha in arquivo_log.read_text().splitlines()]
    assert "incidente_registrado_so_no_log" in eventos


def test_desligamento_gracioso_nao_conta_travamento(cenario: Cenario) -> None:
    """Cuidado obrigatório 2: desligamento normal não conta travamento."""
    cooperativa = cenario.criar("cooperativa")
    lenta = cenario.criar("lenta")
    cenario.workers.iniciar()
    assert cenario.comecou["cooperativa"].wait(10)
    assert cenario.comecou["lenta"].wait(10)

    cenario.encerramento.solicitar(CodigoSaida.NORMAL, "sinal SIGTERM")
    assert cenario.encerramento.executar() == 0

    assert cenario.situacao(cooperativa) == ("pronta", 0, 0)
    assert cenario.situacao(lenta) == ("pronta", 0, 0)
    assert cenario.grupos.chamadas == 1
    assert cenario.instancia.trava.verificar() is False


def test_executar_sem_pedido_e_erro(cenario: Cenario) -> None:
    with pytest.raises(RuntimeError, match="nenhum encerramento"):
        cenario.encerramento.executar()


def test_aguardar_pedido(cenario: Cenario) -> None:
    assert cenario.encerramento.aguardar_pedido(0.01) is None
    threading.Timer(0.05, cenario.encerramento.solicitar, (CodigoSaida.NORMAL, "x")).start()
    pedido = cenario.encerramento.aguardar_pedido(5)
    assert pedido is not None
    assert pedido.codigo is CodigoSaida.NORMAL
    _aguardar(lambda: cenario.workers.parar.is_set())
