"""Workers por fila, com concorrência 1 cada (arquitetura, seção 8).

Ciclo de um worker: heartbeat → reivindica uma tarefa dos tipos da sua fila →
executa → conclui. Erro do executor vira nova tentativa conforme a política do
tipo (D-30). Época vencida é fatal: o worker para e avisa o runtime, que
encerra o processo (D-22).

Os workers só devem iniciar depois da recuperação de tarefas abandonadas
(rotina de inicialização, etapa 2B), para que toda tarefa abandonada por
queda passe pela contagem de travamentos (D-35).
"""

import threading
import time
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import Engine

from assistente_pedagogico.banco.epoca import eh_epoca_vencida
from assistente_pedagogico.operacao.batimentos import Batimentos
from assistente_pedagogico.operacao.logs import obter_logger
from assistente_pedagogico.tarefas import repositorio
from assistente_pedagogico.tarefas.repositorio import Tarefa
from assistente_pedagogico.tarefas.tipos import ContextoExecucao, Fila, RegistroDeTipos

_log = obter_logger("workers")

AoErroFatal = Callable[[str, BaseException], None]


class ExecucaoInterrompida(Exception):
    """Levantada pelo executor ao perceber o pedido de desligamento.

    A tarefa permanece ``executando`` e é devolvida sem custo por
    ``liberar_leases`` no desligamento gracioso (D-30, D-35).
    """


def _descrever(erro: BaseException) -> str:
    """Tipo e mensagem do erro, truncados. Sem rastro de pilha."""
    return f"{type(erro).__name__}: {erro}"[: repositorio.TAMANHO_MAXIMO_ERRO]


class Worker:
    def __init__(
        self,
        fila: Fila,
        registro: RegistroDeTipos,
        motor: Engine,
        epoca: int,
        batimentos: Batimentos,
        parar: threading.Event,
        ao_erro_fatal: AoErroFatal,
        intervalo_ocioso_s: float,
        lease: timedelta,
    ) -> None:
        self.fila = fila
        self._registro = registro
        self._motor = motor
        self._epoca = epoca
        self._batimentos = batimentos
        self._parar = parar
        self._ao_erro_fatal = ao_erro_fatal
        self._intervalo = intervalo_ocioso_s
        self._lease = lease
        self.tarefa_atual: Tarefa | None = None  # lida pelo encerramento seguro (D-46)
        self._thread = threading.Thread(target=self._laco, name=f"worker-{fila}", daemon=True)

    def iniciar(self) -> None:
        self._thread.start()

    @property
    def ativo(self) -> bool:
        return self._thread.is_alive()

    def aguardar(self, timeout_s: float) -> bool:
        """Espera o fim do laço. True se terminou dentro do prazo."""
        self._thread.join(timeout_s)
        return not self._thread.is_alive()

    def _batimento(self) -> None:
        self._batimentos.registrar(self.fila.value)

    def _fatal(self, erro: BaseException) -> None:
        _log.error("worker_erro_fatal", fila=self.fila.value, erro=type(erro).__name__)
        self._ao_erro_fatal(self.fila.value, erro)

    def _laco(self) -> None:
        tipos = self._registro.tipos_da_fila(self.fila)
        while not self._parar.is_set():
            self._batimento()
            if not tipos:
                self._parar.wait(self._intervalo)
                continue
            try:
                with self._motor.begin() as conexao:
                    tarefa = repositorio.reivindicar(conexao, self._epoca, tipos, self._lease)
            except Exception as erro:
                if eh_epoca_vencida(erro):
                    self._fatal(erro)
                    return
                _log.warning(
                    "worker_falha_ao_reivindicar", fila=self.fila.value, erro=_descrever(erro)
                )
                self._parar.wait(self._intervalo)
                continue
            if tarefa is None:
                self._parar.wait(self._intervalo)
                continue
            if not self._executar(tarefa):
                return

    def _executar(self, tarefa: Tarefa) -> bool:
        """Executa uma tarefa. Devolve False se o worker deve parar."""
        self.tarefa_atual = tarefa
        try:
            return self._executar_tarefa(tarefa)
        finally:
            self.tarefa_atual = None

    def _executar_tarefa(self, tarefa: Tarefa) -> bool:
        definicao = self._registro.obter(tarefa.tipo)
        contexto = ContextoExecucao(
            motor=self._motor, epoca=self._epoca, cancelado=self._parar, batimento=self._batimento
        )
        _log.info(
            "tarefa_iniciada",
            fila=self.fila.value,
            tarefa_id=tarefa.id,
            tipo=tarefa.tipo,
            execucao=tarefa.tentativas,
        )
        try:
            definicao.executor(tarefa, contexto)
        except ExecucaoInterrompida:
            _log.info("tarefa_interrompida", fila=self.fila.value, tarefa_id=tarefa.id)
            return False
        except Exception as erro:
            if eh_epoca_vencida(erro):
                self._fatal(erro)
                return False
            return self._registrar_falha(tarefa, erro)

        try:
            with self._motor.begin() as conexao:
                repositorio.concluir(conexao, tarefa.id, self._epoca)
        except Exception as erro:
            if eh_epoca_vencida(erro):
                self._fatal(erro)
                return False
            raise
        _log.info("tarefa_concluida", fila=self.fila.value, tarefa_id=tarefa.id)
        return True

    def _registrar_falha(self, tarefa: Tarefa, erro: BaseException) -> bool:
        definicao = self._registro.obter(tarefa.tipo)
        try:
            with self._motor.begin() as conexao:
                estado = repositorio.falhar(
                    conexao,
                    tarefa.id,
                    self._epoca,
                    _descrever(erro),
                    definicao.esperas,
                    definicao.max_execucoes,
                )
        except Exception as erro_banco:
            if eh_epoca_vencida(erro_banco):
                self._fatal(erro_banco)
                return False
            raise
        _log.warning(
            "tarefa_falhou",
            fila=self.fila.value,
            tarefa_id=tarefa.id,
            execucao=tarefa.tentativas,
            novo_estado=estado,
            erro=type(erro).__name__,
        )
        return True


class ConjuntoDeWorkers:
    """Um worker por fila."""

    def __init__(
        self,
        registro: RegistroDeTipos,
        motor: Engine,
        epoca: int,
        batimentos: Batimentos,
        ao_erro_fatal: AoErroFatal,
        intervalos_s: dict[Fila, float],
        lease: timedelta,
    ) -> None:
        self.parar = threading.Event()
        self.workers = [
            Worker(
                fila,
                registro,
                motor,
                epoca,
                batimentos,
                self.parar,
                ao_erro_fatal,
                intervalos_s[fila],
                lease,
            )
            for fila in Fila
        ]

    def iniciar(self) -> None:
        for worker in self.workers:
            worker.iniciar()

    def solicitar_parada(self) -> None:
        self.parar.set()

    def aguardar(self, timeout_s: float) -> bool:
        """Espera todos terminarem dentro de um prazo único. True se todos terminaram."""
        limite = time.monotonic() + timeout_s
        terminados = [
            worker.aguardar(max(0.0, limite - time.monotonic())) for worker in self.workers
        ]
        return all(terminados)
