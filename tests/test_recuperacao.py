"""Testes dos procedimentos de recuperação extensíveis (D-44)."""

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Connection, text

from assistente_pedagogico.operacao.recuperacao import (
    FalhaNaRecuperacao,
    ProcedimentoDeRecuperacao,
    RegistroDeRecuperacao,
    recuperacao_padrao,
)
from assistente_pedagogico.tarefas import repositorio
from assistente_pedagogico.tarefas.repositorio import ResultadoRecuperacao
from assistente_pedagogico.tarefas.tipos import RegistroDeTipos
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


def _anotar(nome: str, ordem: list[str]) -> ProcedimentoDeRecuperacao:
    def executar(_c: Connection, _e: int, _r: RegistroDeTipos) -> str:
        ordem.append(nome)
        return nome

    return ProcedimentoDeRecuperacao(nome, executar)


def test_lista_padrao_em_ordem() -> None:
    assert recuperacao_padrao().nomes() == ["tarefas_abandonadas", "validade_das_tarefas"]


def test_nome_duplicado_e_recusado() -> None:
    registro = recuperacao_padrao()
    with pytest.raises(ValueError, match="já registrado"):
        registro.acrescentar(_anotar("tarefas_abandonadas", []))


def test_acrescentar_procedimento_sem_mudar_a_rotina(instancia: InstanciaDeTeste) -> None:
    ordem: list[str] = []
    registro = RegistroDeRecuperacao()
    registro.acrescentar(_anotar("primeiro", ordem))
    registro.acrescentar(_anotar("de_uma_etapa_futura", ordem))
    resultados = registro.executar_todos(instancia.motor, instancia.token, RegistroDeTipos())
    assert ordem == ["primeiro", "de_uma_etapa_futura"]
    assert resultados == {"primeiro": "primeiro", "de_uma_etapa_futura": "de_uma_etapa_futura"}


def test_falha_interrompe_e_identifica_o_procedimento(instancia: InstanciaDeTeste) -> None:
    ordem: list[str] = []

    def quebra(_c: Connection, _e: int, _r: RegistroDeTipos) -> Any:
        raise RuntimeError("banco instável")

    registro = RegistroDeRecuperacao()
    registro.acrescentar(_anotar("antes", ordem))
    registro.acrescentar(ProcedimentoDeRecuperacao("quebra", quebra))
    registro.acrescentar(_anotar("depois", ordem))

    with pytest.raises(FalhaNaRecuperacao) as erro:
        registro.executar_todos(instancia.motor, instancia.token, RegistroDeTipos())
    assert erro.value.procedimento == "quebra"
    assert isinstance(erro.value.causa, RuntimeError)
    assert ordem == ["antes"]


def test_cada_procedimento_tem_transacao_propria(instancia: InstanciaDeTeste) -> None:
    def cria_tarefa(c: Connection, _e: int, _r: RegistroDeTipos) -> None:
        repositorio.criar(c, "teste", "criada-antes-da-falha")

    def quebra(_c: Connection, _e: int, _r: RegistroDeTipos) -> None:
        raise RuntimeError("falha")

    registro = RegistroDeRecuperacao()
    registro.acrescentar(ProcedimentoDeRecuperacao("cria", cria_tarefa))
    registro.acrescentar(ProcedimentoDeRecuperacao("quebra", quebra))
    with pytest.raises(FalhaNaRecuperacao):
        registro.executar_todos(instancia.motor, instancia.token, RegistroDeTipos())
    with instancia.motor.connect() as c:
        assert c.execute(text("SELECT count(*) FROM principal.tarefa")).scalar() == 1


def test_apos_salto_so_roda_os_marcados(instancia: InstanciaDeTeste) -> None:
    ordem: list[str] = []
    registro = RegistroDeRecuperacao()
    registro.acrescentar(_anotar("repete", ordem))
    nao_repete = _anotar("nao_repete", ordem)
    registro.acrescentar(
        ProcedimentoDeRecuperacao(nao_repete.nome, nao_repete.executar, repetir_apos_salto=False)
    )
    registro.executar_todos(
        instancia.motor, instancia.token, RegistroDeTipos(), somente_apos_salto=True
    )
    assert ordem == ["repete"]


def test_recuperacao_padrao_recupera_tarefa_abandonada(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    antiga = InstanciaDeTeste(cluster_provisionado, banco_migrado, "antiga")
    antiga.iniciar()
    with antiga.motor.begin() as c:
        repositorio.criar(c, "teste", "t1")
        assert repositorio.reivindicar(c, antiga.token) is not None
    antiga.encerrar()  # queda: o lease não foi liberado

    nova = InstanciaDeTeste(cluster_provisionado, banco_migrado, "nova")
    nova.iniciar()
    try:
        resultados = recuperacao_padrao().executar_todos(nova.motor, nova.token, RegistroDeTipos())
    finally:
        nova.encerrar()
    abandonadas = resultados["tarefas_abandonadas"]
    assert isinstance(abandonadas, ResultadoRecuperacao)
    assert len(abandonadas.retomadas) == 1
