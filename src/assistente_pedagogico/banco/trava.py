"""Trava de instância com conexão dedicada (D-22).

A trava é um advisory lock de sessão numa conexão própria, fora do pool, em
autocommit (nunca fica com transação aberta), com TCP keepalive e sem timeout
de inatividade. Se a conexão cair, o PostgreSQL libera a trava; a garantia de
que a instância antiga não grava mais vem do fencing por época, não da trava.

A verificação periódica (a cada 30 s) e o encerramento em caso de perda são
responsabilidade do vigia (etapa 2); aqui fica o método ``verificar()``.
"""

from __future__ import annotations

from types import TracebackType

import psycopg

from assistente_pedagogico.banco.epoca import CHAVE_TRAVA
from assistente_pedagogico.banco.sessao import EpocaDaInstancia

_PARAMETROS_CONEXAO = {
    "autocommit": True,
    "application_name": "assistente-trava",
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
    "connect_timeout": 10,
    "options": "-c idle_session_timeout=0 -c statement_timeout=10000",
}

_CONSULTA_TRAVA_DETIDA = """
SELECT EXISTS (
    SELECT 1 FROM pg_locks
     WHERE locktype = 'advisory'
       AND pid = pg_backend_pid()
       AND database = (SELECT oid FROM pg_database WHERE datname = current_database())
       AND classid = %s AND objid = %s AND objsubid = 2
       AND granted
)
"""


class TravaIndisponivel(RuntimeError):
    """Outra instância detém a trava."""


class TravaInstancia:
    def __init__(self, conninfo: str, instancia_id: str) -> None:
        self._conninfo = conninfo
        self.instancia_id = instancia_id
        self._conexao: psycopg.Connection | None = None

    @property
    def pid(self) -> int | None:
        """PID do processo servidor da conexão da trava (para diagnóstico)."""
        return None if self._conexao is None else self._conexao.info.backend_pid

    def adquirir(self) -> bool:
        """Tenta obter a trava. Devolve False se outra instância a detém."""
        if self._conexao is not None:
            raise RuntimeError("A trava já foi adquirida por esta instância.")
        conexao = psycopg.connect(self._conninfo, **_PARAMETROS_CONEXAO)  # type: ignore[arg-type]
        linha = conexao.execute("SELECT pg_try_advisory_lock(%s, %s)", CHAVE_TRAVA).fetchone()
        if linha != (True,):
            conexao.close()
            return False
        self._conexao = conexao
        return True

    def assumir_epoca(self) -> int:
        """Incrementa a época no banco e devolve o fencing token desta instância."""
        if self._conexao is None:
            raise RuntimeError("Adquira a trava antes de assumir a época.")
        linha = self._conexao.execute(
            "SELECT principal.assumir_epoca(%s)", (self.instancia_id,)
        ).fetchone()
        if linha is None:
            raise RuntimeError("assumir_epoca não devolveu valor.")
        return int(linha[0])

    def verificar(self) -> bool:
        """True se a conexão responde e a trava continua pertencendo a ela."""
        if self._conexao is None or self._conexao.closed:
            return False
        try:
            linha = self._conexao.execute(_CONSULTA_TRAVA_DETIDA, CHAVE_TRAVA).fetchone()
        except psycopg.Error:
            return False
        return linha == (True,)

    def liberar(self) -> None:
        if self._conexao is None:
            return
        try:
            if not self._conexao.closed:
                self._conexao.execute("SELECT pg_advisory_unlock(%s, %s)", CHAVE_TRAVA)
        except psycopg.Error:
            pass  # conexão perdida: o servidor já liberou a trava
        finally:
            self._conexao.close()
            self._conexao = None

    def __enter__(self) -> TravaInstancia:
        return self

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        erro: BaseException | None,
        rastro: TracebackType | None,
    ) -> None:
        self.liberar()


def assumir_instancia(trava: TravaInstancia, epoca: EpocaDaInstancia) -> int:
    """Passos 2 e 3 da inicialização: obter a trava e, antes de qualquer
    recuperação, assumir a nova época (fencing token)."""
    if not trava.adquirir():
        raise TravaIndisponivel("Outra instância do assistente já está em execução.")
    token = trava.assumir_epoca()
    epoca.definir(token)
    return token
