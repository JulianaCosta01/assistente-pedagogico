"""Constantes e erros do fencing por época (D-22).

A garantia está no banco: o trigger ``principal.verificar_epoca()`` recusa toda
escrita cuja época declarada (``app.epoca``) esteja ausente ou vencida.
"""

import psycopg

# Códigos SQLSTATE próprios, levantados pelas funções do banco.
SQLSTATE_EPOCA_VENCIDA = "AP001"
SQLSTATE_TRAVA_AUSENTE = "AP002"
SQLSTATE_TRUNCATE_PROIBIDO = "AP003"

# Chave do advisory lock da instância: pg_try_advisory_lock(int4, int4).
CHAVE_TRAVA = (41020, 1)

# Variável de sessão em que cada transação de escrita declara a sua época.
PARAMETRO_EPOCA = "app.epoca"


def sqlstate_de(erro: BaseException) -> str | None:
    """SQLSTATE de um erro do psycopg, mesmo embrulhado pelo SQLAlchemy."""
    original = getattr(erro, "orig", erro)
    if isinstance(original, psycopg.Error):
        return original.sqlstate
    return None


def eh_epoca_vencida(erro: BaseException) -> bool:
    return sqlstate_de(erro) == SQLSTATE_EPOCA_VENCIDA
