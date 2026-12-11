"""Testes da trava de instância com conexão dedicada."""

from collections.abc import Callable, Iterator

import pytest

from assistente_pedagogico.banco.papeis import PAPEL_SERVICO
from assistente_pedagogico.banco.sessao import EpocaDaInstancia
from assistente_pedagogico.banco.trava import TravaIndisponivel, TravaInstancia, assumir_instancia
from suporte.cluster_postgres import ClusterPostgres

pytestmark = pytest.mark.integracao

NovaTrava = Callable[[str], TravaInstancia]


@pytest.fixture
def nova_trava(cluster_provisionado: ClusterPostgres, banco_migrado: str) -> Iterator[NovaTrava]:
    criadas: list[TravaInstancia] = []

    def criar(instancia_id: str) -> TravaInstancia:
        trava = TravaInstancia(cluster_provisionado.dsn(PAPEL_SERVICO, banco_migrado), instancia_id)
        criadas.append(trava)
        return trava

    yield criar
    for trava in criadas:
        trava.liberar()


def _derrubar_conexao(cluster: ClusterPostgres, pid: int) -> None:
    with cluster.conectar() as c:
        c.execute("SELECT pg_terminate_backend(%s)", (pid,))


def test_somente_uma_instancia_obtem_a_trava(nova_trava: NovaTrava) -> None:
    a, b = nova_trava("a"), nova_trava("b")
    assert a.adquirir() is True
    assert b.adquirir() is False


def test_trava_liberada_pode_ser_obtida_por_outra(nova_trava: NovaTrava) -> None:
    a, b = nova_trava("a"), nova_trava("b")
    assert a.adquirir()
    a.liberar()
    assert b.adquirir()


def test_assumir_instancia_define_a_epoca(nova_trava: NovaTrava) -> None:
    epoca = EpocaDaInstancia()
    token = assumir_instancia(nova_trava("a"), epoca)
    assert token >= 1
    assert epoca.valor == token


def test_segunda_instancia_recebe_erro_claro(nova_trava: NovaTrava) -> None:
    assumir_instancia(nova_trava("a"), EpocaDaInstancia())
    with pytest.raises(TravaIndisponivel):
        assumir_instancia(nova_trava("b"), EpocaDaInstancia())


def test_epocas_crescem_a_cada_instancia(nova_trava: NovaTrava) -> None:
    primeira = nova_trava("a")
    token_a = assumir_instancia(primeira, EpocaDaInstancia())
    primeira.liberar()
    token_b = assumir_instancia(nova_trava("b"), EpocaDaInstancia())
    assert token_b == token_a + 1


def test_assumir_epoca_sem_trava_e_recusado(nova_trava: NovaTrava) -> None:
    with pytest.raises(RuntimeError, match="Adquira a trava"):
        nova_trava("a").assumir_epoca()


def test_verificar_detecta_perda_da_conexao(
    nova_trava: NovaTrava, cluster_provisionado: ClusterPostgres
) -> None:
    a = nova_trava("a")
    assert a.adquirir()
    assert a.verificar() is True
    assert a.pid is not None

    _derrubar_conexao(cluster_provisionado, a.pid)

    assert a.verificar() is False
    assert nova_trava("b").adquirir(), "o servidor deveria ter liberado a trava"


def test_conexao_da_trava_nao_tem_timeout_de_inatividade(nova_trava: NovaTrava) -> None:
    a = nova_trava("a")
    assert a.adquirir()
    conexao = a._conexao
    assert conexao is not None
    assert conexao.execute("SHOW idle_session_timeout").fetchone() == ("0",)
    assert conexao.info.transaction_status.name == "IDLE"
