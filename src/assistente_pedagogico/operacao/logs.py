"""Logs estruturados em JSON, com rotação e sem conteúdo (arquitetura, seção 8.2).

Uma linha JSON por evento, em ``<pasta>/assistente.log``, com rotação por
tamanho. Os logs registram ids e metadados, nunca conteúdo: um processador
substitui por ``[removido]`` qualquer campo cujo nome indique conteúdo,
independentemente de quem chamou.
"""

import logging
from collections.abc import MutableMapping
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import structlog

NOME_ARQUIVO = "assistente.log"
LOGGER_RAIZ = "assistente"
REMOVIDO = "[removido]"

CAMPOS_DE_CONTEUDO = frozenset(
    {
        "texto",
        "conteudo",
        "payload",
        "prompt",
        "resposta",
        "resposta_bruta",
        "mensagem_texto",
        "trecho",
        "trechos",
        "senha",
        "chave_api",
    }
)


def remover_conteudo(
    _logger: Any, _metodo: str, evento: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """Processador do structlog que apaga campos de conteúdo."""
    for chave in list(evento):
        if chave.lower() in CAMPOS_DE_CONTEUDO:
            evento[chave] = REMOVIDO
    return evento


def configurar_logs(
    pasta: Path,
    nivel: str = "INFO",
    tamanho_maximo_bytes: int = 5 * 1024 * 1024,
    copias: int = 5,
) -> Path:
    """Configura os logs do serviço. Pode ser chamada de novo sem duplicar saídas."""
    pasta.mkdir(parents=True, exist_ok=True)
    arquivo = pasta / NOME_ARQUIVO

    raiz = logging.getLogger(LOGGER_RAIZ)
    for manipulador in list(raiz.handlers):
        raiz.removeHandler(manipulador)
        manipulador.close()
    manipulador_arquivo = RotatingFileHandler(
        arquivo, maxBytes=tamanho_maximo_bytes, backupCount=copias, encoding="utf-8"
    )
    manipulador_arquivo.setFormatter(logging.Formatter("%(message)s"))
    raiz.addHandler(manipulador_arquivo)
    raiz.setLevel(nivel.upper())
    raiz.propagate = False

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_logger_name,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            remover_conteudo,
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(ensure_ascii=False),
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )
    return arquivo


def obter_logger(componente: str) -> structlog.stdlib.BoundLogger:
    logger: structlog.stdlib.BoundLogger = structlog.get_logger(f"{LOGGER_RAIZ}.{componente}")
    return logger
