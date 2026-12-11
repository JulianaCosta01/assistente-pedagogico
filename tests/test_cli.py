"""Testes do comando ``assistente`` (status e verificar são somente leitura)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from assistente_pedagogico.banco.papeis import PAPEL_SERVICO
from assistente_pedagogico.cli import principal
from assistente_pedagogico.operacao.inicializacao import CodigoSaida
from suporte.cluster_postgres import ClusterPostgres, porta_livre
from suporte.instancias import InstanciaDeTeste


@pytest.fixture
def ambiente(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Sem ``.env`` por perto e sem variáveis herdadas do ambiente."""
    monkeypatch.chdir(tmp_path)
    for chave in list(os.environ):
        if chave.startswith(("AP_BANCO_", "AP_RUNTIME_")):
            monkeypatch.delenv(chave)
    pasta = tmp_path / "dados"
    pasta.mkdir()
    monkeypatch.setenv("AP_RUNTIME_PASTA_DADOS", str(pasta))
    monkeypatch.setenv("AP_RUNTIME_ESPACO_MINIMO_MB", "0")
    return pasta


def _apontar(
    monkeypatch: pytest.MonkeyPatch, cluster: ClusterPostgres, banco: str, porta: int | None = None
) -> None:
    monkeypatch.setenv("AP_BANCO_HOST", "127.0.0.1")
    monkeypatch.setenv("AP_BANCO_PORTA", str(porta or cluster.porta))
    monkeypatch.setenv("AP_BANCO_NOME", banco)
    monkeypatch.setenv("AP_BANCO_USUARIO", PAPEL_SERVICO)
    monkeypatch.setenv("AP_BANCO_SENHA", "trust-no-cluster-de-teste")


def _json(saida: str) -> dict[str, object]:
    valor = json.loads(saida)
    assert isinstance(valor, dict)
    return valor


def test_ajuda_lista_os_tres_comandos() -> None:
    resultado = subprocess.run(
        [sys.executable, "-m", "assistente_pedagogico.cli", "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    for comando in ("executar", "status", "verificar"):
        assert comando in resultado.stdout


def test_executar_sem_senha_sai_com_14(ambiente: Path) -> None:
    assert principal(["executar"]) == CodigoSaida.AMBIENTE_LOCAL_INVALIDO


@pytest.mark.integracao
class TestComBanco:
    def test_status_em_banco_migrado(
        self,
        ambiente: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        cluster_provisionado: ClusterPostgres,
        banco_migrado: str,
    ) -> None:
        _apontar(monkeypatch, cluster_provisionado, banco_migrado)
        assert principal(["status"]) == 0
        saude = _json(capsys.readouterr().out)
        assert {"instancia", "tarefas", "heartbeats", "alertas_nao_entregues"} <= set(saude)

    def test_status_em_banco_sem_migracoes_sai_com_12(
        self,
        ambiente: Path,
        monkeypatch: pytest.MonkeyPatch,
        cluster_provisionado: ClusterPostgres,
        banco_vazio: str,
    ) -> None:
        _apontar(monkeypatch, cluster_provisionado, banco_vazio)
        assert principal(["status"]) == CodigoSaida.SCHEMA_INCOMPATIVEL

    def test_status_sem_banco_sai_com_11(
        self,
        ambiente: Path,
        monkeypatch: pytest.MonkeyPatch,
        cluster_provisionado: ClusterPostgres,
    ) -> None:
        _apontar(monkeypatch, cluster_provisionado, "assistente", porta=porta_livre())
        assert principal(["status"]) == CodigoSaida.BANCO_INDISPONIVEL

    def test_verificar_sem_servico_rodando(
        self,
        ambiente: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        cluster_provisionado: ClusterPostgres,
        banco_migrado: str,
    ) -> None:
        _apontar(monkeypatch, cluster_provisionado, banco_migrado)
        assert principal(["verificar"]) == 0
        resultado = _json(capsys.readouterr().out)
        assert resultado["ok"] is True
        assert resultado["trava"] == {"ok": True, "detida": False, "epoca": 0}
        assert resultado["arquivo_vigia"] == {"existe": False}

    def test_verificar_ve_a_trava_detida(
        self,
        ambiente: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        cluster_provisionado: ClusterPostgres,
        banco_migrado: str,
    ) -> None:
        _apontar(monkeypatch, cluster_provisionado, banco_migrado)
        instancia = InstanciaDeTeste(cluster_provisionado, banco_migrado, "ativa")
        instancia.iniciar()
        try:
            assert principal(["verificar"]) == 0
            trava = _json(capsys.readouterr().out)["trava"]
            assert trava == {"ok": True, "detida": True, "epoca": instancia.token}
        finally:
            instancia.encerrar()

    def test_verificar_aponta_pasta_inexistente(
        self,
        ambiente: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        cluster_provisionado: ClusterPostgres,
        banco_migrado: str,
    ) -> None:
        _apontar(monkeypatch, cluster_provisionado, banco_migrado)
        monkeypatch.setenv("AP_RUNTIME_PASTA_DADOS", str(ambiente / "nao_existe"))
        assert principal(["verificar"]) == 1
        resultado = _json(capsys.readouterr().out)
        assert resultado["ok"] is False
        assert not (ambiente / "nao_existe").exists()  # verificar não cria nada
