"""Criação, reivindicação e conclusão de tarefas.

Todas as funções recebem uma conexão do motor do serviço, que declara a época
em cada transação; o banco recusa escrita de época vencida (D-22).
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, bindparam, text

LEASE_PADRAO = timedelta(minutes=5)


@dataclass(frozen=True)
class Tarefa:
    id: int
    tipo: str
    parametros: dict[str, Any]
    tentativas: int
    epoca_dono: int


def criar(
    conexao: Connection,
    tipo: str,
    chave_idempotencia: str,
    parametros: dict[str, Any] | None = None,
    agendada_para: datetime | None = None,
) -> int | None:
    """Cria a tarefa; devolve None se a chave de idempotência já existe."""
    linha = conexao.execute(
        text(
            "INSERT INTO principal.tarefa (tipo, chave_idempotencia, parametros, agendada_para) "
            "VALUES (:tipo, :chave, CAST(:parametros AS jsonb), COALESCE(:agendada_para, now())) "
            "ON CONFLICT (chave_idempotencia) DO NOTHING RETURNING id"
        ),
        {
            "tipo": tipo,
            "chave": chave_idempotencia,
            "parametros": json.dumps(parametros or {}),
            "agendada_para": agendada_para,
        },
    ).first()
    return None if linha is None else int(linha[0])


def reivindicar(
    conexao: Connection,
    epoca: int,
    tipos: Sequence[str] | None = None,
    lease: timedelta = LEASE_PADRAO,
) -> Tarefa | None:
    """Reivindica a próxima tarefa disponível para esta época.

    Disponível: ``pronta`` e já agendada; ou ``executando`` com lease vencido
    ou com dono de época anterior (retomada imediata após troca de instância).
    """
    filtro_tipo = "AND tipo IN :tipos" if tipos else ""
    consulta = text(
        f"""
        UPDATE principal.tarefa
           SET estado = 'executando',
               epoca_dono = :epoca,
               lease_ate = now() + :lease,
               tentativas = tentativas + 1
         WHERE id = (
                SELECT id FROM principal.tarefa
                 WHERE agendada_para <= now()
                   AND (estado = 'pronta'
                        OR (estado = 'executando'
                            AND (epoca_dono < :epoca OR lease_ate < now())))
                   {filtro_tipo}
                 ORDER BY agendada_para, id
                 FOR UPDATE SKIP LOCKED
                 LIMIT 1)
        RETURNING id, tipo, parametros, tentativas, epoca_dono
        """  # noqa: S608 (filtro_tipo é fixo; valores vão por parâmetro)
    )
    parametros: dict[str, Any] = {"epoca": epoca, "lease": lease}
    if tipos:
        consulta = consulta.bindparams(bindparam("tipos", expanding=True))
        parametros["tipos"] = list(tipos)
    linha = conexao.execute(consulta, parametros).first()
    if linha is None:
        return None
    return Tarefa(
        id=int(linha.id),
        tipo=str(linha.tipo),
        parametros=dict(linha.parametros),
        tentativas=int(linha.tentativas),
        epoca_dono=int(linha.epoca_dono),
    )


def concluir(conexao: Connection, tarefa_id: int, epoca: int) -> bool:
    """Conclui a tarefa se ela ainda pertence a esta época. False se não pertence."""
    resultado = conexao.execute(
        text(
            "UPDATE principal.tarefa "
            "   SET estado = 'concluida', concluida_em = now(), lease_ate = NULL "
            " WHERE id = :id AND estado = 'executando' AND epoca_dono = :epoca"
        ),
        {"id": tarefa_id, "epoca": epoca},
    )
    return resultado.rowcount == 1
