"""Testes da rotina de inicialização, passos 1 a 5."""

from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import psycopg
import pytest
from sqlalchemy import Engine, create_engine, text

from assistente_pedagogico.banco.papeis import PAPEL_SERVICO
from assistente_pedagogico.banco.sessao import EpocaDaInstancia, criar_motor
from assistente_pedagogico.banco.trava import TravaInstancia
from assistente_pedagogico.operacao.inicializacao import (
    CodigoSaida,
    FalhaNaInicializacao,
    ResultadoInicializacao,
    aguardar_banco,
    inicializar,
    verificar_pasta_de_dados,
)
from suporte.bancos import url
from suporte.cluster_postgres import ClusterPostgres

JANELA = timedelta(hours=1)


class Servico:
    """O que o runtime monta antes de inicializar."""

    def __init__(self, cluster: ClusterPostgres, banco: str, nome: str = "a") -> None:
        self.epoca = EpocaDaInstancia()
        self.motor = criar_motor(url(cluster, PAPEL_SERVICO, banco), self.epoca)
        self.trava = TravaInstancia(cluster.dsn(PAPEL_SERVICO, banco), nome)

    def inicializar(
        self, pasta: Path, espaco_minimo_mb: int = 0, espera_s: float = 5
    ) -> ResultadoInicializacao:
        return inicializar(
            self.motor, self.trava, self.epoca, pasta, espera_s, espaco_minimo_mb, JANELA, 0.05
        )

    def encerrar(self) -> None:
        self.trava.liberar()
        self.motor.dispose()


@pytest.fixture
def servico(cluster_provisionado: ClusterPostgres, banco_migrado: str) -> Iterator[Servico]:
    s = Servico(cluster_provisionado, banco_migrado)
    yield s
    s.encerrar()


@pytest.mark.integracao
def test_passos_em_ordem_e_epoca_antes_do_resto(servico: Servico, tmp_path: Path) -> None:
    resultado = servico.inicializar(tmp_path / "dados")
    assert resultado.etapas == ["banco", "trava_e_epoca", "schema", "pasta"]
    assert resultado.epoca == servico.epoca.valor
    assert (tmp_path / "dados").is_dir()


@pytest.mark.integracao
def test_segunda_instancia_sai_com_10(
    servico: Servico, cluster_provisionado: ClusterPostgres, banco_migrado: str, tmp_path: Path
) -> None:
    servico.inicializar(tmp_path)
    outra = Servico(cluster_provisionado, banco_migrado, "b")
    try:
        with pytest.raises(FalhaNaInicializacao) as erro:
            outra.inicializar(tmp_path)
    finally:
        outra.encerrar()
    assert erro.value.codigo is CodigoSaida.OUTRA_INSTANCIA


@pytest.mark.integracao
def test_banco_sem_migracoes_sai_com_12(
    cluster_provisionado: ClusterPostgres, banco_vazio: str, tmp_path: Path
) -> None:
    servico = Servico(cluster_provisionado, banco_vazio)
    try:
        with pytest.raises(FalhaNaInicializacao) as erro:
            servico.inicializar(tmp_path)
        assert erro.value.codigo is CodigoSaida.SCHEMA_INCOMPATIVEL
        assert servico.trava.verificar() is False, "a trava deve ser devolvida ao falhar"
    finally:
        servico.encerrar()


@pytest.mark.integracao
def test_pasta_inutilizavel_sai_com_14(servico: Servico, tmp_path: Path) -> None:
    arquivo = tmp_path / "um_arquivo"
    arquivo.write_text("não é pasta")
    with pytest.raises(FalhaNaInicializacao) as erro:
        servico.inicializar(arquivo / "dados")
    assert erro.value.codigo is CodigoSaida.AMBIENTE_LOCAL_INVALIDO


@pytest.mark.integracao
def test_disco_abaixo_do_minimo_alerta_e_segue(servico: Servico, tmp_path: Path) -> None:
    resultado = servico.inicializar(tmp_path, espaco_minimo_mb=10**12)
    assert resultado.pasta.abaixo_do_minimo
    with servico.motor.connect() as c:
        chave = c.execute(text("SELECT chave, gravidade FROM principal.alerta")).one()
    assert tuple(chave) == ("disco_abaixo_do_minimo", "critico")


def test_banco_inacessivel_sai_com_11() -> None:
    motor = create_engine(
        "postgresql+psycopg://ninguem@127.0.0.1:1/nada", connect_args={"connect_timeout": 1}
    )
    with pytest.raises(FalhaNaInicializacao) as erro:
        aguardar_banco(motor, espera_maxima_s=0.3, intervalo_s=0.05)
    assert erro.value.codigo is CodigoSaida.BANCO_INDISPONIVEL


def _motor_que_volta(cluster: ClusterPostgres, banco: str, falhas: int) -> Engine:
    """Conexões reais ao cluster, mas as primeiras ``falhas`` tentativas são recusadas."""
    tentativas = {"n": 0}

    def conectar() -> psycopg.Connection:
        tentativas["n"] += 1
        if tentativas["n"] <= falhas:
            raise psycopg.OperationalError("conexão recusada (banco ainda subindo)")
        return psycopg.connect(cluster.dsn(PAPEL_SERVICO, banco))

    return create_engine("postgresql+psycopg://", creator=conectar)


@pytest.mark.integracao
def test_banco_que_volta_durante_a_espera(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    motor = _motor_que_volta(cluster_provisionado, banco_migrado, falhas=3)
    assert aguardar_banco(motor, espera_maxima_s=10, intervalo_s=0.01) == 4
    motor.dispose()


def test_pasta_criada_quando_nao_existe(tmp_path: Path) -> None:
    estado = verificar_pasta_de_dados(tmp_path / "a" / "b", espaco_minimo_mb=0)
    assert (tmp_path / "a" / "b").is_dir()
    assert not estado.abaixo_do_minimo
    assert list((tmp_path / "a" / "b").iterdir()) == []
