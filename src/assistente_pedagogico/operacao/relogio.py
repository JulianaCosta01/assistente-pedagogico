"""Detecção de salto de relógio (arquitetura, seção 8.2).

Compara o relógio de parede com o monotônico entre duas verificações:

- mudança no relógio do sistema: os dois relógios divergem;
- suspensão no Linux: o monotônico para durante a suspensão, o de parede não;
- suspensão no Windows (onde o monotônico continua contando) ou processo
  pausado: a volta demora muito mais que o intervalo esperado.
"""

import time
from collections.abc import Callable


class DetectorDeSalto:
    def __init__(
        self,
        limite_s: float,
        intervalo_esperado_s: float,
        parede: Callable[[], float] = time.time,
        monotonico: Callable[[], float] = time.monotonic,
    ) -> None:
        if limite_s <= 0 or intervalo_esperado_s <= 0:
            raise ValueError("limite e intervalo precisam ser positivos")
        self._limite = limite_s
        self._intervalo = intervalo_esperado_s
        self._parede = parede
        self._monotonico = monotonico
        self._anterior: tuple[float, float] | None = None

    def verificar(self) -> float | None:
        """Devolve o tamanho do salto em segundos, ou None se não houve salto."""
        agora = (self._parede(), self._monotonico())
        anterior, self._anterior = self._anterior, agora
        if anterior is None:
            return None
        delta_parede = agora[0] - anterior[0]
        delta_monotonico = agora[1] - anterior[1]
        divergencia = abs(delta_parede - delta_monotonico)
        atraso = max(delta_parede, delta_monotonico) - self._intervalo
        salto = max(divergencia, atraso)
        return salto if salto > self._limite else None
