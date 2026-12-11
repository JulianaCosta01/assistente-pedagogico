"""Execução de trabalho pesado em subprocesso com timeout (arquitetura, seção 8).

Toda a árvore do subprocesso é encerrada em timeout, cancelamento, encerramento
seguro e também ao fim normal (descendentes órfãos não sobrevivem):

- POSIX: o subprocesso nasce numa sessão nova; o grupo inteiro recebe SIGKILL.
- Windows: o subprocesso nasce suspenso dentro de um Job Object com
  ``KILL_ON_JOB_CLOSE`` (D-41); o Job inteiro é encerrado. Se o Job não puder
  ser criado, a execução é recusada.

Enquanto espera, chama ``ao_sondar`` periodicamente, o que permite ao worker
manter o heartbeat. Toda execução ativa fica em ``GRUPOS_ATIVOS``, para que o
encerramento seguro (etapa 2B) mate todas de uma vez.
"""

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from assistente_pedagogico.operacao.logs import obter_logger

_log = obter_logger("subprocessos")


@dataclass(frozen=True)
class ResultadoSubprocesso:
    codigo: int | None
    saida: str
    erros: str
    expirou: bool
    cancelado: bool

    @property
    def sucesso(self) -> bool:
        return self.codigo == 0 and not self.expirou and not self.cancelado


def _preparar_isolamento(opcoes: dict[str, Any]) -> Any:
    """Configura o isolamento da árvore e devolve o Job (Windows) ou None (POSIX)."""
    if sys.platform == "win32":
        from assistente_pedagogico.operacao.job_windows import (
            CREATE_NEW_PROCESS_GROUP,
            CREATE_SUSPENDED,
            JobDoWindows,
        )

        opcoes["creationflags"] = CREATE_NEW_PROCESS_GROUP | CREATE_SUSPENDED
        return JobDoWindows()  # falha fechada: sem Job, não executa
    else:
        opcoes["start_new_session"] = True
        return None


def _matar_grupo_posix(pid: int) -> None:
    if sys.platform != "win32":
        with contextlib.suppress(ProcessLookupError):
            os.killpg(pid, signal.SIGKILL)


class _Execucao:
    """Um subprocesso e o mecanismo que mata toda a sua árvore."""

    def __init__(self, comando: Sequence[str], opcoes: dict[str, Any]) -> None:
        self._job: Any = _preparar_isolamento(opcoes)

        try:
            self.processo: subprocess.Popen[str] = subprocess.Popen(  # noqa: S603
                list(comando), **opcoes
            )
        except BaseException:
            self._fechar_job()
            raise

        if self._job is not None:
            try:
                handle = int(getattr(self.processo, "_handle"))  # noqa: B009 (atributo do Windows)
                self._job.associar_e_retomar(handle)
            except BaseException:
                self.processo.kill()
                self._fechar_job()
                raise

    def matar_arvore(self) -> None:
        """Mata o subprocesso e todos os descendentes, mesmo os órfãos."""
        if self._job is not None:
            self._job.encerrar()
            return
        _matar_grupo_posix(self.processo.pid)

    def _fechar_job(self) -> None:
        if self._job is not None:
            self._job.fechar()  # KILL_ON_JOB_CLOSE: fechar também mata os membros
            self._job = None

    def finalizar(self) -> None:
        """Ao fim de toda execução: nenhum descendente sobrevive."""
        self.matar_arvore()
        self._fechar_job()


class GruposAtivos:
    """Execuções em andamento, para o encerramento seguro."""

    def __init__(self) -> None:
        self._execucoes: set[_Execucao] = set()
        self._trava = threading.Lock()

    def adicionar(self, execucao: _Execucao) -> None:
        with self._trava:
            self._execucoes.add(execucao)

    def remover(self, execucao: _Execucao) -> None:
        with self._trava:
            self._execucoes.discard(execucao)

    def quantidade(self) -> int:
        with self._trava:
            return len(self._execucoes)

    def matar_todos(self) -> int:
        with self._trava:
            execucoes = list(self._execucoes)
        for execucao in execucoes:
            execucao.matar_arvore()
        return len(execucoes)


GRUPOS_ATIVOS = GruposAtivos()


def executar(
    comando: Sequence[str],
    timeout_s: float,
    cancelado: threading.Event | None = None,
    ao_sondar: Callable[[], None] | None = None,
    intervalo_sondagem_s: float = 5.0,
    pasta: Path | None = None,
    ambiente: Mapping[str, str] | None = None,
    grupos: GruposAtivos = GRUPOS_ATIVOS,
) -> ResultadoSubprocesso:
    """Executa ``comando`` e devolve o resultado; nunca deixa processos para trás."""
    execucao = _Execucao(
        comando,
        {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "stdin": subprocess.DEVNULL,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "cwd": pasta,
            "env": dict(ambiente) if ambiente is not None else None,
        },
    )
    processo = execucao.processo
    grupos.adicionar(execucao)
    limite = time.monotonic() + timeout_s
    expirou = foi_cancelado = False
    saida = erros = ""
    try:
        while True:
            restante = limite - time.monotonic()
            try:
                saida, erros = processo.communicate(
                    timeout=max(0.01, min(intervalo_sondagem_s, restante))
                )
                break
            except subprocess.TimeoutExpired:
                if ao_sondar is not None:
                    ao_sondar()
                if cancelado is not None and cancelado.is_set():
                    foi_cancelado = True
                elif time.monotonic() >= limite:
                    expirou = True
                if expirou or foi_cancelado:
                    execucao.matar_arvore()
                    try:
                        saida, erros = processo.communicate(timeout=10)
                    except subprocess.TimeoutExpired:
                        processo.kill()
                        saida, erros = processo.communicate()
                    break
    finally:
        execucao.finalizar()
        grupos.remover(execucao)

    if expirou or foi_cancelado:
        _log.warning(
            "subprocesso_interrompido",
            programa=Path(comando[0]).name,
            expirou=expirou,
            cancelado=foi_cancelado,
        )
    return ResultadoSubprocesso(
        codigo=processo.returncode,
        saida=saida or "",
        erros=erros or "",
        expirou=expirou,
        cancelado=foi_cancelado,
    )
