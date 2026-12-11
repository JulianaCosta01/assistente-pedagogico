"""RI-3: nenhuma tabela de estado sem proteção (critérios de aceite da D-22).

Lê o catálogo do PostgreSQL e exige, em toda tabela dos schemas de estado, os
dois triggers de proteção, ativos, com o tipo e a função corretos. Uma tabela
nova sem proteção, fora da lista de exceções, quebra a suíte.
"""

import psycopg
import pytest

from suporte.cluster_postgres import ClusterPostgres

pytestmark = pytest.mark.integracao

# Schemas de estado. Ao criar `restrito` e `ia_bruto`, incluí-los aqui.
SCHEMAS_DE_ESTADO = ("principal",)

# Bits de pg_trigger.tgtype.
_LINHA, _ANTES, _INSERT, _DELETE, _UPDATE, _TRUNCATE = 1, 2, 4, 8, 16, 32
TIPO_FENCING = _LINHA | _ANTES | _INSERT | _DELETE | _UPDATE
TIPO_TRUNCATE = _ANTES | _TRUNCATE

# Exceções explícitas, por proteção, com justificativa obrigatória.
EXCECOES_FENCING = {
    "principal.controle_instancia": (
        "É a própria cerca. O serviço não tem INSERT nem UPDATE nela; a única "
        "escrita é principal.assumir_epoca(), que exige a trava de instância."
    ),
}
EXCECOES_TRUNCATE: dict[str, str] = {}


def _triggers(conexao: psycopg.Connection) -> dict[str, dict[str, tuple[int, str, str]]]:
    """{tabela: {nome_trigger: (tgtype, tgenabled, função)}} dos schemas de estado."""
    linhas = conexao.execute(
        """
        SELECT n.nspname || '.' || c.relname,
               t.tgname, t.tgtype, t.tgenabled::text,
               fn.nspname || '.' || p.proname
          FROM pg_class c
          JOIN pg_namespace n ON n.oid = c.relnamespace
          LEFT JOIN pg_trigger t ON t.tgrelid = c.oid AND NOT t.tgisinternal
          LEFT JOIN pg_proc p ON p.oid = t.tgfoid
          LEFT JOIN pg_namespace fn ON fn.oid = p.pronamespace
         WHERE c.relkind IN ('r', 'p')
           AND n.nspname = ANY(%s)
        """,
        (list(SCHEMAS_DE_ESTADO),),
    ).fetchall()
    resultado: dict[str, dict[str, tuple[int, str, str]]] = {}
    for tabela, nome, tipo, ativo, funcao in linhas:
        triggers = resultado.setdefault(tabela, {})
        if nome is not None:
            triggers[nome] = (tipo, ativo, funcao)
    return resultado


def problemas_de_protecao(conexao: psycopg.Connection) -> list[str]:
    problemas: list[str] = []
    esperados = (
        ("fencing_epoca", TIPO_FENCING, "principal.verificar_epoca", EXCECOES_FENCING),
        ("bloqueio_truncate", TIPO_TRUNCATE, "principal.bloquear_truncate", EXCECOES_TRUNCATE),
    )
    for tabela, triggers in sorted(_triggers(conexao).items()):
        for nome, tipo, funcao, excecoes in esperados:
            if tabela in excecoes:
                continue
            achado = triggers.get(nome)
            if achado is None:
                problemas.append(f"{tabela}: falta o trigger {nome}")
            elif achado != (tipo, "O", funcao):
                problemas.append(f"{tabela}: trigger {nome} incorreto ou desativado: {achado}")
    return problemas


def test_todas_as_tabelas_de_estado_estao_protegidas(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    with cluster_provisionado.conectar(banco=banco_migrado) as c:
        assert problemas_de_protecao(c) == []


def test_excecoes_existem_e_tem_justificativa(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    """Exceção para tabela que não existe mais é lixo e esconde erro futuro."""
    with cluster_provisionado.conectar(banco=banco_migrado) as c:
        tabelas = set(_triggers(c))
    for excecoes in (EXCECOES_FENCING, EXCECOES_TRUNCATE):
        for tabela, justificativa in excecoes.items():
            assert tabela in tabelas, f"exceção para tabela inexistente: {tabela}"
            assert len(justificativa) > 30


def test_tabela_nova_sem_protecao_e_detectada(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    with cluster_provisionado.conectar("app_migracao", banco_migrado) as c:
        c.execute("SET ROLE app_dono")
        c.execute("CREATE TABLE principal.esquecida (id int)")
    with cluster_provisionado.conectar(banco=banco_migrado) as c:
        problemas = problemas_de_protecao(c)
    assert "principal.esquecida: falta o trigger fencing_epoca" in problemas
    assert "principal.esquecida: falta o trigger bloqueio_truncate" in problemas


def test_trigger_desativado_e_detectado(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    with cluster_provisionado.conectar("app_migracao", banco_migrado) as c:
        c.execute("SET ROLE app_dono")
        c.execute("ALTER TABLE principal.tarefa DISABLE TRIGGER fencing_epoca")
    with cluster_provisionado.conectar(banco=banco_migrado) as c:
        problemas = problemas_de_protecao(c)
    assert any(p.startswith("principal.tarefa: trigger fencing_epoca") for p in problemas)
