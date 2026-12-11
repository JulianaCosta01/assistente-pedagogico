"""Encerramento seguro e desligamento gracioso (seção 8.2; D-46, D-47, D-51).

``solicitar`` pode ser chamado de qualquer thread (vigia, worker, sinal). O
primeiro pedido vence; ele interrompe imediatamente toda nova operação e avisa
a thread principal. ``executar`` roda na thread principal, para que nenhum
componente precise esperar por si mesmo.

Encerramento seguro (códigos 13, 20, 21):
    incidente (com prazo) → matar todos os grupos de subprocessos → prazo de
    graça → no código 20, liberar as tarefas dos workers saudáveis sem contar
    travamento (a do componente travado fica ``executando``) → devolver a trava.
    No código 21 nada é gravado: a época pode estar vencida.

Desligamento gracioso (código 0, por sinal):
    parar de pegar tarefas → esperar os workers → matar subprocessos que
    restarem → ``liberar_leases`` (não conta travamento) → devolver a trava.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import Engine, text

from assistente_pedagogico.banco.trava import TravaInstancia
from assistente_pedagogico.operacao.inicializacao import CodigoSaida
from assistente_pedagogico.operacao.logs import obter_logger
from assistente_pedagogico.operacao.registros import registrar_incidente
from assistente_pedagogico.operacao.subprocessos import GRUPOS_ATIVOS, GruposAtivos
from assistente_pedagogico.tarefas import repositorio
from assistente_pedagogico.tarefas.workers import ConjuntoDeWorkers

_log = obter_logger("encerramento")


@dataclass(frozen=True)
class PedidoDeEncerramento:
    codigo: CodigoSaida
    motivo: str
    componente: str | None


class Encerramento:
    def __init__(
        self,
        motor: Engine,
        epoca: int,
        trava: TravaInstancia,
        graca_s: float,
        espera_desligamento_s: float,
        timeout_incidente_s: float,
        grupos: GruposAtivos = GRUPOS_ATIVOS,
    ) -> None:
        self._motor = motor
        self._epoca = epoca
        self._trava = trava
        self._graca = graca_s
        self._espera_desligamento = espera_desligamento_s
        self._timeout_incidente = timeout_incidente_s
        self._grupos = grupos
        self._paraveis: list[Callable[[], None]] = []
        self.workers: ConjuntoDeWorkers | None = None
        self.pedido: PedidoDeEncerramento | None = None
        self._pedido_recebido = threading.Event()
        self._trava_pedido = threading.Lock()

    # --- pedido (qualquer thread) ----------------------------------------

    def registrar_paravel(self, parar: Callable[[], None]) -> None:
        """Função que interrompe novas operações de um componente."""
        self._paraveis.append(parar)

    def parar_novas_operacoes(self) -> None:
        for parar in self._paraveis:
            parar()
        if self.workers is not None:
            self.workers.solicitar_parada()

    def solicitar(self, codigo: CodigoSaida, motivo: str, componente: str | None = None) -> bool:
        """Registra o pedido. Só o primeiro vale. Interrompe novas operações na hora."""
        with self._trava_pedido:
            if self.pedido is not None:
                return False
            self.pedido = PedidoDeEncerramento(codigo, motivo, componente)
        self.parar_novas_operacoes()
        _log.warning(
            "encerramento_solicitado",
            codigo=int(codigo),
            motivo=motivo,
            componente=componente,
        )
        self._pedido_recebido.set()
        return True

    def aguardar_pedido(self, timeout_s: float | None = None) -> PedidoDeEncerramento | None:
        self._pedido_recebido.wait(timeout_s)
        return self.pedido

    # --- execução (thread principal) --------------------------------------

    def executar(self) -> int:
        pedido = self.pedido
        if pedido is None:
            raise RuntimeError("nenhum encerramento foi solicitado")
        if pedido.codigo is CodigoSaida.NORMAL:
            return self._desligamento_gracioso()
        return self._encerramento_seguro(pedido)

    def _encerramento_seguro(self, pedido: PedidoDeEncerramento) -> int:
        travamento = pedido.codigo is CodigoSaida.TRAVAMENTO
        # A tarefa do componente travado é anotada antes de esperar os workers:
        # o worker limpa ``tarefa_atual`` quando termina.
        travada = self._tarefa_do_componente(pedido.componente) if travamento else None
        registrar_incidente(
            self._motor,
            pedido.codigo.name.lower(),
            pedido.componente,
            self._epoca,
            {"motivo": pedido.motivo},
            timeout_s=self._timeout_incidente,
        )
        mortos = self._grupos.matar_todos()
        if self.workers is not None:
            self.workers.aguardar(self._graca)
        liberadas: list[int] = []
        if travamento:
            liberadas = self._liberar_tarefas_exceto(travada)
        self._trava.liberar()
        _log.error(
            "encerramento_seguro_concluido",
            codigo=int(pedido.codigo),
            subprocessos_mortos=mortos,
            tarefas_liberadas=liberadas,
            tarefa_travada=travada,
        )
        return int(pedido.codigo)

    def _tarefa_do_componente(self, componente: str | None) -> int | None:
        if self.workers is None or componente is None:
            return None
        for worker in self.workers.workers:
            if worker.fila.value == componente and worker.tarefa_atual is not None:
                return worker.tarefa_atual.id
        return None

    def _liberar_tarefas_exceto(self, travada: int | None) -> list[int]:
        """D-46: só a tarefa do componente travado fica para contar travamento.

        Toda outra tarefa ainda ``executando`` nesta época volta para ``pronta``,
        inclusive as que o worker interrompeu ao atender o pedido de parada.
        """
        liberadas: list[int] = []
        try:
            with self._motor.connect() as conexao:
                ids = [
                    int(linha[0])
                    for linha in conexao.execute(
                        text(
                            "SELECT id FROM principal.tarefa "
                            "WHERE estado = 'executando' AND epoca_dono = :epoca ORDER BY id"
                        ),
                        {"epoca": self._epoca},
                    )
                ]
        except Exception as erro:
            _log.warning("falha_ao_listar_tarefas_em_execucao", erro=type(erro).__name__)
            return liberadas
        for tarefa_id in ids:
            if tarefa_id == travada:
                continue
            try:
                with self._motor.begin() as conexao:
                    if repositorio.liberar_tarefa(conexao, tarefa_id, self._epoca):
                        liberadas.append(tarefa_id)
            except Exception as erro:
                _log.warning(
                    "falha_ao_liberar_tarefa", tarefa_id=tarefa_id, erro=type(erro).__name__
                )
        return liberadas

    def _desligamento_gracioso(self) -> int:
        if self.workers is not None:
            self.workers.aguardar(self._espera_desligamento)
        mortos = self._grupos.matar_todos()
        liberadas = 0
        try:
            with self._motor.begin() as conexao:
                liberadas = repositorio.liberar_leases(conexao, self._epoca)
        except Exception as erro:
            _log.warning("falha_ao_liberar_leases", erro=type(erro).__name__)
        self._trava.liberar()
        _log.info(
            "desligamento_gracioso_concluido",
            tarefas_liberadas=liberadas,
            subprocessos_mortos=mortos,
        )
        return int(CodigoSaida.NORMAL)
