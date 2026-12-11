"""Configuração lida de variáveis de ambiente (ou de um arquivo .env local).

As credenciais do serviço e as do procedimento de migração ficam em classes
separadas. O serviço nunca carrega a credencial de migração (requisito RI-2
da D-22): ``ConfiguracaoBanco`` não tem nenhum campo que a represente.
"""

from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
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

    def conninfo(self) -> str:
        """Texto de conexão do psycopg, usado pela conexão dedicada da trava."""
        from psycopg.conninfo import make_conninfo

        return make_conninfo(
            host=self.host,
            port=self.porta,
            dbname=self.nome,
            user=self.usuario,
            password=self.senha.get_secret_value(),
        )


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


class LimiteComponente(BaseModel):
    """Intervalo do heartbeat de um componente e o limite do vigia (seção 8.2)."""

    intervalo_s: float = Field(gt=0)
    limite_s: float = Field(gt=0)

    @model_validator(mode="after")
    def _limite_maior_que_intervalo(self) -> Self:
        if self.limite_s <= self.intervalo_s:
            raise ValueError("o limite do vigia precisa ser maior que o intervalo do heartbeat")
        return self


# Tabela 8.2 da arquitetura (D-38).
LIMITES_PADRAO: dict[str, LimiteComponente] = {
    "agendador": LimiteComponente(intervalo_s=30, limite_s=180),
    "consumidor_entrada": LimiteComponente(intervalo_s=15, limite_s=180),
    "interativa": LimiteComponente(intervalo_s=5, limite_s=300),
    "geracao": LimiteComponente(intervalo_s=5, limite_s=900),
    "envio": LimiteComponente(intervalo_s=5, limite_s=180),
    "pesada": LimiteComponente(intervalo_s=5, limite_s=120),
    "manutencao": LimiteComponente(intervalo_s=5, limite_s=120),
    "verificador_trava": LimiteComponente(intervalo_s=30, limite_s=120),
}


class ConfiguracaoRuntime(BaseSettings):
    """Limites, intervalos e pastas do serviço em execução (D-38)."""

    model_config = SettingsConfigDict(
        env_prefix="AP_RUNTIME_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    pasta_dados: Path = Path("dados")
    nivel_log: str = "INFO"
    log_tamanho_maximo_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    log_copias: int = Field(default=5, ge=1)
    fuso: str = "America/Sao_Paulo"

    componentes: dict[str, LimiteComponente] = Field(default_factory=lambda: dict(LIMITES_PADRAO))
    lease_s: float = Field(default=1200, gt=0)
    intervalo_vigia_s: float = Field(default=5, gt=0)
    limite_salto_relogio_s: float = Field(default=120, gt=0)
    espera_banco_max_s: float = Field(default=300, gt=0)
    espaco_minimo_mb: int = Field(default=500, ge=0)
    espera_desligamento_s: float = Field(default=30, gt=0)
    graca_encerramento_s: float = Field(default=20, gt=0)
    timeout_incidente_s: float = Field(default=5, gt=0)
    janela_alerta_s: float = Field(default=3600, gt=0)

    @field_validator("componentes", mode="before")
    @classmethod
    def _completar_com_padroes(cls, valor: Any) -> Any:
        """Sobrescrever um componente mantém os padrões dos demais."""
        if not isinstance(valor, dict):
            return valor
        desconhecidos = set(valor) - set(LIMITES_PADRAO)
        if desconhecidos:
            raise ValueError(f"componentes desconhecidos: {sorted(desconhecidos)}")
        return {**LIMITES_PADRAO, **valor}

    @model_validator(mode="after")
    def _lease_maior_que_limites(self) -> Self:
        maior = max(c.limite_s for c in self.componentes.values())
        if self.lease_s <= maior:
            raise ValueError(
                f"lease_s ({self.lease_s}) precisa ser maior que o maior limite do vigia ({maior})"
            )
        return self
