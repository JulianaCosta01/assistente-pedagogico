"""Heartbeats em memória dos componentes, lidos pelo vigia (seção 8.2).

Usa o relógio monotônico: a idade de um heartbeat não é afetada por mudanças
no relógio do sistema.
"""

import threading
import time
from collections.abc import Callable


class Batimentos:
    def __init__(self, relogio: Callable[[], float] = time.monotonic) -> None:
        self._ultimos: dict[str, float] = {}
        self._trava = threading.Lock()
        self._relogio = relogio

    def registrar(self, componente: str) -> None:
        with self._trava:
            self._ultimos[componente] = self._relogio()

    def idade_s(self, componente: str) -> float | None:
        with self._trava:
            ultimo = self._ultimos.get(componente)
        return None if ultimo is None else self._relogio() - ultimo

    def componentes(self) -> list[str]:
        with self._trava:
            return sorted(self._ultimos)
