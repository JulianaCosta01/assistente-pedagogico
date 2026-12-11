"""Aplicação e reversão de migrações (procedimento de atualização).

O serviço nunca chama estas funções: elas pertencem ao procedimento de
atualização, que usa a credencial de ``app_migracao`` (D-22, RI-2).
"""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import URL

PASTA_MIGRACOES = Path(__file__).parent / "migracoes"


def _configuracao(url: URL) -> Config:
    config = Config()
    config.set_main_option("script_location", str(PASTA_MIGRACOES))
    config.attributes["url"] = url
    return config


def aplicar(url: URL, revisao: str = "head") -> None:
    command.upgrade(_configuracao(url), revisao)


def reverter(url: URL, revisao: str) -> None:
    command.downgrade(_configuracao(url), revisao)
