"""Testes dos logs estruturados."""

import json
import logging
from pathlib import Path
from typing import Any

from assistente_pedagogico.operacao.logs import (
    LOGGER_RAIZ,
    NOME_ARQUIVO,
    REMOVIDO,
    configurar_logs,
    obter_logger,
)


def _linhas(arquivo: Path) -> list[dict[str, Any]]:
    for manipulador in logging.getLogger(LOGGER_RAIZ).handlers:
        manipulador.flush()
    return [json.loads(linha) for linha in arquivo.read_text(encoding="utf-8").splitlines()]


def test_grava_uma_linha_json_por_evento(tmp_path: Path) -> None:
    arquivo = configurar_logs(tmp_path)
    obter_logger("teste").info("tarefa_concluida", tarefa_id=7, fila="geracao")

    [evento] = _linhas(arquivo)
    assert evento["event"] == "tarefa_concluida"
    assert evento["tarefa_id"] == 7
    assert evento["level"] == "info"
    assert evento["logger"] == "assistente.teste"
    assert evento["timestamp"].endswith("Z")


def test_campos_de_conteudo_sao_removidos(tmp_path: Path) -> None:
    arquivo = configurar_logs(tmp_path)
    obter_logger("teste").info(
        "mensagem_recebida",
        mensagem_id=3,
        texto="conteúdo da professora",
        Payload={"x": 1},
        prompt="instruções",
    )

    [evento] = _linhas(arquivo)
    assert evento["mensagem_id"] == 3
    assert evento["texto"] == REMOVIDO
    assert evento["Payload"] == REMOVIDO
    assert evento["prompt"] == REMOVIDO
    assert "conteúdo da professora" not in arquivo.read_text(encoding="utf-8")


def test_rotacao_por_tamanho(tmp_path: Path) -> None:
    configurar_logs(tmp_path, tamanho_maximo_bytes=2_000, copias=2)
    logger = obter_logger("teste")
    for i in range(200):
        logger.info("evento_repetido", indice=i)

    arquivos = sorted(p.name for p in tmp_path.iterdir())
    assert arquivos == [NOME_ARQUIVO, f"{NOME_ARQUIVO}.1", f"{NOME_ARQUIVO}.2"]
    assert (tmp_path / NOME_ARQUIVO).stat().st_size <= 2_000


def test_reconfigurar_nao_duplica_saidas(tmp_path: Path) -> None:
    configurar_logs(tmp_path)
    arquivo = configurar_logs(tmp_path)
    obter_logger("teste").info("uma_vez")

    assert len(_linhas(arquivo)) == 1
    assert len(logging.getLogger(LOGGER_RAIZ).handlers) == 1


def test_nivel_filtra_eventos(tmp_path: Path) -> None:
    arquivo = configurar_logs(tmp_path, nivel="warning")
    logger = obter_logger("teste")
    logger.info("ignorado")
    logger.warning("registrado")

    assert [e["event"] for e in _linhas(arquivo)] == ["registrado"]
