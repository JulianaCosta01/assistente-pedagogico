"""Teste mínimo: garante que o pacote é importável e versionado."""

import assistente_pedagogico


def test_pacote_expoe_versao() -> None:
    assert assistente_pedagogico.__version__ == "0.0.0"
