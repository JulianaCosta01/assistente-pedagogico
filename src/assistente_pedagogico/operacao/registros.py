"""Registros operacionais: heartbeat, incidente e alerta (D-32, D-33)."""

import json
import threading
from datetime import timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import Connection, Engine, text

from assistente_pedagogico.banco.epoca import eh_epoca_vencida
from assistente_pedagogico.operacao.logs import obter_logger

_log = obter_logger("registros")


class Gravidade(StrEnum):
    CRITICO = "critico"
    AVISO = "aviso"


def registrar_heartbeat(
    conexao: Connection, componente: str, epoca: int, detalhe: dict[str, Any] | None = None
) -> None:
    conexao.execute(
        text(
            "INSERT INTO principal.heartbeat_componente (componente, epoca, detalhe) "
            "VALUES (:componente, :epoca, CAST(:detalhe AS jsonb)) "
            "ON CONFLICT (componente) DO UPDATE "
            "   SET epoca = EXCLUDED.epoca, atualizado_em = now(), detalhe = EXCLUDED.detalhe"
        ),
        {"componente": componente, "epoca": epoca, "detalhe": json.dumps(detalhe or {})},
    )


def registrar_incidente(
    motor: Engine,
    tipo: str,
    componente: str | None,
    epoca: int | None,
    detalhe: dict[str, Any] | None = None,
    timeout_s: float = 5.0,
) -> bool:
    """Grava o incidente no banco em até ``timeout_s``; senão, no log local.

    Devolve True se gravou no banco. Nunca levanta exceção: é chamado no
    encerramento seguro, quando o banco pode estar fora do ar ou a época vencida.
    """
    resultado: dict[str, BaseException | None] = {}

    def gravar() -> None:
        try:
            with motor.begin() as conexao:
                conexao.execute(
                    text(
                        "INSERT INTO principal.incidente (tipo, componente, epoca, detalhe) "
                        "VALUES (:tipo, :componente, :epoca, CAST(:detalhe AS jsonb))"
                    ),
                    {
                        "tipo": tipo,
                        "componente": componente,
                        "epoca": epoca,
                        "detalhe": json.dumps(detalhe or {}),
                    },
                )
            resultado["erro"] = None
        except Exception as erro:  # o motivo vai para o log da alternativa
            resultado["erro"] = erro

    trabalho = threading.Thread(target=gravar, name="registro-incidente", daemon=True)
    trabalho.start()
    trabalho.join(timeout_s)

    if trabalho.is_alive() or resultado.get("erro") is not None:
        erro = resultado.get("erro")
        if trabalho.is_alive():
            motivo = "timeout"
        elif erro is not None and eh_epoca_vencida(erro):
            motivo = "epoca_vencida"
        else:
            motivo = type(erro).__name__
        _log.error(
            "incidente_registrado_so_no_log",
            tipo=tipo,
            componente=componente,
            epoca=epoca,
            detalhe=detalhe or {},
            motivo=motivo,
        )
        return False
    return True


def registrar_alerta(
    conexao: Connection,
    chave: str,
    gravidade: Gravidade,
    resumo: str,
    janela: timedelta,
) -> bool:
    """Registra um alerta. Dentro da janela, o mesmo alerta só incrementa a contagem.

    Devolve True quando é um alerta novo (a ser entregue), False quando foi
    deduplicado.
    """
    conexao.execute(text("SELECT pg_advisory_xact_lock(hashtext(:chave))"), {"chave": chave})
    existente = conexao.execute(
        text(
            "UPDATE principal.alerta SET ultima_em = now(), ocorrencias = ocorrencias + 1 "
            " WHERE id = (SELECT id FROM principal.alerta "
            "              WHERE chave = :chave AND ultima_em > now() - :janela "
            "              ORDER BY ultima_em DESC LIMIT 1) "
            "RETURNING id"
        ),
        {"chave": chave, "janela": janela},
    ).first()
    if existente is not None:
        return False
    conexao.execute(
        text(
            "INSERT INTO principal.alerta (chave, gravidade, resumo) "
            "VALUES (:chave, :gravidade, :resumo)"
        ),
        {"chave": chave, "gravidade": gravidade.value, "resumo": resumo},
    )
    return True
