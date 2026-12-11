"""Procedimentos de recuperação extensíveis (D-35, D-44).

A recuperação é uma lista ordenada de procedimentos idempotentes. A lista
padrão recupera tarefas abandonadas por queda e aplica a validade. Etapas
futuras acrescentam seus procedimentos ao fim, sem reescrever a rotina.

Cada procedimento roda na sua própria transação. A primeira falha interrompe
a recuperação e é informada com o nome do procedimento.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, Engine

from assistente_pedagogico.operacao.logs import obter_logger
from assistente_pedagogico.tarefas import repositorio
from assistente_pedagogico.tarefas.tipos import RegistroDeTipos
from assistente_pedagogico.tarefas.validade import aplicar_validade

_log = obter_logger("recuperacao")

Executar = Callable[[Connection, int, RegistroDeTipos], Any]


@dataclass(frozen=True)
class ProcedimentoDeRecuperacao:
    nome: str
    executar: Executar
    repetir_apos_salto: bool = True


class FalhaNaRecuperacao(RuntimeError):
    def __init__(self, procedimento: str, causa: BaseException) -> None:
        super().__init__(f"falha no procedimento de recuperação {procedimento!r}")
        self.procedimento = procedimento
        self.causa = causa


class RegistroDeRecuperacao:
    def __init__(self) -> None:
        self._procedimentos: list[ProcedimentoDeRecuperacao] = []

    def acrescentar(self, procedimento: ProcedimentoDeRecuperacao) -> None:
        if any(p.nome == procedimento.nome for p in self._procedimentos):
            raise ValueError(f"procedimento já registrado: {procedimento.nome}")
        self._procedimentos.append(procedimento)

    def nomes(self) -> list[str]:
        return [p.nome for p in self._procedimentos]

    def executar_todos(
        self,
        motor: Engine,
        epoca: int,
        registro: RegistroDeTipos,
        somente_apos_salto: bool = False,
    ) -> dict[str, Any]:
        """Executa em ordem; a primeira falha levanta ``FalhaNaRecuperacao``."""
        resultados: dict[str, Any] = {}
        for procedimento in self._procedimentos:
            if somente_apos_salto and not procedimento.repetir_apos_salto:
                continue
            try:
                with motor.begin() as conexao:
                    resultados[procedimento.nome] = procedimento.executar(conexao, epoca, registro)
            except Exception as erro:
                _log.error(
                    "recuperacao_falhou",
                    procedimento=procedimento.nome,
                    erro=type(erro).__name__,
                )
                raise FalhaNaRecuperacao(procedimento.nome, erro) from erro
            _log.info("recuperacao_concluida", procedimento=procedimento.nome)
        return resultados


def _recuperar_abandonadas(conexao: Connection, epoca: int, _registro: RegistroDeTipos) -> Any:
    return repositorio.recuperar_abandonadas(conexao, epoca)


def _aplicar_validade(conexao: Connection, _epoca: int, registro: RegistroDeTipos) -> Any:
    return aplicar_validade(conexao, registro)


def recuperacao_padrao() -> RegistroDeRecuperacao:
    """Lista padrão: tarefas abandonadas por queda e, depois, validade."""
    registro = RegistroDeRecuperacao()
    registro.acrescentar(ProcedimentoDeRecuperacao("tarefas_abandonadas", _recuperar_abandonadas))
    registro.acrescentar(ProcedimentoDeRecuperacao("validade_das_tarefas", _aplicar_validade))
    return registro
