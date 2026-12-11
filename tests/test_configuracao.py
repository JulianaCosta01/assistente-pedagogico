"""Testes da configuração por variáveis de ambiente."""

import pytest
from pydantic import ValidationError

from assistente_pedagogico.configuracao import ConfiguracaoBanco, ConfiguracaoMigracao

SENHA_FICTICIA = "senha-ficticia-de-teste"  # valor fictício de teste


@pytest.fixture(autouse=True)
def _ambiente_limpo(monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    for chave in list(os.environ):
        if chave.startswith(("AP_BANCO_", "AP_MIGRACAO_")):
            monkeypatch.delenv(chave)


def test_le_configuracao_do_servico(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AP_BANCO_SENHA", SENHA_FICTICIA)
    monkeypatch.setenv("AP_BANCO_PORTA", "5544")

    config = ConfiguracaoBanco(_env_file=None)  # type: ignore[call-arg]

    assert config.usuario == "app_assistente"
    assert config.porta == 5544
    assert config.url().username == "app_assistente"


def test_senha_e_obrigatoria() -> None:
    with pytest.raises(ValidationError):
        ConfiguracaoBanco(_env_file=None)  # type: ignore[call-arg]


def test_senha_nao_aparece_em_texto(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AP_BANCO_SENHA", SENHA_FICTICIA)
    config = ConfiguracaoBanco(_env_file=None)  # type: ignore[call-arg]

    assert SENHA_FICTICIA not in repr(config)
    assert SENHA_FICTICIA not in str(config.url())


def test_servico_nao_carrega_credencial_de_migracao(monkeypatch: pytest.MonkeyPatch) -> None:
    """RI-2: a configuração do serviço não tem como guardar a senha de migração."""
    monkeypatch.setenv("AP_BANCO_SENHA", SENHA_FICTICIA)
    monkeypatch.setenv("AP_MIGRACAO_SENHA", "outra-senha-ficticia")

    config = ConfiguracaoBanco(_env_file=None)  # type: ignore[call-arg]

    assert "outra-senha-ficticia" not in repr(config.model_dump())
    assert all("migracao" not in campo for campo in ConfiguracaoBanco.model_fields)


def test_configuracao_de_migracao_usa_papel_proprio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AP_MIGRACAO_SENHA", SENHA_FICTICIA)
    config = ConfiguracaoMigracao(_env_file=None)  # type: ignore[call-arg]

    assert config.url().username == "app_migracao"
