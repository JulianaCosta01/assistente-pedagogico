"""Testes da configuração do runtime (D-38)."""

import os

import pytest
from pydantic import ValidationError

from assistente_pedagogico.configuracao import (
    LIMITES_PADRAO,
    ConfiguracaoRuntime,
    LimiteComponente,
)


@pytest.fixture(autouse=True)
def _ambiente_limpo(monkeypatch: pytest.MonkeyPatch) -> None:
    for chave in list(os.environ):
        if chave.startswith("AP_RUNTIME_"):
            monkeypatch.delenv(chave)


def _config() -> ConfiguracaoRuntime:
    return ConfiguracaoRuntime(_env_file=None)  # type: ignore[call-arg]


def test_padroes_seguem_a_tabela_da_arquitetura() -> None:
    config = _config()
    assert config.componentes["agendador"] == LimiteComponente(intervalo_s=30, limite_s=180)
    assert config.componentes["geracao"].limite_s == 900
    assert config.componentes["verificador_trava"].intervalo_s == 30
    assert set(config.componentes) == set(LIMITES_PADRAO)
    assert config.fuso == "America/Sao_Paulo"


def test_sobrescrever_um_componente_mantem_os_demais(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AP_RUNTIME_COMPONENTES", '{"pesada": {"intervalo_s": 0.1, "limite_s": 1}}')
    config = _config()
    assert config.componentes["pesada"].limite_s == 1
    assert config.componentes["agendador"].limite_s == 180


def test_componente_desconhecido_e_recusado(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "AP_RUNTIME_COMPONENTES", '{"inexistente": {"intervalo_s": 1, "limite_s": 2}}'
    )
    with pytest.raises(ValidationError, match="componentes desconhecidos"):
        _config()


def test_limite_menor_que_intervalo_e_recusado() -> None:
    with pytest.raises(ValidationError, match="maior que o intervalo"):
        LimiteComponente(intervalo_s=10, limite_s=5)


def test_lease_menor_que_o_maior_limite_e_recusado(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AP_RUNTIME_LEASE_S", "600")
    with pytest.raises(ValidationError, match="lease_s"):
        _config()


@pytest.mark.parametrize(
    "campo", ["AP_RUNTIME_ESPERA_BANCO_MAX_S", "AP_RUNTIME_LIMITE_SALTO_RELOGIO_S"]
)
def test_valores_nao_positivos_sao_recusados(monkeypatch: pytest.MonkeyPatch, campo: str) -> None:
    monkeypatch.setenv(campo, "0")
    with pytest.raises(ValidationError):
        _config()
