"""Motor de banco do serviço: toda transação declara a época da instância (D-22).

No início de cada transação, o evento ``begin`` executa
``set_config('app.epoca', <época>, true)``, válido só até o fim da transação.
Enquanto a instância não tiver assumido uma época, nada é declarado e o banco
recusa qualquer escrita em tabela de estado (falha fechada).
"""

import threading

from sqlalchemy import URL, Connection, Engine, create_engine, event

from assistente_pedagogico.banco.epoca import PARAMETRO_EPOCA


class EpocaDaInstancia:
    """Fencing token desta instância. Definido uma única vez, ao assumir a época."""

    def __init__(self) -> None:
        self._valor: int | None = None
        self._trava = threading.Lock()

    @property
    def valor(self) -> int | None:
        return self._valor

    def definir(self, valor: int) -> None:
        with self._trava:
            if self._valor is not None:
                raise RuntimeError("A época desta instância já foi definida.")
            if valor < 1:
                raise ValueError("Época inválida.")
            self._valor = valor


def criar_motor(url: URL, epoca: EpocaDaInstancia, tamanho_pool: int = 5) -> Engine:
    """Cria o motor do serviço, que declara a época em toda transação."""
    motor = create_engine(url, pool_size=tamanho_pool, pool_pre_ping=True)

    @event.listens_for(motor, "begin")
    def _declarar_epoca(conexao: Connection) -> None:
        valor = epoca.valor
        if valor is not None:
            conexao.exec_driver_sql(
                "SELECT set_config(%(parametro)s, %(valor)s, true)",
                {"parametro": PARAMETRO_EPOCA, "valor": str(valor)},
            )

    return motor
