"""Configuração lida de variáveis de ambiente (ou de um arquivo .env local).

As credenciais do serviço e as do procedimento de migração ficam em classes
separadas. O serviço nunca carrega a credencial de migração (requisito RI-2
da D-22): ``ConfiguracaoBanco`` não tem nenhum campo que a represente.
"""

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


def _montar_url(host: str, porta: int, nome: str, usuario: str, senha: SecretStr) -> URL:
    return URL.create(
        drivername="postgresql+psycopg",
        username=usuario,
        password=senha.get_secret_value(),
        host=host,
        port=porta,
        database=nome,
    )


class ConfiguracaoBanco(BaseSettings):
    """Conexão do serviço ao banco, sempre com o papel ``app_assistente``."""

    model_config = SettingsConfigDict(
        env_prefix="AP_BANCO_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    host: str = "127.0.0.1"
    porta: int = Field(default=5432, ge=1, le=65535)
    nome: str = "assistente"
    usuario: str = "app_assistente"
    senha: SecretStr

    def url(self) -> URL:
        """URL do SQLAlchemy. A senha não aparece em ``str(url)``."""
        return _montar_url(self.host, self.porta, self.nome, self.usuario, self.senha)


class ConfiguracaoMigracao(BaseSettings):
    """Conexão usada apenas pelo procedimento de atualização (Alembic)."""

    model_config = SettingsConfigDict(
        env_prefix="AP_MIGRACAO_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    host: str = "127.0.0.1"
    porta: int = Field(default=5432, ge=1, le=65535)
    nome: str = "assistente"
    usuario: str = "app_migracao"
    senha: SecretStr

    def url(self) -> URL:
        return _montar_url(self.host, self.porta, self.nome, self.usuario, self.senha)
