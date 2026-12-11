"""Notificações ao systemd pelo ``NOTIFY_SOCKET`` (D-50), sem dependências.

O serviço envia ``READY=1`` quando todos os componentes subiram,
``WATCHDOG=1`` a cada ciclo do vigia que terminou bem (verificações críticas e
heartbeats gravados no PostgreSQL) e ``STOPPING=1`` ao começar a encerrar.

Fora do systemd (variável ausente) e no Windows, nada é enviado.
"""

import os
import sys

from assistente_pedagogico.operacao.logs import obter_logger

_log = obter_logger("systemd")

TIMEOUT_ENVIO_S = 1.0

if sys.platform == "win32":

    def enviar(mensagem: str) -> bool:
        """No Windows não existe ``NOTIFY_SOCKET``: o watchdog é o do WinSW."""
        return False

else:
    import socket

    def _endereco() -> str | None:
        endereco = os.environ.get("NOTIFY_SOCKET")
        if not endereco:
            return None
        if endereco.startswith("@"):  # espaço de nomes abstrato do Linux
            return "\0" + endereco[1:]
        return endereco

    def enviar(mensagem: str) -> bool:
        """Envia a mensagem; devolve False se não há systemd ou se o envio falhou."""
        endereco = _endereco()
        if endereco is None:
            return False
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as conexao:
                # Nunca bloquear: um receptor que não lê não pode travar o vigia
                # nem o encerramento.
                conexao.settimeout(TIMEOUT_ENVIO_S)
                conexao.connect(endereco)
                conexao.sendall(mensagem.encode("utf-8"))
        except OSError as erro:
            _log.warning("falha_ao_notificar_systemd", erro=type(erro).__name__)
            return False
        return True


def notificar(mensagem: str) -> None:
    enviar(mensagem)


def intervalo_do_watchdog_s() -> float | None:
    """``WatchdogSec`` da unidade, se o systemd o passou para este processo."""
    microssegundos = os.environ.get("WATCHDOG_USEC")
    pid = os.environ.get("WATCHDOG_PID")
    if not microssegundos or (pid and pid != str(os.getpid())):
        return None
    try:
        return int(microssegundos) / 1_000_000
    except ValueError:
        return None
