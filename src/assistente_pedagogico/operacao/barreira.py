"""Barreira entre a recuperação e os workers (D-40, D-43).

A barreira recebe uma *fábrica* de workers, não os workers prontos: a fábrica
só é chamada depois de todos os procedimentos de recuperação terminarem com
sucesso. Se a recuperação falhar, nenhum worker chega a existir, e nenhuma
tarefa pode ser reivindicada antes de as abandonadas passarem pela contagem de
travamentos.
"""

from collections.abc import Callable
from typing import Any, TypeVar

from sqlalchemy import Engine

from assistente_pedagogico.banco.epoca import eh_epoca_vencida
from assistente_pedagogico.operacao.inicializacao import CodigoSaida
from assistente_pedagogico.operacao.recuperacao import FalhaNaRecuperacao, RegistroDeRecuperacao
from assistente_pedagogico.tarefas.tipos import RegistroDeTipos

T = TypeVar("T")


class BarreiraDeRecuperacao:
    def __init__(
        self,
        recuperacao: RegistroDeRecuperacao,
        motor: Engine,
        epoca: int,
        registro: RegistroDeTipos,
    ) -> None:
        self._recuperacao = recuperacao
        self._motor = motor
        self._epoca = epoca
        self._registro = registro
        self.liberada = False
        self.resultados: dict[str, Any] = {}

    def atravessar(self, fabricar: Callable[[], T]) -> T:
        """Executa a recuperação e, só se tudo der certo, chama a fábrica."""
        if self.liberada:
            raise RuntimeError("a barreira só pode ser atravessada uma vez")
        self.resultados = self._recuperacao.executar_todos(self._motor, self._epoca, self._registro)
        self.liberada = True
        return fabricar()


def codigo_da_falha(falha: FalhaNaRecuperacao) -> CodigoSaida:
    """Época vencida durante a recuperação é perda de época (21); o resto é 13."""
    if eh_epoca_vencida(falha.causa):
        return CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA
    return CodigoSaida.FALHA_NA_RECUPERACAO
