"""Testes do repositório de tarefas."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from assistente_pedagogico.banco.papeis import PAPEL_MIGRACAO
from assistente_pedagogico.tarefas import repositorio
from suporte.cluster_postgres import ClusterPostgres
from suporte.instancias import InstanciaDeTeste

pytestmark = pytest.mark.integracao

NovaInstancia = Callable[[str], InstanciaDeTeste]


@pytest.fixture
def nova_instancia(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> Iterator[NovaInstancia]:
    criadas: list[InstanciaDeTeste] = []

    def criar(nome: str) -> InstanciaDeTeste:
        instancia = InstanciaDeTeste(cluster_provisionado, banco_migrado, nome)
        criadas.append(instancia)
        return instancia

    yield criar
    for instancia in criadas:
        instancia.encerrar()


@pytest.fixture
def instancia(nova_instancia: NovaInstancia) -> InstanciaDeTeste:
    i = nova_instancia("a")
    i.iniciar()
    return i


def _criar(i: InstanciaDeTeste, chave: str, **extras: object) -> int | None:
    with i.motor.begin() as c:
        return repositorio.criar(c, "teste", chave, **extras)  # type: ignore[arg-type]


def test_chave_de_idempotencia_impede_duplicata(instancia: InstanciaDeTeste) -> None:
    assert _criar(instancia, "gerar:2027-W10") is not None
    assert _criar(instancia, "gerar:2027-W10") is None
    with instancia.motor.connect() as c:
        assert c.execute(text("SELECT count(*) FROM principal.tarefa")).scalar() == 1


def test_reivindica_e_conclui(instancia: InstanciaDeTeste) -> None:
    tarefa_id = _criar(instancia, "t1", parametros={"semana": "2027-W10"})
    with instancia.motor.begin() as c:
        tarefa = repositorio.reivindicar(c, instancia.token)
    assert tarefa is not None
    assert tarefa.id == tarefa_id
    assert tarefa.parametros == {"semana": "2027-W10"}
    assert tarefa.epoca_dono == instancia.token
    assert tarefa.tentativas == 1

    with instancia.motor.begin() as c:
        assert repositorio.reivindicar(c, instancia.token) is None
        assert repositorio.concluir(c, tarefa.id, instancia.token) is True
        assert repositorio.concluir(c, tarefa.id, instancia.token) is False


def test_tarefa_futura_nao_e_reivindicada(instancia: InstanciaDeTeste) -> None:
    _criar(instancia, "futura", agendada_para=datetime.now(UTC) + timedelta(hours=1))
    with instancia.motor.begin() as c:
        assert repositorio.reivindicar(c, instancia.token) is None


def test_filtra_por_tipo(instancia: InstanciaDeTeste) -> None:
    with instancia.motor.begin() as c:
        repositorio.criar(c, "geracao", "g1")
        repositorio.criar(c, "envio", "e1")
        tarefa = repositorio.reivindicar(c, instancia.token, tipos=["envio"])
    assert tarefa is not None
    assert tarefa.tipo == "envio"


def test_lease_vencido_permite_retomar(
    instancia: InstanciaDeTeste, cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    _criar(instancia, "t1")
    with instancia.motor.begin() as c:
        primeira = repositorio.reivindicar(c, instancia.token)
    assert primeira is not None

    with cluster_provisionado.conectar(PAPEL_MIGRACAO, banco_migrado) as c:
        c.execute("SET ROLE app_dono")
        c.execute(
            "UPDATE principal.tarefa SET lease_ate = now() - interval '1 second' WHERE id = %s",
            (primeira.id,),
        )

    with instancia.motor.begin() as c:
        segunda = repositorio.reivindicar(c, instancia.token)
    assert segunda is not None
    assert segunda.id == primeira.id
    assert segunda.tentativas == 2


def test_tarefa_de_epoca_anterior_e_retomada_sem_esperar_lease(
    nova_instancia: NovaInstancia,
) -> None:
    antiga = nova_instancia("antiga")
    antiga.iniciar()
    _criar(antiga, "t1")
    with antiga.motor.begin() as c:
        tarefa = repositorio.reivindicar(c, antiga.token, lease=timedelta(hours=1))
    assert tarefa is not None
    antiga.trava.liberar()

    nova = nova_instancia("nova")
    nova.iniciar()
    with nova.motor.begin() as c:
        retomada = repositorio.reivindicar(c, nova.token)
    assert retomada is not None
    assert retomada.id == tarefa.id
    assert retomada.epoca_dono == nova.token
