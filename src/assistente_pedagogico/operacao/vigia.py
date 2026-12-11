"""Vigia do serviço (arquitetura, seção 8.2; D-47, D-50).

A cada ciclo:

1. grava os heartbeats de todos os componentes em ``heartbeat_componente``,
   numa transação com a época declarada;
2. grava o arquivo de heartbeat (escrita atômica), lido pela supervisão do
   sistema operacional.

Se a gravação no banco falhar, o arquivo não é atualizado: um vigia vivo que não
consegue mais falar com o banco deixa de parecer saudável para o sistema
operacional. Época vencida é fatal (código 21).
"""

import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import Engine

from assistente_pedagogico.banco.epoca import eh_epoca_vencida
from assistente_pedagogico.operacao.batimentos import Batimentos
from assistente_pedagogico.operacao.inicializacao import CodigoSaida
from assistente_pedagogico.operacao.logs import obter_logger
from assistente_pedagogico.operacao.registros import registrar_heartbeat

_log = obter_logger("vigia")

COMPONENTE = "vigia"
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
    ) -> None:
        self._motor = motor
        self._epoca = epoca
        self._batimentos = batimentos
        self.arquivo_heartbeat = arquivo_heartbeat
        self._parar = parar
        self._ao_falhar = ao_falhar
        self._intervalo = intervalo_s
        self._thread = threading.Thread(target=self._laco, name=COMPONENTE, daemon=True)

    # --- etapas do ciclo ------------------------------------------------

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
