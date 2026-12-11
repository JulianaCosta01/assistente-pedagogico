"""Sinais que disparam o desligamento gracioso (D-51).

POSIX: SIGTERM (systemd) e SIGINT. Windows: SIGINT e SIGBREAK (Ctrl+C e
Ctrl+Break, usados por gerenciadores de serviço como o WinSW).

O tratador apenas registra o pedido; todo o trabalho acontece na thread
principal, fora do contexto do sinal.
"""

import signal
import sys
from collections.abc import Callable
from types import FrameType


def sinais_de_desligamento() -> list[signal.Signals]:
    if sys.platform == "win32":
        return [signal.SIGINT, signal.SIGBREAK]
    else:
        return [signal.SIGTERM, signal.SIGINT]


def instalar(ao_sinal: Callable[[signal.Signals], None]) -> Callable[[], None]:
    """Instala os tratadores (só na thread principal) e devolve a restauração."""
    anteriores = {}

    def tratar(numero: int, _quadro: FrameType | None) -> None:
        ao_sinal(signal.Signals(numero))

    for sinal in sinais_de_desligamento():
        anteriores[sinal] = signal.signal(sinal, tratar)

    def restaurar() -> None:
        for sinal, anterior in anteriores.items():
            signal.signal(sinal, anterior)

    return restaurar
