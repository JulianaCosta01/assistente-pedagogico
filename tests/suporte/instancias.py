"""Simulação de instâncias do serviço para testes (trava + época + motor)."""

from sqlalchemy import Engine

from assistente_pedagogico.banco.papeis import PAPEL_SERVICO
from assistente_pedagogico.banco.sessao import EpocaDaInstancia, criar_motor
from assistente_pedagogico.banco.trava import TravaInstancia, assumir_instancia
from suporte.bancos import url
from suporte.cluster_postgres import ClusterPostgres


class InstanciaDeTeste:
    """Uma instância do serviço: obtém a trava, assume a época e cria o motor."""

    def __init__(self, cluster: ClusterPostgres, banco: str, nome: str) -> None:
        self.nome = nome
        self.trava = TravaInstancia(cluster.dsn(PAPEL_SERVICO, banco), nome)
        self.epoca = EpocaDaInstancia()
        self.motor: Engine = criar_motor(url(cluster, PAPEL_SERVICO, banco), self.epoca)

    def iniciar(self) -> int:
        return assumir_instancia(self.trava, self.epoca)

    @property
    def token(self) -> int:
        valor = self.epoca.valor
        assert valor is not None, "instância ainda não assumiu a época"
        return valor

    def encerrar(self) -> None:
        self.trava.liberar()
        self.motor.dispose()
