"""Testes do runtime montado em processo (os testes de processo real ficam à parte)."""

import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import Connection, text

from assistente_pedagogico.banco.papeis import PAPEL_SERVICO
from assistente_pedagogico.configuracao import (
    LIMITES_PADRAO,
    ConfiguracaoBanco,
    ConfiguracaoRuntime,
    LimiteComponente,
)
from assistente_pedagogico.operacao.inicializacao import CodigoSaida
from assistente_pedagogico.operacao.recuperacao import (
    ProcedimentoDeRecuperacao,
    recuperacao_padrao,
)
from assistente_pedagogico.operacao.runtime import Runtime
from assistente_pedagogico.tarefas.catalogo import registro_de_producao
from assistente_pedagogico.tarefas.tipos import RegistroDeTipos
from suporte.bancos import url
from suporte.cluster_postgres import ClusterPostgres, porta_livre

pytestmark = pytest.mark.integracao


def _banco(cluster: ClusterPostgres, nome: str, porta: int | None = None) -> ConfiguracaoBanco:
    return ConfiguracaoBanco(
        host="127.0.0.1",
        porta=porta or cluster.porta,
        nome=nome,
        usuario=PAPEL_SERVICO,
        senha=SecretStr("trust-no-cluster-de-teste"),
        _env_file=None,  # type: ignore[call-arg]
    )


def _config(pasta: Path, espera_banco_s: float = 5) -> ConfiguracaoRuntime:
    rapidos = {
        nome: LimiteComponente(intervalo_s=0.05, limite_s=limite.limite_s)
        for nome, limite in LIMITES_PADRAO.items()
    }
    return ConfiguracaoRuntime(
        pasta_dados=pasta,
        espaco_minimo_mb=0,
        espera_banco_max_s=espera_banco_s,
        intervalo_vigia_s=0.05,
        componentes=rapidos,
        espera_desligamento_s=5,
        graca_encerramento_s=5,
        _env_file=None,  # type: ignore[call-arg]
    )


class EmSegundoPlano:
    """Roda ``Runtime.executar`` numa thread e guarda o código devolvido."""

    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime
        self.codigo: int | None = None
        self._thread = threading.Thread(target=self._rodar, daemon=True)
        self._thread.start()

    def _rodar(self) -> None:
        self.codigo = self.runtime.executar()

    def aguardar(self, limite_s: float = 20) -> int | None:
        self._thread.join(limite_s)
        return self.codigo


@pytest.fixture
def notificacoes() -> list[str]:
    return []


@pytest.fixture
def rodando(
    cluster_provisionado: ClusterPostgres,
    banco_migrado: str,
    tmp_path: Path,
    notificacoes: list[str],
) -> Iterator[EmSegundoPlano]:
    runtime = Runtime(
        _banco(cluster_provisionado, banco_migrado),
        _config(tmp_path / "a"),
        registro_de_producao(),
        instancia_id="runtime-a",
        notificar=notificacoes.append,
        instalar_sinais=False,
    )
    servico = EmSegundoPlano(runtime)
    assert runtime.pronto.wait(20), "o runtime não ficou pronto"
    yield servico
    if runtime.encerramento is not None:
        runtime.encerramento.solicitar(CodigoSaida.NORMAL, "fim do teste")
    servico.aguardar()


def _consultar(cluster: ClusterPostgres, banco: str, sql: str) -> list[tuple[object, ...]]:
    from sqlalchemy import create_engine

    motor = create_engine(url(cluster, PAPEL_SERVICO, banco))
    try:
        with motor.connect() as c:
            return [tuple(linha) for linha in c.execute(text(sql))]
    finally:
        motor.dispose()


def _aguardar(condicao: Callable[[], bool], limite_s: float = 10) -> None:
    evento = threading.Event()
    for _ in range(int(limite_s / 0.05)):
        if condicao():
            return
        evento.wait(0.05)
    raise AssertionError("condição não ocorreu no limite de tempo")


def test_sobe_registra_heartbeats_e_encerra_com_zero(
    rodando: EmSegundoPlano,
    cluster_provisionado: ClusterPostgres,
    banco_migrado: str,
    notificacoes: list[str],
) -> None:
    esperados = {"agendador", "interativa", "geracao", "envio", "pesada", "manutencao"}

    def componentes() -> set[str]:
        linhas = _consultar(
            cluster_provisionado,
            banco_migrado,
            "SELECT componente FROM principal.heartbeat_componente",
        )
        return {str(linha[0]) for linha in linhas}

    _aguardar(lambda: esperados | {"verificador_trava"} <= componentes())
    assert rodando.runtime.arquivo_heartbeat.exists()

    assert rodando.runtime.encerramento is not None
    rodando.runtime.encerramento.solicitar(CodigoSaida.NORMAL, "teste")
    assert rodando.aguardar() == 0
    assert notificacoes[0] == "READY=1"
    assert notificacoes[-1] == "STOPPING=1"
    assert set(notificacoes[1:-1]) == {"WATCHDOG=1"}


def test_segunda_instancia_sai_com_10(
    rodando: EmSegundoPlano,
    cluster_provisionado: ClusterPostgres,
    banco_migrado: str,
    tmp_path: Path,
) -> None:
    segunda = Runtime(
        _banco(cluster_provisionado, banco_migrado),
        _config(tmp_path / "b"),
        registro_de_producao(),
        instancia_id="runtime-b",
        instalar_sinais=False,
    )
    assert segunda.executar() == CodigoSaida.OUTRA_INSTANCIA


def test_banco_sem_migracoes_sai_com_12(
    cluster_provisionado: ClusterPostgres, banco_vazio: str, tmp_path: Path
) -> None:
    runtime = Runtime(
        _banco(cluster_provisionado, banco_vazio),
        _config(tmp_path),
        registro_de_producao(),
        instalar_sinais=False,
    )
    assert runtime.executar() == CodigoSaida.SCHEMA_INCOMPATIVEL


def test_banco_inacessivel_sai_com_11(
    cluster_provisionado: ClusterPostgres, tmp_path: Path
) -> None:
    runtime = Runtime(
        _banco(cluster_provisionado, "assistente", porta=porta_livre()),
        _config(tmp_path, espera_banco_s=0.3),
        registro_de_producao(),
        instalar_sinais=False,
    )
    assert runtime.executar() == CodigoSaida.BANCO_INDISPONIVEL


def test_pasta_de_dados_invalida_sai_com_14(
    cluster_provisionado: ClusterPostgres, banco_migrado: str, tmp_path: Path
) -> None:
    arquivo = tmp_path / "nao_e_pasta"
    arquivo.write_text("x")
    runtime = Runtime(
        _banco(cluster_provisionado, banco_migrado),
        _config(arquivo),
        registro_de_producao(),
        instalar_sinais=False,
    )
    assert runtime.executar() == CodigoSaida.AMBIENTE_LOCAL_INVALIDO


def _quebra(_c: Connection, _e: int, _r: RegistroDeTipos) -> None:
    raise RuntimeError("falha forçada na recuperação")


def test_falha_na_recuperacao_sai_com_13_sem_workers(
    cluster_provisionado: ClusterPostgres, banco_migrado: str, tmp_path: Path
) -> None:
    recuperacao = recuperacao_padrao()
    recuperacao.acrescentar(ProcedimentoDeRecuperacao("quebra", _quebra))
    antes = {t.name for t in threading.enumerate()}
    runtime = Runtime(
        _banco(cluster_provisionado, banco_migrado),
        _config(tmp_path),
        registro_de_producao(),
        recuperacao=recuperacao,
        instalar_sinais=False,
    )
    assert runtime.executar() == CodigoSaida.FALHA_NA_RECUPERACAO
    novas = {t.name for t in threading.enumerate()} - antes
    assert not any(nome.startswith("worker") for nome in novas)
    assert not runtime.pronto.is_set()
    linhas = _consultar(
        cluster_provisionado,
        banco_migrado,
        "SELECT count(*) FROM principal.heartbeat_componente",
    )
    assert linhas == [(0,)]
