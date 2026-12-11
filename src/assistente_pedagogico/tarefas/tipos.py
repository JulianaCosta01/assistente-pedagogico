"""Registro de tipos de tarefa (D-29, D-30, D-31).

Cada tipo declara a fila, o executor, a política de tentativas, a validade
padrão e o que acontece quando a tarefa vence. A política fica no código,
versionada e testada junto do executor.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import Connection, Engine, text

from assistente_pedagogico.tarefas import repositorio
from assistente_pedagogico.tarefas.repositorio import Tarefa


class Fila(StrEnum):
    """Filas da arquitetura (seção 8), cada uma com concorrência 1."""

    INTERATIVA = "interativa"
    GERACAO = "geracao"
    ENVIO = "envio"
    PESADA = "pesada"
    MANUTENCAO = "manutencao"


class AoVencer(StrEnum):
    """Estado da tarefa que passou da validade sem ser executada (D-31)."""

    EXPIRAR = "expirada"
    CONSULTAR_PROFESSORA = "aguardando_professora"


@dataclass(frozen=True)
class ContextoExecucao:
    """O que um executor recebe além da tarefa."""

    motor: Engine
    epoca: int
    cancelado: threading.Event
    batimento: Callable[[], None]


Executor = Callable[[Tarefa, ContextoExecucao], None]

ESPERAS_PADRAO = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15))
MAX_EXECUCOES_PADRAO = 4


@dataclass(frozen=True)
class TipoTarefa:
    nome: str
    fila: Fila
    executor: Executor
    max_execucoes: int = MAX_EXECUCOES_PADRAO
    esperas: tuple[timedelta, ...] = ESPERAS_PADRAO
    validade_padrao: timedelta | None = None
    ao_vencer: AoVencer = AoVencer.EXPIRAR

    def __post_init__(self) -> None:
        if not self.nome.strip():
            raise ValueError("o tipo precisa de nome")
        if self.max_execucoes < 1:
            raise ValueError("max_execucoes precisa ser ao menos 1")
        if len(self.esperas) != self.max_execucoes - 1:
            raise ValueError("é preciso uma espera para cada nova tentativa")


class TipoDesconhecido(KeyError):
    """Tipo de tarefa não registrado."""


@dataclass
class RegistroDeTipos:
    _tipos: dict[str, TipoTarefa] = field(default_factory=dict)

    def registrar(self, tipo: TipoTarefa) -> None:
        if tipo.nome in self._tipos:
            raise ValueError(f"tipo já registrado: {tipo.nome}")
        self._tipos[tipo.nome] = tipo

    def obter(self, nome: str) -> TipoTarefa:
        try:
            return self._tipos[nome]
        except KeyError:
            raise TipoDesconhecido(nome) from None

    def __contains__(self, nome: object) -> bool:
        return nome in self._tipos

    def tipos_da_fila(self, fila: Fila) -> list[str]:
        return sorted(t.nome for t in self._tipos.values() if t.fila is fila)

    def tipos_por_acao_ao_vencer(self, acao: AoVencer) -> list[str]:
        return sorted(t.nome for t in self._tipos.values() if t.ao_vencer is acao)


def criar_tarefa(
    conexao: Connection,
    registro: RegistroDeTipos,
    tipo: str,
    chave_idempotencia: str,
    parametros: dict[str, Any] | None = None,
    agendada_para: datetime | None = None,
    valida_ate: datetime | None = None,
) -> int | None:
    """Cria a tarefa de um tipo registrado; recusa tipo desconhecido.

    Sem ``valida_ate`` explícito, usa a validade padrão do tipo a partir do
    horário agendado. Devolve None se a chave de idempotência já existe.
    """
    definicao = registro.obter(tipo)
    if valida_ate is None and definicao.validade_padrao is not None:
        if agendada_para is None:
            agendada_para = conexao.execute(text("SELECT now()")).scalar_one()
        valida_ate = agendada_para + definicao.validade_padrao
    return repositorio.criar(
        conexao, tipo, chave_idempotencia, parametros, agendada_para, valida_ate=valida_ate
    )
