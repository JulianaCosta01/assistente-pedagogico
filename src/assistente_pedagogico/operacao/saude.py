"""Indicadores de saúde, somente leitura (seção 8 da arquitetura, E2B-10).

Lê o que o próprio banco já guarda: fila de tarefas, falhas, quarentena,
incidentes recentes, heartbeats, época vigente e alertas não entregues. Não
grava nada, então pode rodar com o serviço ligado ou desligado. O resultado é
um dicionário pronto para virar JSON.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, text

from assistente_pedagogico.tarefas.repositorio import MOTIVO_QUARENTENA
from assistente_pedagogico.tarefas.tipos import RegistroDeTipos

ESTADOS_ABERTOS = ("agendada", "pronta", "executando", "aguardando_professora")


def _iso(valor: datetime | None) -> str | None:
    return None if valor is None else valor.astimezone(UTC).isoformat()


def coletar_saude(conexao: Connection, registro: RegistroDeTipos | None = None) -> dict[str, Any]:
    agora: datetime = conexao.execute(text("SELECT now()")).scalar_one()

    controle = conexao.execute(
        text("SELECT epoca, instancia_id, iniciada_em FROM principal.controle_instancia")
    ).one()

    por_tipo: dict[str, dict[str, int]] = {}
    for linha in conexao.execute(
        text(
            "SELECT tipo, estado, count(*) AS total FROM principal.tarefa "
            "WHERE estado = ANY(:abertos) GROUP BY tipo, estado ORDER BY tipo, estado"
        ),
        {"abertos": list(ESTADOS_ABERTOS)},
    ):
        por_tipo.setdefault(linha.tipo, {})[linha.estado] = int(linha.total)

    por_fila: dict[str, dict[str, int]] = {}
    for tipo, estados in por_tipo.items():
        fila = registro.obter(tipo).fila.value if registro and tipo in registro else "desconhecida"
        destino = por_fila.setdefault(fila, {})
        for estado, total in estados.items():
            destino[estado] = destino.get(estado, 0) + total

    pronta_mais_antiga = conexao.execute(
        text(
            "SELECT min(agendada_para) FROM principal.tarefa "
            "WHERE estado = 'pronta' AND agendada_para <= now()"
        )
    ).scalar_one()

    falhas = conexao.execute(
        text(
            "SELECT count(*) FILTER (WHERE erro IS DISTINCT FROM :q) AS falhou, "
            "       count(*) FILTER (WHERE erro = :q) AS quarentena "
            "FROM principal.tarefa WHERE estado = 'falhou'"
        ),
        {"q": MOTIVO_QUARENTENA},
    ).one()

    incidentes = {
        linha.tipo: int(linha.total)
        for linha in conexao.execute(
            text(
                "SELECT tipo, count(*) AS total FROM principal.incidente "
                "WHERE ocorrido_em > now() - interval '24 hours' GROUP BY tipo ORDER BY tipo"
            )
        )
    }

    heartbeats = [
        {
            "componente": linha.componente,
            "epoca": int(linha.epoca),
            "atualizado_em": _iso(linha.atualizado_em),
            "idade_s": round((agora - linha.atualizado_em).total_seconds(), 1),
        }
        for linha in conexao.execute(
            text(
                "SELECT componente, epoca, atualizado_em FROM principal.heartbeat_componente "
                "ORDER BY componente"
            )
        )
    ]

    alertas = [
        {
            "chave": linha.chave,
            "gravidade": linha.gravidade,
            "resumo": linha.resumo,
            "ocorrencias": int(linha.ocorrencias),
            "ultima_em": _iso(linha.ultima_em),
        }
        for linha in conexao.execute(
            text(
                "SELECT chave, gravidade, resumo, ocorrencias, ultima_em FROM principal.alerta "
                "WHERE entregue_em IS NULL ORDER BY ultima_em DESC"
            )
        )
    ]

    return {
        "agora": _iso(agora),
        "instancia": {
            "epoca": int(controle.epoca),
            "instancia_id": controle.instancia_id,
            "iniciada_em": _iso(controle.iniciada_em),
        },
        "tarefas": {
            "abertas_por_tipo": por_tipo,
            "abertas_por_fila": por_fila,
            "pronta_mais_antiga_s": (
                None
                if pronta_mais_antiga is None
                else round((agora - pronta_mais_antiga).total_seconds(), 1)
            ),
            "falhou": int(falhas.falhou),
            "quarentena": int(falhas.quarentena),
        },
        "incidentes_24h": incidentes,
        "heartbeats": heartbeats,
        "alertas_nao_entregues": alertas,
    }
