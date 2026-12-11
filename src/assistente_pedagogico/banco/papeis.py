"""Provisionamento dos papéis do banco com privilégios mínimos (D-22, RI-1 e RI-2).

Executado uma única vez na instalação, com uma conexão de superusuário. É
idempotente: pode ser repetido sem efeito colateral.

Papéis:
    app_dono        dono de todos os objetos; NÃO faz login.
    app_migracao    aplica migrações via ``SET ROLE app_dono``; é a única
                    exceção ao fencing (verificada por ``session_user``).
    app_assistente  usado pelo serviço; nunca é dono de nada.
    app_retencao    rotina de retenção; sem isenção de fencing; privilégios
                    por coluna entram quando ``ia_bruto.chamada_ia`` existir.
"""

from dataclasses import dataclass

import psycopg
from psycopg import sql
from pydantic import SecretStr

PAPEL_DONO = "app_dono"
PAPEL_MIGRACAO = "app_migracao"
PAPEL_SERVICO = "app_assistente"
PAPEL_RETENCAO = "app_retencao"

PAPEIS_COM_LOGIN = (PAPEL_MIGRACAO, PAPEL_SERVICO, PAPEL_RETENCAO)

# Atributos aplicados a todos: nenhum privilégio de administração do cluster.
_ATRIBUTOS_RESTRITOS = "NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"


@dataclass(frozen=True)
class SenhasPapeis:
    migracao: SecretStr
    servico: SecretStr
    retencao: SecretStr

    def de(self, papel: str) -> SecretStr:
        return {
            PAPEL_MIGRACAO: self.migracao,
            PAPEL_SERVICO: self.servico,
            PAPEL_RETENCAO: self.retencao,
        }[papel]


def _papel_existe(conexao: psycopg.Connection, papel: str) -> bool:
    linha = conexao.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (papel,)).fetchone()
    return linha is not None


def _criar_ou_ajustar_papel(conexao: psycopg.Connection, papel: str, login: str) -> None:
    verbo = "ALTER" if _papel_existe(conexao, papel) else "CREATE"
    conexao.execute(
        sql.SQL("{verbo} ROLE {papel} WITH {login} NOINHERIT " + _ATRIBUTOS_RESTRITOS).format(
            verbo=sql.SQL(verbo), papel=sql.Identifier(papel), login=sql.SQL(login)
        )
    )


def provisionar(conexao_superusuario: psycopg.Connection, banco: str, senhas: SenhasPapeis) -> None:
    """Cria (ou ajusta) os papéis e o banco da aplicação.

    A conexão precisa ser de superusuário e estar em modo autocommit, porque
    ``CREATE DATABASE`` não roda dentro de transação.
    """
    if not conexao_superusuario.autocommit:
        raise ValueError("A conexão de provisionamento precisa estar em autocommit.")
    c = conexao_superusuario

    _criar_ou_ajustar_papel(c, PAPEL_DONO, "NOLOGIN")
    for papel in PAPEIS_COM_LOGIN:
        _criar_ou_ajustar_papel(c, papel, "LOGIN")
        c.execute(
            sql.SQL("ALTER ROLE {papel} WITH PASSWORD {senha}").format(
                papel=sql.Identifier(papel),
                senha=sql.Literal(senhas.de(papel).get_secret_value()),
            )
        )

    # app_migracao pode assumir app_dono (SET ROLE), sem herdar seus privilégios.
    c.execute(
        sql.SQL("GRANT {dono} TO {migracao} WITH INHERIT FALSE, SET TRUE").format(
            dono=sql.Identifier(PAPEL_DONO), migracao=sql.Identifier(PAPEL_MIGRACAO)
        )
    )

    # A conexão da trava de instância não pode ser derrubada por inatividade.
    c.execute(
        sql.SQL("ALTER ROLE {servico} SET idle_session_timeout = 0").format(
            servico=sql.Identifier(PAPEL_SERVICO)
        )
    )

    existe = c.execute("SELECT 1 FROM pg_database WHERE datname = %s", (banco,)).fetchone()
    if existe is None:
        c.execute(
            sql.SQL("CREATE DATABASE {banco} OWNER {dono} ENCODING 'UTF8'").format(
                banco=sql.Identifier(banco), dono=sql.Identifier(PAPEL_DONO)
            )
        )

    c.execute(
        sql.SQL("REVOKE ALL ON DATABASE {banco} FROM PUBLIC").format(banco=sql.Identifier(banco))
    )
    c.execute(
        sql.SQL("GRANT CONNECT ON DATABASE {banco} TO {papeis}").format(
            banco=sql.Identifier(banco),
            papeis=sql.SQL(", ").join(sql.Identifier(p) for p in PAPEIS_COM_LOGIN),
        )
    )
