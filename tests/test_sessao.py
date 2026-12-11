"""Testes da declaração automática da época em cada transação."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from assistente_pedagogico.banco.epoca import CHAVE_TRAVA, eh_epoca_vencida
from assistente_pedagogico.banco.papeis import PAPEL_SERVICO
from assistente_pedagogico.banco.sessao import EpocaDaInstancia, criar_motor
from suporte.bancos import criar_tabela_protegida, url
from suporte.cluster_postgres import ClusterPostgres

INSERIR = text("INSERT INTO principal.registro_teste (valor) VALUES ('x')")


def test_epoca_so_pode_ser_definida_uma_vez() -> None:
    epoca = EpocaDaInstancia()
    epoca.definir(3)
    with pytest.raises(RuntimeError):
        epoca.definir(4)
    assert epoca.valor == 3


def test_epoca_invalida_e_recusada() -> None:
    with pytest.raises(ValueError, match="inválida"):
        EpocaDaInstancia().definir(0)


@pytest.fixture
def ambiente(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> Iterator[tuple[Engine, EpocaDaInstancia, ClusterPostgres, str]]:
    criar_tabela_protegida(cluster_provisionado, banco_migrado)
    epoca = EpocaDaInstancia()
    motor = criar_motor(url(cluster_provisionado, PAPEL_SERVICO, banco_migrado), epoca)
    yield motor, epoca, cluster_provisionado, banco_migrado
    motor.dispose()


def _assumir(cluster: ClusterPostgres, banco: str) -> int:
    with cluster.conectar(PAPEL_SERVICO, banco) as c:
        c.execute("SELECT pg_advisory_lock(%s, %s)", CHAVE_TRAVA)
        linha = c.execute("SELECT principal.assumir_epoca('teste')").fetchone()
    assert linha is not None
    return int(linha[0])


@pytest.mark.integracao
def test_sem_epoca_definida_a_escrita_e_recusada(
    ambiente: tuple[Engine, EpocaDaInstancia, ClusterPostgres, str],
) -> None:
    motor, _, _, _ = ambiente
    with pytest.raises(DBAPIError) as erro, motor.begin() as conexao:
        conexao.execute(INSERIR)
    assert eh_epoca_vencida(erro.value)


@pytest.mark.integracao
def test_toda_transacao_declara_a_epoca(
    ambiente: tuple[Engine, EpocaDaInstancia, ClusterPostgres, str],
) -> None:
    motor, epoca, cluster, banco = ambiente
    epoca.definir(_assumir(cluster, banco))

    for _ in range(3):
        with motor.begin() as conexao:
            conexao.execute(INSERIR)

    with motor.connect() as conexao:
        total = conexao.execute(text("SELECT count(*) FROM principal.registro_teste")).scalar()
    assert total == 3


@pytest.mark.integracao
def test_instancia_com_epoca_vencida_e_recusada(
    ambiente: tuple[Engine, EpocaDaInstancia, ClusterPostgres, str],
) -> None:
    motor, epoca, cluster, banco = ambiente
    epoca.definir(_assumir(cluster, banco))
    _assumir(cluster, banco)  # outra instância assume uma época nova

    with pytest.raises(DBAPIError) as erro, motor.begin() as conexao:
        conexao.execute(INSERIR)
    assert eh_epoca_vencida(erro.value)
