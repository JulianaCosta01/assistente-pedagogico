"""Vigia do serviço (arquitetura, seção 8.2; D-47, D-50).

A cada ciclo:

1. grava os heartbeats de todos os componentes em ``heartbeat_componente``,
   numa transação com a época declarada;
2. grava o arquivo de heartbeat (escrita atômica), lido pela supervisão do
   sistema operacional.

Antes disso, no intervalo do verificador, confere a trava e a época (D-47).
Ao detectar a perda, interrompe imediatamente novas operações
(``ao_perder_trava``) e só então solicita o encerramento (código 21). Entre a
perda da trava e o incremento da época pela nova instância, o banco ainda aceita
a época antiga: nessa janela, a proteção é a parada imediata.

Também confere a idade do heartbeat de cada componente ativo contra o seu
limite (tabela 8.2). Componente travado é fatal (código 20).

Se a gravação no banco falhar, o arquivo não é atualizado: um vigia vivo que não
consegue mais falar com o banco deixa de parecer saudável para o sistema
operacional. Época vencida é fatal (código 21).
"""

import os
import threading
import time
from collections.abc import Callable, Collection, Mapping
from pathlib import Path

from sqlalchemy import Engine, text

from assistente_pedagogico.banco.epoca import eh_epoca_vencida
from assistente_pedagogico.banco.trava import TravaInstancia
from assistente_pedagogico.configuracao import LimiteComponente
from assistente_pedagogico.operacao.batimentos import Batimentos
from assistente_pedagogico.operacao.inicializacao import CodigoSaida
from assistente_pedagogico.operacao.logs import obter_logger
from assistente_pedagogico.operacao.registros import registrar_heartbeat

_log = obter_logger("vigia")

COMPONENTE = "vigia"
COMPONENTE_TRAVA = "verificador_trava"
NOME_ARQUIVO_HEARTBEAT = "vigia.heartbeat"

AoFalhar = Callable[[CodigoSaida, str, str | None], None]


class Vigia:
    def __init__(
        self,
        motor: Engine,
        epoca: int,
        batimentos: Batimentos,
        arquivo_heartbeat: Path,
        parar: threading.Event,
        ao_falhar: AoFalhar,
        intervalo_s: float,
        limites: Mapping[str, LimiteComponente] | None = None,
        ativos: Collection[str] = (),
        relogio: Callable[[], float] = time.monotonic,
        trava: TravaInstancia | None = None,
        intervalo_trava_s: float = 30.0,
        ao_perder_trava: Callable[[], None] | None = None,
        ao_concluir: Callable[[], None] | None = None,
    ) -> None:
        """``ao_concluir`` só é chamado depois de um ciclo inteiro bem-sucedido
        (D-50): é por ele que o watchdog do sistema operacional é alimentado."""
        self._ao_concluir = ao_concluir
        self._falhou = False
        self._trava = trava
        self._intervalo_trava = intervalo_trava_s
        self._ao_perder_trava = ao_perder_trava
        self._ultima_verificacao_trava: float | None = None
        self._limites = dict(limites or {})
        desconhecidos = set(ativos) - set(self._limites)
        if desconhecidos:
            raise ValueError(f"componentes ativos sem limite: {sorted(desconhecidos)}")
        self._ativos = tuple(ativos)
        self._relogio = relogio
        self._inicio = relogio()
        self._motor = motor
        self._epoca = epoca
        self._batimentos = batimentos
        self.arquivo_heartbeat = arquivo_heartbeat
        self._parar = parar
        self._ao_falhar_externo = ao_falhar
        self._intervalo = intervalo_s
        self._thread = threading.Thread(target=self._laco, name=COMPONENTE, daemon=True)

    def _ao_falhar(self, codigo: CodigoSaida, motivo: str, componente: str | None) -> None:
        self._falhou = True  # depois de uma falha, o watchdog nunca mais é alimentado
        self._ao_falhar_externo(codigo, motivo, componente)

    # --- etapas do ciclo ------------------------------------------------

    def verificar_trava_e_epoca(self) -> str | None:
        """Devolve o motivo da perda, ou None se a trava e a época estão íntegras."""
        if self._trava is None:
            return None
        self._batimentos.registrar(COMPONENTE_TRAVA)
        if not self._trava.verificar():
            return "perda da conexão da trava de instância"
        try:
            with self._motor.connect() as conexao:
                atual = conexao.execute(
                    text("SELECT epoca FROM principal.controle_instancia WHERE id = 1")
                ).scalar_one()
        except Exception as erro:
            _log.warning("vigia_falha_ao_ler_a_epoca", erro=type(erro).__name__)
            return None  # banco indisponível: o watchdog do SO deixa de ser alimentado
        if int(atual) != self._epoca:
            return f"época trocada no banco: {atual} (esta instância: {self._epoca})"
        return None

    def _verificacao_da_trava_devida(self) -> bool:
        agora = self._relogio()
        if (
            self._ultima_verificacao_trava is None
            or agora - self._ultima_verificacao_trava >= self._intervalo_trava
        ):
            self._ultima_verificacao_trava = agora
            return True
        return False

    def componente_travado(self) -> tuple[str, float] | None:
        """Primeiro componente ativo cujo heartbeat passou do limite, e a idade."""
        desde_o_inicio = self._relogio() - self._inicio
        for componente in self._ativos:
            limite = self._limites[componente].limite_s
            idade = self._batimentos.idade_s(componente)
            atraso = desde_o_inicio if idade is None else idade
            if atraso > limite:
                return componente, atraso
        return None

    def persistir_batimentos(self) -> None:
        """Grava todos os heartbeats numa única transação, com a época declarada."""
        with self._motor.begin() as conexao:
            for componente in self._batimentos.componentes():
                idade = self._batimentos.idade_s(componente)
                registrar_heartbeat(
                    conexao,
                    componente,
                    self._epoca,
                    {"idade_s": None if idade is None else round(idade, 2)},
                )

    def gravar_arquivo(self) -> None:
        """Escrita atômica: arquivo temporário e troca."""
        temporario = self.arquivo_heartbeat.with_name(self.arquivo_heartbeat.name + ".tmp")
        temporario.write_text(f"{time.time():.3f} {self._epoca}\n", encoding="utf-8")
        os.replace(temporario, self.arquivo_heartbeat)

    def verificar_uma_vez(self) -> bool:
        """Um ciclo do vigia. True se todas as etapas tiveram sucesso."""
        self._batimentos.registrar(COMPONENTE)
        if self._verificacao_da_trava_devida():
            perda = self.verificar_trava_e_epoca()
            if perda is not None:
                if self._ao_perder_trava is not None:
                    self._ao_perder_trava()  # parar novas operações antes de tudo
                _log.error("trava_ou_epoca_perdida", motivo=perda)
                self._ao_falhar(CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA, perda, COMPONENTE_TRAVA)
                return False
        travado = self.componente_travado()
        if travado is not None:
            componente, atraso = travado
            _log.error("componente_travado", componente=componente, atraso_s=round(atraso, 1))
            self._ao_falhar(
                CodigoSaida.TRAVAMENTO, f"{componente} sem heartbeat há {atraso:.0f} s", componente
            )
            return False
        try:
            self.persistir_batimentos()
        except Exception as erro:
            if eh_epoca_vencida(erro):
                self._ao_falhar(
                    CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA, "época vencida ao gravar heartbeats", None
                )
            else:
                _log.warning("vigia_falha_ao_gravar_heartbeats", erro=type(erro).__name__)
            return False
        try:
            self.gravar_arquivo()
        except OSError as erro:
            _log.warning("vigia_falha_no_arquivo_de_heartbeat", erro=type(erro).__name__)
            return False
        if self._falhou:
            return False
        if self._ao_concluir is not None:
            try:
                self._ao_concluir()
            except Exception as erro:
                _log.warning("vigia_falha_ao_alimentar_o_watchdog", erro=type(erro).__name__)
        return True

    # --- thread ---------------------------------------------------------

    def iniciar(self) -> None:
        self._thread.start()

    def aguardar(self, timeout_s: float) -> bool:
        self._thread.join(timeout_s)
        return not self._thread.is_alive()

    def _laco(self) -> None:
        while not self._parar.is_set():
            self.verificar_uma_vez()
            self._parar.wait(self._intervalo)
