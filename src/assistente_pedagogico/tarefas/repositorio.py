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
    valida_ate: datetime | None = None,
) -> int | None:
    """Cria a tarefa; devolve None se a chave de idempotência já existe."""
    linha = conexao.execute(
        text(
            "INSERT INTO principal.tarefa "
            "       (tipo, chave_idempotencia, parametros, agendada_para, valida_ate) "
            "VALUES (:tipo, :chave, CAST(:parametros AS jsonb), "
            "        COALESCE(:agendada_para, now()), :valida_ate) "
            "ON CONFLICT (chave_idempotencia) DO NOTHING RETURNING id"
        ),
        {
            "tipo": tipo,
            "chave": chave_idempotencia,
            "parametros": json.dumps(parametros or {}),
            "agendada_para": agendada_para,
            "valida_ate": valida_ate,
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
    Tarefa vencida (``valida_ate`` no passado) nunca é reivindicada (RN-12).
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
                   AND (valida_ate IS NULL OR valida_ate > now())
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


# --------------------------------------------------------------------------
# Tentativas, desligamento gracioso e quarentena (D-30, D-35)
# --------------------------------------------------------------------------

MOTIVO_QUARENTENA = "quarentena"
LIMITE_TRAVAMENTOS = 2
TAMANHO_MAXIMO_ERRO = 500


@dataclass(frozen=True)
class ResultadoRecuperacao:
    retomadas: list[int]
    em_quarentena: list[int]


def falhar(
    conexao: Connection,
    tarefa_id: int,
    epoca: int,
    erro: str,
    esperas: Sequence[timedelta],
    max_execucoes: int,
) -> str | None:
    """Registra a falha de uma execução.

    Se ainda houver execuções disponíveis, a tarefa volta a ``pronta`` depois da
    espera correspondente (após a execução N, espera ``esperas[N-1]``). Depois da
    última, fica ``falhou``. Devolve o novo estado, ou None se a tarefa não
    pertence a esta época (nada é alterado).
    """
    if len(esperas) != max_execucoes - 1:
        raise ValueError("é preciso uma espera para cada nova tentativa")
    linha = conexao.execute(
        text(
            """
            UPDATE principal.tarefa
               SET estado = CASE WHEN tentativas >= :max THEN 'falhou' ELSE 'pronta' END,
                   agendada_para = CASE WHEN tentativas >= :max THEN agendada_para
                                        ELSE now() + (CAST(:esperas AS interval[]))[tentativas]
                                   END,
                   epoca_dono = NULL,
                   lease_ate = NULL,
                   erro = :erro
             WHERE id = :id AND estado = 'executando' AND epoca_dono = :epoca
            RETURNING estado
            """
        ),
        {
            "id": tarefa_id,
            "epoca": epoca,
            "max": max_execucoes,
            "esperas": [f"{espera.total_seconds()} seconds" for espera in esperas] or ["0"],
            "erro": erro[:TAMANHO_MAXIMO_ERRO],
        },
    ).first()
    return None if linha is None else str(linha.estado)


def liberar_leases(conexao: Connection, epoca: int) -> int:
    """Desligamento gracioso: devolve as tarefas desta época para ``pronta``.

    Não conta como travamento e não consome a execução interrompida (D-30, D-35).
    """
    resultado = conexao.execute(
        text(
            "UPDATE principal.tarefa "
            "   SET estado = 'pronta', epoca_dono = NULL, lease_ate = NULL, "
            "       tentativas = GREATEST(tentativas - 1, 0) "
            " WHERE estado = 'executando' AND epoca_dono = :epoca"
        ),
        {"epoca": epoca},
    )
    return resultado.rowcount


def recuperar_abandonadas(
    conexao: Connection, epoca: int, limite_travamentos: int = LIMITE_TRAVAMENTOS
) -> ResultadoRecuperacao:
    """Recupera tarefas deixadas em ``executando`` por instâncias anteriores.

    Só existe tarefa assim depois de encerramento abrupto: o desligamento
    gracioso libera os leases antes de sair. Cada recuperação conta um
    travamento; ao atingir o limite, a tarefa vai para quarentena (D-35).

    Deve rodar na inicialização, antes de os workers começarem a reivindicar.
    """
    linhas = conexao.execute(
        text(
            """
            UPDATE principal.tarefa
               SET travamentos = travamentos + 1,
                   estado = CASE WHEN travamentos + 1 >= :limite THEN 'falhou' ELSE 'pronta' END,
                   erro = CASE WHEN travamentos + 1 >= :limite THEN :motivo ELSE erro END,
                   epoca_dono = NULL,
                   lease_ate = NULL
             WHERE estado = 'executando' AND epoca_dono < :epoca
            RETURNING id, estado
            """
        ),
        {"epoca": epoca, "limite": limite_travamentos, "motivo": MOTIVO_QUARENTENA},
    ).all()
    return ResultadoRecuperacao(
        retomadas=sorted(int(linha.id) for linha in linhas if linha.estado == "pronta"),
        em_quarentena=sorted(int(linha.id) for linha in linhas if linha.estado == "falhou"),
    )


def liberar_tarefa(conexao: Connection, tarefa_id: int, epoca: int) -> bool:
    """Devolve uma tarefa específica desta época para ``pronta``.

    Usada no encerramento por travamento para as tarefas de workers saudáveis:
    não conta travamento e não consome a execução interrompida (D-46).
    """
    resultado = conexao.execute(
        text(
            "UPDATE principal.tarefa "
            "   SET estado = 'pronta', epoca_dono = NULL, lease_ate = NULL, "
            "       tentativas = GREATEST(tentativas - 1, 0) "
            " WHERE id = :id AND estado = 'executando' AND epoca_dono = :epoca"
        ),
        {"id": tarefa_id, "epoca": epoca},
    )
    return resultado.rowcount == 1
