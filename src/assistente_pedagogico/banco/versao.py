"""Comparação entre a versão do schema no banco e a esperada pelo código (D-36).

O serviço nunca aplica migrações: se as versões forem diferentes, ele não inicia.
"""

from dataclasses import dataclass

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, text
from sqlalchemy.exc import ProgrammingError

from assistente_pedagogico.banco.migrar import PASTA_MIGRACOES


def revisao_esperada() -> str:
    """Revisão mais recente conhecida pelo código."""
    config = Config()
    config.set_main_option("script_location", str(PASTA_MIGRACOES))
    cabeca = ScriptDirectory.from_config(config).get_current_head()
    if cabeca is None:
        raise RuntimeError("nenhuma migração encontrada")
    return cabeca


def revisao_do_banco(conexao: Connection) -> str | None:
    """Revisão registrada no banco, ou None se o banco não foi migrado."""
    try:
        linha = conexao.execute(text("SELECT version_num FROM public.alembic_version")).first()
    except ProgrammingError as erro:
        if getattr(erro.orig, "sqlstate", None) == "42P01":  # tabela inexistente
            conexao.rollback()
            return None
        raise
    return None if linha is None else str(linha[0])


@dataclass(frozen=True)
class ComparacaoDeVersao:
    esperada: str
    no_banco: str | None

    @property
    def compativel(self) -> bool:
        return self.esperada == self.no_banco


def comparar_versao(conexao: Connection) -> ComparacaoDeVersao:
    return ComparacaoDeVersao(esperada=revisao_esperada(), no_banco=revisao_do_banco(conexao))
