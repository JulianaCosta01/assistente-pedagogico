"""Testes do fencing por época no banco (D-22)."""

import psycopg
import pytest

from assistente_pedagogico.banco.epoca import (
    CHAVE_TRAVA,
    SQLSTATE_EPOCA_VENCIDA,
    SQLSTATE_TRAVA_AUSENTE,
)
from assistente_pedagogico.banco.papeis import PAPEL_MIGRACAO, PAPEL_RETENCAO, PAPEL_SERVICO
from suporte.bancos import criar_tabela_protegida
from suporte.cluster_postgres import ClusterPostgres

pytestmark = pytest.mark.integracao


def _assumir(conexao: psycopg.Connection) -> int:
    """Simula uma instância: obtém a trava e assume uma nova época."""
    obtida = conexao.execute("SELECT pg_try_advisory_lock(%s, %s)", CHAVE_TRAVA).fetchone()
    assert obtida == (True,)
    linha = conexao.execute("SELECT principal.assumir_epoca('instancia-teste')").fetchone()
    assert linha is not None
    return int(linha[0])


def _inserir(conexao: psycopg.Connection, tabela: str, epoca: int | str | None) -> None:
    with conexao.transaction():
        if epoca is not None:
            conexao.execute("SELECT set_config('app.epoca', %s, true)", (str(epoca),))
        conexao.execute(f"INSERT INTO {tabela} (valor) VALUES ('x')")  # noqa: S608


def _sqlstate(erro: pytest.ExceptionInfo[psycopg.Error]) -> str | None:
    return erro.value.sqlstate


@pytest.fixture
def tabela(cluster_provisionado: ClusterPostgres, banco_migrado: str) -> str:
    return criar_tabela_protegida(
        cluster_provisionado, banco_migrado, papeis_escrita=(PAPEL_SERVICO, PAPEL_RETENCAO)
    )


def test_escrita_com_epoca_atual_e_aceita(
    cluster_provisionado: ClusterPostgres, banco_migrado: str, tabela: str
) -> None:
    with cluster_provisionado.conectar(PAPEL_SERVICO, banco_migrado) as c:
        epoca = _assumir(c)
        _inserir(c, tabela, epoca)
        assert c.execute(f"SELECT count(*) FROM {tabela}").fetchone() == (1,)  # noqa: S608


def test_t3_escrita_sem_epoca_declarada_e_recusada(
    cluster_provisionado: ClusterPostgres, banco_migrado: str, tabela: str
) -> None:
    with cluster_provisionado.conectar(PAPEL_SERVICO, banco_migrado) as c:
        with pytest.raises(psycopg.Error) as erro:
            _inserir(c, tabela, None)
        assert _sqlstate(erro) == SQLSTATE_EPOCA_VENCIDA


def test_escrita_com_epoca_vencida_e_recusada(
    cluster_provisionado: ClusterPostgres, banco_migrado: str, tabela: str
) -> None:
    with (
        cluster_provisionado.conectar(PAPEL_SERVICO, banco_migrado) as antiga,
        cluster_provisionado.conectar(PAPEL_SERVICO, banco_migrado) as nova,
    ):
        epoca_antiga = _assumir(antiga)
        antiga.execute("SELECT pg_advisory_unlock(%s, %s)", CHAVE_TRAVA)
        epoca_nova = _assumir(nova)
        assert epoca_nova == epoca_antiga + 1

        with pytest.raises(psycopg.Error) as erro:
            _inserir(antiga, tabela, epoca_antiga)
        assert _sqlstate(erro) == SQLSTATE_EPOCA_VENCIDA
        _inserir(nova, tabela, epoca_nova)


@pytest.mark.parametrize(
    "comando",
    ["UPDATE {t} SET valor = 'y'", "DELETE FROM {t}"],
    ids=["update", "delete"],
)
def test_update_e_delete_tambem_sao_verificados(
    cluster_provisionado: ClusterPostgres, banco_migrado: str, tabela: str, comando: str
) -> None:
    with cluster_provisionado.conectar(PAPEL_SERVICO, banco_migrado) as c:
        epoca = _assumir(c)
        _inserir(c, tabela, epoca)
        with pytest.raises(psycopg.Error) as erro, c.transaction():
            c.execute(comando.format(t=tabela))
        assert _sqlstate(erro) == SQLSTATE_EPOCA_VENCIDA


@pytest.mark.parametrize("valor", ["", "abc", "-1", "1; DROP TABLE x", "9" * 30])
def test_epoca_mal_formada_e_recusada(
    cluster_provisionado: ClusterPostgres, banco_migrado: str, tabela: str, valor: str
) -> None:
    with cluster_provisionado.conectar(PAPEL_SERVICO, banco_migrado) as c:
        with pytest.raises(psycopg.Error) as erro:
            _inserir(c, tabela, valor)
        assert _sqlstate(erro) == SQLSTATE_EPOCA_VENCIDA


def test_retencao_nao_tem_isencao(
    cluster_provisionado: ClusterPostgres, banco_migrado: str, tabela: str
) -> None:
    """RI-2: app_retencao passa pelo fencing como qualquer outro papel."""
    with cluster_provisionado.conectar(PAPEL_RETENCAO, banco_migrado) as c:
        with pytest.raises(psycopg.Error) as erro:
            _inserir(c, tabela, None)
        assert _sqlstate(erro) == SQLSTATE_EPOCA_VENCIDA


def test_isencao_exclusiva_da_sessao_de_migracao(
    cluster_provisionado: ClusterPostgres, banco_migrado: str, tabela: str
) -> None:
    with cluster_provisionado.conectar(PAPEL_MIGRACAO, banco_migrado) as c:
        c.execute("SET ROLE app_dono")
        _inserir(c, tabela, None)
        assert c.execute(f"SELECT count(*) FROM {tabela}").fetchone() == (1,)  # noqa: S608


def test_assumir_epoca_exige_a_trava(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    with cluster_provisionado.conectar(PAPEL_SERVICO, banco_migrado) as c:
        with pytest.raises(psycopg.Error) as erro:
            c.execute("SELECT principal.assumir_epoca('sem-trava')")
        assert _sqlstate(erro) == SQLSTATE_TRAVA_AUSENTE


def test_epoca_e_monotonica(cluster_provisionado: ClusterPostgres, banco_migrado: str) -> None:
    with cluster_provisionado.conectar(PAPEL_SERVICO, banco_migrado) as c:
        primeira = _assumir(c)
        segunda = c.execute("SELECT principal.assumir_epoca('de-novo')").fetchone()
    assert segunda == (primeira + 1,)


def test_servico_nao_altera_a_epoca_diretamente(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    with cluster_provisionado.conectar(PAPEL_SERVICO, banco_migrado) as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("UPDATE principal.controle_instancia SET epoca = 0")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("INSERT INTO principal.controle_instancia (id) VALUES (2)")


def test_funcoes_de_fencing_nao_executaveis_pelo_publico(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    with cluster_provisionado.conectar(PAPEL_RETENCAO, banco_migrado) as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("SELECT principal.assumir_epoca('retencao')")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("SELECT principal.proteger_tabela_estado('principal.controle_instancia')")
