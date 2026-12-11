"""Testes de liberar_tarefa (D-46)."""

from collections.abc import Iterator

import pytest
from sqlalchemy import text

from assistente_pedagogico.tarefas import repositorio
from suporte.cluster_postgres import ClusterPostgres
from suporte.instancias import InstanciaDeTeste

pytestmark = pytest.mark.integracao


@pytest.fixture
def instancia(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> Iterator[InstanciaDeTeste]:
    i = InstanciaDeTeste(cluster_provisionado, banco_migrado, "a")
    i.iniciar()
    yield i
    i.encerrar()


def _situacao(i: InstanciaDeTeste, tarefa_id: int) -> tuple[object, ...]:
    with i.motor.connect() as c:
        return tuple(
            c.execute(
                text(
                    "SELECT estado, tentativas, travamentos, epoca_dono "
                    "FROM principal.tarefa WHERE id = :id"
                ),
                {"id": tarefa_id},
            ).one()
        )


def _duas_em_execucao(i: InstanciaDeTeste) -> tuple[int, int]:
    with i.motor.begin() as c:
        repositorio.criar(c, "teste", "t1")
        repositorio.criar(c, "teste", "t2")
        primeira = repositorio.reivindicar(c, i.token)
        segunda = repositorio.reivindicar(c, i.token)
    assert primeira is not None
    assert segunda is not None
    return primeira.id, segunda.id


def test_libera_so_a_tarefa_indicada(instancia: InstanciaDeTeste) -> None:
    liberada, mantida = _duas_em_execucao(instancia)
    with instancia.motor.begin() as c:
        assert repositorio.liberar_tarefa(c, liberada, instancia.token) is True
    assert _situacao(instancia, liberada) == ("pronta", 0, 0, None)
    assert _situacao(instancia, mantida)[0] == "executando"


def test_nao_libera_tarefa_de_outra_epoca(instancia: InstanciaDeTeste) -> None:
    tarefa_id, _ = _duas_em_execucao(instancia)
    with instancia.motor.begin() as c:
        assert repositorio.liberar_tarefa(c, tarefa_id, instancia.token + 1) is False
    assert _situacao(instancia, tarefa_id)[0] == "executando"


def test_tarefa_ja_concluida_nao_e_liberada(instancia: InstanciaDeTeste) -> None:
    tarefa_id, _ = _duas_em_execucao(instancia)
    with instancia.motor.begin() as c:
        repositorio.concluir(c, tarefa_id, instancia.token)
        assert repositorio.liberar_tarefa(c, tarefa_id, instancia.token) is False
    assert _situacao(instancia, tarefa_id)[0] == "concluida"
