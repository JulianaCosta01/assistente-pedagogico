"""Ambiente do Alembic.

Regras (D-22, RI-2):
- só roda se a sessão foi aberta pelo papel ``app_migracao``;
- executa ``SET ROLE app_dono`` antes de migrar, para que todo objeto criado
  pertença ao dono (o serviço nunca é dono de nada);
- não há modo offline: migrações são sempre aplicadas e verificadas no banco.
"""

from alembic import context
from sqlalchemy import URL, create_engine, text
from sqlalchemy.pool import NullPool

from assistente_pedagogico.banco.papeis import PAPEL_DONO, PAPEL_MIGRACAO
from assistente_pedagogico.configuracao import ConfiguracaoMigracao

if context.is_offline_mode():
    raise RuntimeError("Migrações em modo offline não são suportadas neste projeto.")

configuracao = context.config
url_informada = configuracao.attributes.get("url")
url: URL = (
    url_informada if isinstance(url_informada, URL) else ConfiguracaoMigracao().url()  # type: ignore[call-arg]
)

motor = create_engine(url, poolclass=NullPool)
with motor.connect() as conexao:
    usuario = conexao.execute(text("SELECT session_user")).scalar_one()
    if usuario != PAPEL_MIGRACAO:
        raise RuntimeError(
            f"Migrações só podem ser aplicadas pelo papel {PAPEL_MIGRACAO} "
            f"(sessão aberta por {usuario})."
        )
    conexao.execute(text(f"SET ROLE {PAPEL_DONO}"))
    conexao.commit()

    context.configure(
        connection=conexao,
        transactional_ddl=True,
        version_table="alembic_version",
        version_table_schema="public",
    )
    with context.begin_transaction():
        context.run_migrations()
motor.dispose()
