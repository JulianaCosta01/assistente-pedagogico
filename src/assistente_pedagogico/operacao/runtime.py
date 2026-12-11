"""Runtime do serviço: monta e opera tudo na ordem da arquitetura (seção 8).

1. logs (pasta inutilizável → 14);
2. inicialização, passos 1 a 5 (códigos 10, 11, 12, 14);
3. barreira: recuperação e, só então, a fábrica de workers (13 ou 21);
4. agendador (com detector de salto e gancho de recuperação), vigia (trava,
   época, limites, heartbeats) e sinais;
5. ``READY=1``; espera o pedido de encerramento; ``STOPPING=1``; executa o
   encerramento e devolve o código.

O runtime devolve o código de saída; quem chama (o comando ``assistente``) é
quem encerra o processo.
"""

import os
import socket
import sys
import threading
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

from sqlalchemy import Engine

from assistente_pedagogico.banco.epoca import eh_epoca_vencida
from assistente_pedagogico.banco.sessao import EpocaDaInstancia, criar_motor
from assistente_pedagogico.banco.trava import TravaInstancia
from assistente_pedagogico.configuracao import ConfiguracaoBanco, ConfiguracaoRuntime
from assistente_pedagogico.operacao import sinais
from assistente_pedagogico.operacao.barreira import BarreiraDeRecuperacao, codigo_da_falha
from assistente_pedagogico.operacao.batimentos import Batimentos
from assistente_pedagogico.operacao.encerramento import Encerramento
from assistente_pedagogico.operacao.gancho_salto import criar_gancho_de_salto
from assistente_pedagogico.operacao.inicializacao import (
    CodigoSaida,
    FalhaNaInicializacao,
    inicializar,
)
from assistente_pedagogico.operacao.logs import configurar_logs, obter_logger
from assistente_pedagogico.operacao.recuperacao import (
    FalhaNaRecuperacao,
    RegistroDeRecuperacao,
    recuperacao_padrao,
)
from assistente_pedagogico.operacao.relogio import DetectorDeSalto
from assistente_pedagogico.operacao.vigia import NOME_ARQUIVO_HEARTBEAT, Vigia
from assistente_pedagogico.tarefas.agendamento import COMPONENTE as AGENDADOR
from assistente_pedagogico.tarefas.agendamento import Agendador
from assistente_pedagogico.tarefas.tipos import Fila, RegistroDeTipos
from assistente_pedagogico.tarefas.workers import ConjuntoDeWorkers

_log = obter_logger("runtime")

Notificar = Callable[[str], None]


def _sem_notificacao(_mensagem: str) -> None:
    return None


class Runtime:
    def __init__(
        self,
        banco: ConfiguracaoBanco,
        config: ConfiguracaoRuntime,
        registro: RegistroDeTipos,
        recuperacao: RegistroDeRecuperacao | None = None,
        instancia_id: str | None = None,
        notificar: Notificar = _sem_notificacao,
        instalar_sinais: bool = True,
    ) -> None:
        self._banco = banco
        self._config = config
        self._registro = registro
        self._recuperacao = recuperacao if recuperacao is not None else recuperacao_padrao()
        self.instancia_id = instancia_id or f"{socket.gethostname()}:{os.getpid()}"
        self._notificar = notificar
        self._instalar_sinais = instalar_sinais
        self.encerramento: Encerramento | None = None
        self.pronto = threading.Event()
        self._trava_notificacao = threading.Lock()
        self._parando = False

    @property
    def arquivo_heartbeat(self) -> Path:
        return self._config.pasta_dados / NOME_ARQUIVO_HEARTBEAT

    def _alimentar_watchdog(self) -> None:
        """Chamado pelo vigia após um ciclo completo; nunca depois de um pedido
        de encerramento nem depois de ``STOPPING=1``."""
        with self._trava_notificacao:
            pedido = self.encerramento.pedido if self.encerramento is not None else None
            if not self._parando and pedido is None:
                self._notificar("WATCHDOG=1")

    def _avisar_parada(self) -> None:
        with self._trava_notificacao:
            self._parando = True
            self._notificar("STOPPING=1")

    def _pedir(self, codigo: CodigoSaida, motivo: str, componente: str | None = None) -> None:
        if self.encerramento is not None:
            self.encerramento.solicitar(codigo, motivo, componente)

    def executar(self) -> int:
        config = self._config
        try:
            configurar_logs(
                config.pasta_dados / "logs",
                config.nivel_log,
                config.log_tamanho_maximo_bytes,
                config.log_copias,
            )
        except OSError as erro:
            print(f"pasta de dados inutilizável: {erro}", file=sys.stderr)
            return int(CodigoSaida.AMBIENTE_LOCAL_INVALIDO)

        epoca = EpocaDaInstancia()
        motor = criar_motor(self._banco.url(), epoca, tamanho_pool=12)
        trava = TravaInstancia(self._banco.conninfo(), self.instancia_id)
        try:
            return self._operar(motor, trava, epoca)
        finally:
            trava.liberar()
            motor.dispose()

    def _operar(self, motor: Engine, trava: TravaInstancia, epoca: EpocaDaInstancia) -> int:
        config = self._config
        janela = timedelta(seconds=config.janela_alerta_s)
        try:
            inicializar(
                motor,
                trava,
                epoca,
                config.pasta_dados,
                config.espera_banco_max_s,
                config.espaco_minimo_mb,
                janela,
            )
        except FalhaNaInicializacao as falha:
            _log.error("inicializacao_falhou", codigo=int(falha.codigo), motivo=falha.motivo)
            return int(falha.codigo)
        token = epoca.valor
        if token is None:  # inicializar() sempre assume a época; defesa explícita
            return int(CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA)

        batimentos = Batimentos()
        parar_agendador = threading.Event()
        parar_vigia = threading.Event()
        encerramento = Encerramento(
            motor,
            token,
            trava,
            config.graca_encerramento_s,
            config.espera_desligamento_s,
            config.timeout_incidente_s,
        )
        encerramento.registrar_paravel(parar_agendador.set)
        self.encerramento = encerramento

        def fatal(componente: str, erro: BaseException) -> None:
            codigo = (
                CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA
                if eh_epoca_vencida(erro)
                else CodigoSaida.TRAVAMENTO
            )
            encerramento.solicitar(codigo, f"erro fatal: {type(erro).__name__}", componente)

        def fabricar_workers() -> ConjuntoDeWorkers:
            return ConjuntoDeWorkers(
                self._registro,
                motor,
                token,
                batimentos,
                fatal,
                {fila: config.componentes[fila.value].intervalo_s for fila in Fila},
                timedelta(seconds=config.lease_s),
            )

        barreira = BarreiraDeRecuperacao(self._recuperacao, motor, token, self._registro)
        try:
            workers = barreira.atravessar(fabricar_workers)
        except FalhaNaRecuperacao as falha:
            codigo = codigo_da_falha(falha)
            _log.error(
                "recuperacao_falhou_workers_nao_iniciados",
                codigo=int(codigo),
                procedimento=falha.procedimento,
            )
            return int(codigo)
        encerramento.workers = workers

        intervalo_agendador = config.componentes[AGENDADOR].intervalo_s
        agendador = Agendador(
            self._registro,
            motor,
            batimentos,
            parar_agendador,
            fatal,
            intervalo_agendador,
            detector=DetectorDeSalto(config.limite_salto_relogio_s, intervalo_agendador),
            ao_saltar=criar_gancho_de_salto(
                self._recuperacao, motor, token, self._registro, encerramento.solicitar, janela
            ),
        )
        vigia = Vigia(
            motor,
            token,
            batimentos,
            self.arquivo_heartbeat,
            parar_vigia,
            self._pedir,
            config.intervalo_vigia_s,
            limites=config.componentes,
            ativos=[AGENDADOR, *(fila.value for fila in Fila)],
            trava=trava,
            intervalo_trava_s=config.componentes["verificador_trava"].intervalo_s,
            ao_perder_trava=encerramento.parar_novas_operacoes,
            ao_concluir=self._alimentar_watchdog,
        )

        restaurar_sinais: Callable[[], None] = lambda: None  # noqa: E731
        if self._instalar_sinais:
            restaurar_sinais = sinais.instalar(
                lambda sinal: self._pedir(CodigoSaida.NORMAL, f"sinal {sinal.name}")
            )
        try:
            workers.iniciar()
            agendador.iniciar()
            vigia.iniciar()
            self._notificar("READY=1")
            self.pronto.set()
            _log.info("servico_iniciado", epoca=token, instancia=self.instancia_id)

            encerramento.aguardar_pedido()
            parar_vigia.set()
            self._avisar_parada()
            codigo_final = encerramento.executar()
            agendador.aguardar(config.graca_encerramento_s)
            vigia.aguardar(config.graca_encerramento_s)
            _log.info("servico_encerrado", codigo=codigo_final)
            return codigo_final
        finally:
            restaurar_sinais()
