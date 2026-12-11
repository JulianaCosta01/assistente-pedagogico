"""Testes dos workers por fila."""

import threading
import time
from collections.abc import Callable, Iterator
from datetime import timedelta

import pytest
from sqlalchemy import text

from assistente_pedagogico.operacao.batimentos import Batimentos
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

INTERVALO = 0.05


def _aguardar(condicao: Callable[[], bool], limite_s: float = 10.0) -> None:
    fim = time.monotonic() + limite_s
    while not condicao():
        if time.monotonic() > fim:
            raise AssertionError("condição não ocorreu no limite de tempo")
        time.sleep(0.02)


class Ambiente:
    def __init__(self, instancia: InstanciaDeTeste) -> None:
        self.instancia = instancia
        self.registro = RegistroDeTipos()
        self.batimentos = Batimentos()
        self.fatais: list[tuple[str, BaseException]] = []
        self.conjunto: ConjuntoDeWorkers | None = None

    def iniciar(self) -> ConjuntoDeWorkers:
        self.conjunto = ConjuntoDeWorkers(
            self.registro,
            self.instancia.motor,
            self.instancia.token,
            self.batimentos,
            lambda fila, erro: self.fatais.append((fila, erro)),
            dict.fromkeys(Fila, INTERVALO),
            timedelta(minutes=20),
        )
        self.conjunto.iniciar()
        return self.conjunto

    def criar(self, tipo: str, chave: str) -> int:
        with self.instancia.motor.begin() as c:
            tarefa_id = criar_tarefa(c, self.registro, tipo, chave)
        assert tarefa_id is not None
        return tarefa_id

    def estado(self, tarefa_id: int) -> dict[str, object]:
        with self.instancia.motor.connect() as c:
            linha = c.execute(
                text(
                    "SELECT estado, tentativas, erro, agendada_para > now() AS no_futuro "
                    "FROM principal.tarefa WHERE id = :id"
                ),
                {"id": tarefa_id},
            ).one()
        return dict(linha._mapping)


@pytest.fixture
def ambiente(cluster_provisionado: ClusterPostgres, banco_migrado: str) -> Iterator[Ambiente]:
    instancia = InstanciaDeTeste(cluster_provisionado, banco_migrado, "a")
    instancia.iniciar()
    amb = Ambiente(instancia)
    yield amb
    if amb.conjunto is not None:
        amb.conjunto.solicitar_parada()
        amb.conjunto.aguardar(10)
    instancia.encerrar()


def test_tarefa_bem_sucedida_e_concluida(ambiente: Ambiente) -> None:
    executadas: list[int] = []
    ambiente.registro.registrar(
        TipoTarefa("ok", Fila.INTERATIVA, lambda t, _c: executadas.append(t.id))
    )
    tarefa_id = ambiente.criar("ok", "k1")
    ambiente.iniciar()

    _aguardar(lambda: ambiente.estado(tarefa_id)["estado"] == "concluida")
    assert executadas == [tarefa_id]


def test_erro_do_executor_vira_nova_tentativa(ambiente: Ambiente) -> None:
    def quebra(_t: Tarefa, _c: ContextoExecucao) -> None:
        raise RuntimeError("serviço externo indisponível")

    ambiente.registro.registrar(TipoTarefa("quebra", Fila.ENVIO, quebra))
    tarefa_id = ambiente.criar("quebra", "k1")
    ambiente.iniciar()

    _aguardar(lambda: ambiente.estado(tarefa_id)["tentativas"] == 1)
    _aguardar(lambda: ambiente.estado(tarefa_id)["estado"] == "pronta")
    estado = ambiente.estado(tarefa_id)
    assert estado["no_futuro"] is True
    assert estado["erro"] == "RuntimeError: serviço externo indisponível"


def test_fila_lenta_nao_atrasa_outra_fila(ambiente: Ambiente) -> None:
    liberar_pesada = threading.Event()
    pesada_comecou = threading.Event()

    def lenta(_t: Tarefa, _c: ContextoExecucao) -> None:
        pesada_comecou.set()
        assert liberar_pesada.wait(10)

    ambiente.registro.registrar(TipoTarefa("lenta", Fila.PESADA, lenta))
    ambiente.registro.registrar(TipoTarefa("rapida", Fila.INTERATIVA, lambda _t, _c: None))
    pesada = ambiente.criar("lenta", "p1")
    ambiente.iniciar()
    assert pesada_comecou.wait(10)

    rapida = ambiente.criar("rapida", "r1")
    _aguardar(lambda: ambiente.estado(rapida)["estado"] == "concluida")
    assert ambiente.estado(pesada)["estado"] == "executando"

    liberar_pesada.set()
    _aguardar(lambda: ambiente.estado(pesada)["estado"] == "concluida")


def test_concorrencia_um_por_fila(ambiente: Ambiente) -> None:
    em_execucao = 0
    maximo = 0
    trava = threading.Lock()

    def contar(_t: Tarefa, _c: ContextoExecucao) -> None:
        nonlocal em_execucao, maximo
        with trava:
            em_execucao += 1
            maximo = max(maximo, em_execucao)
        time.sleep(0.05)
        with trava:
            em_execucao -= 1

    ambiente.registro.registrar(TipoTarefa("contar", Fila.GERACAO, contar))
    ids = [ambiente.criar("contar", f"c{i}") for i in range(5)]
    ambiente.iniciar()

    _aguardar(lambda: all(ambiente.estado(i)["estado"] == "concluida" for i in ids))
    assert maximo == 1


def test_worker_so_pega_tipos_da_propria_fila(ambiente: Ambiente) -> None:
    ambiente.registro.registrar(TipoTarefa("so_envio", Fila.ENVIO, lambda _t, _c: None))
    tarefa_id = ambiente.criar("so_envio", "k1")
    with ambiente.instancia.motor.begin() as c:  # tipo sem registro: nenhum worker o pega
        c.execute(
            text("INSERT INTO principal.tarefa (tipo, chave_idempotencia) VALUES ('orfao', 'k2')")
        )
    ambiente.iniciar()

    _aguardar(lambda: ambiente.estado(tarefa_id)["estado"] == "concluida")
    with ambiente.instancia.motor.connect() as c:
        orfa = c.execute(
            text("SELECT estado FROM principal.tarefa WHERE tipo = 'orfao'")
        ).scalar_one()
    assert orfa == "pronta"


def test_epoca_vencida_e_fatal(
    ambiente: Ambiente, cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    ambiente.registro.registrar(TipoTarefa("ok", Fila.INTERATIVA, lambda _t, _c: None))
    ambiente.instancia.trava.liberar()
    nova = InstanciaDeTeste(cluster_provisionado, banco_migrado, "b")
    nova.iniciar()
    try:
        with nova.motor.begin() as c:
            criar_tarefa(c, ambiente.registro, "ok", "k1")
        conjunto = ambiente.iniciar()
        _aguardar(lambda: len(ambiente.fatais) >= 1)
    finally:
        nova.encerrar()

    fila, _erro = ambiente.fatais[0]
    assert fila == "interativa"
    conjunto.solicitar_parada()
    assert conjunto.aguardar(10)


def test_parada_encerra_os_lacos_rapidamente(ambiente: Ambiente) -> None:
    conjunto = ambiente.iniciar()
    _aguardar(lambda: len(ambiente.batimentos.componentes()) == len(Fila))
    inicio = time.monotonic()
    conjunto.solicitar_parada()
    assert conjunto.aguardar(5)
    assert time.monotonic() - inicio < 2


def test_execucao_interrompida_deixa_a_tarefa_para_o_desligamento(ambiente: Ambiente) -> None:
    comecou = threading.Event()

    def interrompivel(_t: Tarefa, contexto: ContextoExecucao) -> None:
        comecou.set()
        contexto.cancelado.wait(10)
        raise ExecucaoInterrompida

    ambiente.registro.registrar(TipoTarefa("longa", Fila.MANUTENCAO, interrompivel))
    tarefa_id = ambiente.criar("longa", "k1")
    conjunto = ambiente.iniciar()
    assert comecou.wait(10)
    conjunto.solicitar_parada()
    assert conjunto.aguardar(5)

    assert ambiente.estado(tarefa_id)["estado"] == "executando"
    assert ambiente.fatais == []


def test_batimentos_registrados_por_fila(ambiente: Ambiente) -> None:
    ambiente.iniciar()
    _aguardar(lambda: len(ambiente.batimentos.componentes()) == len(Fila))
    assert ambiente.batimentos.componentes() == sorted(f.value for f in Fila)
    idade = ambiente.batimentos.idade_s("geracao")
    assert idade is not None
    assert idade < 1
