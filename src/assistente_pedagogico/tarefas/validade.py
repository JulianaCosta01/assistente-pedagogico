"""Validade das tarefas (D-12, D-31; RN-12).

Uma tarefa que passou da validade sem ser executada nunca é executada como se
estivesse no prazo: vai para ``aguardando_professora`` quando o tipo exige
consulta, ou para ``expirada`` nos demais casos. Tarefas em execução não são
afetadas: terminam normalmente.
"""

from dataclasses import dataclass

from sqlalchemy import Connection, text

from assistente_pedagogico.operacao.logs import obter_logger
from assistente_pedagogico.tarefas.tipos import AoVencer, RegistroDeTipos

_log = obter_logger("validade")


@dataclass(frozen=True)
class ResultadoValidade:
    aguardando_professora: list[int]
    expiradas: list[int]


def aplicar_validade(conexao: Connection, registro: RegistroDeTipos) -> ResultadoValidade:
    consultar = registro.tipos_por_acao_ao_vencer(AoVencer.CONSULTAR_PROFESSORA)
    linhas = conexao.execute(
        text(
            """
            UPDATE principal.tarefa
               SET estado = CASE WHEN tipo = ANY(CAST(:consultar AS text[]))
                                 THEN 'aguardando_professora' ELSE 'expirada' END
             WHERE estado IN ('pronta', 'agendada')
               AND valida_ate IS NOT NULL
               AND valida_ate < now()
            RETURNING id, estado
            """
        ),
        {"consultar": consultar},
    ).all()
    resultado = ResultadoValidade(
        aguardando_professora=sorted(
            int(linha.id) for linha in linhas if linha.estado == "aguardando_professora"
        ),
        expiradas=sorted(int(linha.id) for linha in linhas if linha.estado == "expirada"),
    )
    if linhas:
        _log.info(
            "tarefas_vencidas",
            aguardando_professora=resultado.aguardando_professora,
            expiradas=resultado.expiradas,
        )
    return resultado
