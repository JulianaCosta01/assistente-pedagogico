"""Salto de relógio reexecuta a recuperação (D-45).

O gancho é entregue ao agendador (``ao_saltar``). Ele reexecuta os
procedimentos marcados com ``repetir_apos_salto``, com os workers ativos. Falha
comum gera alerta e o serviço segue; época vencida solicita o encerramento.
"""

from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import Engine

from assistente_pedagogico.operacao.barreira import codigo_da_falha
from assistente_pedagogico.operacao.inicializacao import CodigoSaida
from assistente_pedagogico.operacao.logs import obter_logger
from assistente_pedagogico.operacao.recuperacao import FalhaNaRecuperacao, RegistroDeRecuperacao
from assistente_pedagogico.operacao.registros import Gravidade, registrar_alerta
from assistente_pedagogico.tarefas.tipos import RegistroDeTipos

_log = obter_logger("gancho_salto")

Solicitar = Callable[[CodigoSaida, str, str | None], object]


def criar_gancho_de_salto(
    recuperacao: RegistroDeRecuperacao,
    motor: Engine,
    epoca: int,
    registro: RegistroDeTipos,
    solicitar_encerramento: Solicitar,
    janela_alerta: timedelta,
) -> Callable[[float], None]:
    def ao_saltar(salto_s: float) -> None:
        try:
            recuperacao.executar_todos(motor, epoca, registro, somente_apos_salto=True)
            _log.info("recuperacao_apos_salto_concluida", salto_s=round(salto_s, 1))
        except FalhaNaRecuperacao as falha:
            if codigo_da_falha(falha) is CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA:
                solicitar_encerramento(
                    CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA,
                    "época vencida na recuperação após salto de relógio",
                    "agendador",
                )
                return
            try:
                with motor.begin() as conexao:
                    registrar_alerta(
                        conexao,
                        "falha_na_recuperacao_apos_salto",
                        Gravidade.CRITICO,
                        f"Falha no procedimento {falha.procedimento} após salto de relógio",
                        janela_alerta,
                    )
            except Exception as erro:
                _log.warning("falha_ao_registrar_alerta", erro=type(erro).__name__)

    return ao_saltar
