"""Criação e remoção de bancos isolados por teste no cluster temporário."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from psycopg import sql
from pydantic import SecretStr
from sqlalchemy import URL

from assistente_pedagogico.banco.papeis import (
    PAPEIS_COM_LOGIN,
    PAPEL_DONO,
    SenhasPapeis,
    provisionar,
)
from suporte.cluster_postgres import ClusterPostgres

SENHAS_TESTE = SenhasPapeis(
    migracao=SecretStr("migracao-ficticia"),
    servico=SecretStr("servico-ficticio"),
    retencao=SecretStr("retencao-ficticia"),
)


def url(cluster: ClusterPostgres, usuario: str, banco: str) -> URL:
    """URL do SQLAlchemy para o cluster de teste (autenticação trust, sem senha)."""
    return URL.create(
        "postgresql+psycopg", username=usuario, host="127.0.0.1", port=cluster.porta, database=banco
    )


def _nome_unico(prefixo: str) -> str:
    return f"{prefixo}_{uuid.uuid4().hex[:12]}"


def criar_tabela_protegida(
    cluster: ClusterPostgres,
    banco: str,
    nome: str = "registro_teste",
    papeis_escrita: tuple[str, ...] = ("app_assistente",),
) -> str:
    """Cria, como as migrações fazem, uma tabela de estado protegida pelo fencing."""
    tabela = sql.Identifier("principal", nome)
    with cluster.conectar("app_migracao", banco) as c:
        c.execute("SET ROLE app_dono")
        c.execute(
            sql.SQL(
                "CREATE TABLE {} (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, valor text)"
            ).format(tabela)
        )
        c.execute(
            sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON {} TO {}").format(
                tabela, sql.SQL(", ").join(sql.Identifier(p) for p in papeis_escrita)
            )
        )
        c.execute("SELECT principal.proteger_tabela_estado(%s::regclass)", (f"principal.{nome}",))
    return f"principal.{nome}"


class Escritor:
    """Conexão do serviço que já assumiu a época e escreve com ela declarada."""

    def __init__(self, cluster: ClusterPostgres, banco: str, papel: str = "app_assistente") -> None:
        self.conexao = cluster.conectar(papel, banco)
        self.conexao.execute("SELECT pg_advisory_lock(41020, 1)")
        linha = self.conexao.execute("SELECT principal.assumir_epoca('teste')").fetchone()
        assert linha is not None
        self.epoca = int(linha[0])

    def executar(
        self, comando: str, parametros: tuple[object, ...] = ()
    ) -> tuple[object, ...] | None:
        with self.conexao.transaction():
            self.conexao.execute("SELECT set_config('app.epoca', %s, true)", (str(self.epoca),))
            cursor = self.conexao.execute(comando, parametros)
            return cursor.fetchone() if cursor.description else None

    def fechar(self) -> None:
        self.conexao.close()


def remover_banco(cluster: ClusterPostgres, nome: str) -> None:
    with cluster.conectar() as c:
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(nome)))


@contextmanager
def banco_vazio(cluster: ClusterPostgres) -> Iterator[str]:
    """Banco recém-provisionado, sem migrações."""
    nome = _nome_unico("vazio")
    with cluster.conectar() as c:
        provisionar(c, nome, SENHAS_TESTE)
    try:
        yield nome
    finally:
        remover_banco(cluster, nome)


@contextmanager
def banco_a_partir_de_modelo(cluster: ClusterPostgres, modelo: str) -> Iterator[str]:
    """Cópia de um banco-modelo já migrado (rápido: evita migrar a cada teste)."""
    nome = _nome_unico("teste")
    with cluster.conectar() as c:
        c.execute(
            sql.SQL("CREATE DATABASE {nome} TEMPLATE {modelo} OWNER {dono}").format(
                nome=sql.Identifier(nome),
                modelo=sql.Identifier(modelo),
                dono=sql.Identifier(PAPEL_DONO),
            )
        )
        c.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(nome)))
        c.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(nome),
                sql.SQL(", ").join(sql.Identifier(p) for p in PAPEIS_COM_LOGIN),
            )
        )
    try:
        yield nome
    finally:
        remover_banco(cluster, nome)
