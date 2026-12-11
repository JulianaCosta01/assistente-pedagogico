"""Execução de trabalho pesado em subprocesso com timeout (arquitetura, seção 8).

O subprocesso nasce num grupo próprio (sessão nova no POSIX; novo grupo de
processos no Windows). Timeout, cancelamento ou encerramento seguro matam o
grupo inteiro, inclusive processos netos. Enquanto espera, a função chama
``ao_sondar`` periodicamente, o que permite ao worker manter o heartbeat.

Todo subprocesso ativo fica em ``GRUPOS_ATIVOS``, para que o encerramento
seguro (etapa 2B) mate todos de uma vez.
"""

import contextlib
import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from assistente_pedagogico.operacao.logs import obter_logger

_log = obter_logger("subprocessos")
_NO_WINDOWS = os.name == "nt"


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


def _matar_arvore(processo: subprocess.Popen[str]) -> None:
    """Mata o processo e todos os seus descendentes."""
    if processo.poll() is not None and not _NO_WINDOWS:
        # O líder terminou, mas netos podem seguir vivos no mesmo grupo.
        with contextlib.suppress(ProcessLookupError):
            os.killpg(processo.pid, signal.SIGKILL)
        return
    if _NO_WINDOWS:
        subprocess.run(  # noqa: S603 (comando fixo do sistema)
            ["taskkill", "/PID", str(processo.pid), "/T", "/F"],  # noqa: S607
            capture_output=True,
            check=False,
            timeout=30,
        )
        processo.kill()
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(processo.pid, signal.SIGKILL)


class GruposAtivos:
    """Subprocessos em execução, para o encerramento seguro."""

    def __init__(self) -> None:
        self._processos: set[subprocess.Popen[str]] = set()
        self._trava = threading.Lock()

    def adicionar(self, processo: subprocess.Popen[str]) -> None:
        with self._trava:
            self._processos.add(processo)

    def remover(self, processo: subprocess.Popen[str]) -> None:
        with self._trava:
            self._processos.discard(processo)

    def quantidade(self) -> int:
        with self._trava:
            return len(self._processos)

    def matar_todos(self) -> int:
        with self._trava:
            processos = list(self._processos)
        for processo in processos:
            _matar_arvore(processo)
        return len(processos)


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
    opcoes: dict[str, object] = {}
    if _NO_WINDOWS:
        opcoes["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    else:
        opcoes["start_new_session"] = True

    processo: subprocess.Popen[str] = subprocess.Popen(  # noqa: S603 (comando do chamador)
        list(comando),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=pasta,
        env=dict(ambiente) if ambiente is not None else None,
        **opcoes,  # type: ignore[call-overload]
    )
    grupos.adicionar(processo)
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
                    _matar_arvore(processo)
                    try:
                        saida, erros = processo.communicate(timeout=10)
                    except subprocess.TimeoutExpired:
                        processo.kill()
                        saida, erros = processo.communicate()
                    break
        # Netos que sobreviveram ao fim normal do líder também são encerrados.
        _matar_arvore(processo)
    finally:
        grupos.remover(processo)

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
