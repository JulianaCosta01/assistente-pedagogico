"""Testes do núcleo institucional e do isolamento entre escolas (D-04).

Usa apenas dados fictícios de duas instituições.
"""

from collections.abc import Iterator
from dataclasses import dataclass

import psycopg
import pytest

from suporte.bancos import Escritor
from suporte.cluster_postgres import ClusterPostgres

pytestmark = pytest.mark.integracao


@dataclass
class Escola:
    instituicao: int
    periodo: int
    atribuicao: int
    turma: int
    disciplina: int


def _id(linha: tuple[object, ...] | None) -> int:
    assert linha is not None
    valor = linha[0]
    assert isinstance(valor, int)
    return valor


def _criar_escola(e: Escritor, apelido: str, funcao: str) -> Escola:
    inst = _id(
        e.executar(
            "INSERT INTO principal.instituicao (nome, apelido) VALUES (%s, %s) RETURNING id",
            (f"Escola Fictícia {apelido}", apelido),
        )
    )
    periodo = _id(
        e.executar(
            "INSERT INTO principal.periodo_letivo (instituicao_id, ano, inicio, fim) "
            "VALUES (%s, 2027, '2027-02-01', '2027-12-15') RETURNING id",
            (inst,),
        )
    )
    atribuicao = _id(
        e.executar(
            "INSERT INTO principal.atribuicao "
            "(instituicao_id, periodo_letivo_id, funcao, vigencia_inicio) "
            "VALUES (%s, %s, %s, '2027-02-01') RETURNING id",
            (inst, periodo, funcao),
        )
    )
    turma = _id(
        e.executar(
            "INSERT INTO principal.turma (instituicao_id, periodo_letivo_id, nome, ano_serie) "
            "VALUES (%s, %s, 'Turma Fictícia 1', '3º ano') RETURNING id",
            (inst, periodo),
        )
    )
    disciplina = _id(
        e.executar(
            "INSERT INTO principal.disciplina (instituicao_id, nome) "
            "VALUES (%s, 'Matemática') RETURNING id",
            (inst,),
        )
    )
    return Escola(inst, periodo, atribuicao, turma, disciplina)


@pytest.fixture
def cenario(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> Iterator[tuple[Escritor, Escola, Escola]]:
    escritor = Escritor(cluster_provisionado, banco_migrado)
    a = _criar_escola(escritor, "ficticia-a", "regente")
    b = _criar_escola(escritor, "ficticia-b", "planejamento")
    yield escritor, a, b
    escritor.fechar()


def _inserir_atendimento(e: Escritor, inst: int, atrib: int, turma: int, disc: int) -> None:
    e.executar(
        "INSERT INTO principal.atendimento (instituicao_id, atribuicao_id, turma_id, "
        "disciplina_id, dia_semana, inicio, fim, vigencia_inicio) "
        "VALUES (%s, %s, %s, %s, 1, '07:30', '08:20', '2027-02-01')",
        (inst, atrib, turma, disc),
    )


def test_atendimento_coerente_e_aceito(cenario: tuple[Escritor, Escola, Escola]) -> None:
    e, a, _ = cenario
    _inserir_atendimento(e, a.instituicao, a.atribuicao, a.turma, a.disciplina)


@pytest.mark.parametrize("estrangeiro", ["atribuicao", "turma", "disciplina"])
def test_atendimento_nao_referencia_outra_escola(
    cenario: tuple[Escritor, Escola, Escola], estrangeiro: str
) -> None:
    e, a, b = cenario
    ids = {"atribuicao": a.atribuicao, "turma": a.turma, "disciplina": a.disciplina}
    ids[estrangeiro] = getattr(b, estrangeiro)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        _inserir_atendimento(e, a.instituicao, ids["atribuicao"], ids["turma"], ids["disciplina"])


def test_turma_nao_usa_periodo_de_outra_escola(cenario: tuple[Escritor, Escola, Escola]) -> None:
    e, a, b = cenario
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        e.executar(
            "INSERT INTO principal.turma (instituicao_id, periodo_letivo_id, nome, ano_serie) "
            "VALUES (%s, %s, 'Intrusa', '4º ano')",
            (a.instituicao, b.periodo),
        )


def test_mudar_instituicao_de_turma_com_vinculos_e_recusado(
    cenario: tuple[Escritor, Escola, Escola],
) -> None:
    e, a, b = cenario
    _inserir_atendimento(e, a.instituicao, a.atribuicao, a.turma, a.disciplina)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        e.executar(
            "UPDATE principal.turma SET instituicao_id = %s WHERE id = %s",
            (b.instituicao, a.turma),
        )


def test_funcao_desconhecida_e_recusada(cenario: tuple[Escritor, Escola, Escola]) -> None:
    e, a, _ = cenario
    with pytest.raises(psycopg.errors.CheckViolation):
        e.executar(
            "INSERT INTO principal.atribuicao "
            "(instituicao_id, periodo_letivo_id, funcao, vigencia_inicio) "
            "VALUES (%s, %s, 'diretora', '2027-02-01')",
            (a.instituicao, a.periodo),
        )


def test_dia_da_semana_fora_do_intervalo_e_recusado(
    cenario: tuple[Escritor, Escola, Escola],
) -> None:
    e, a, _ = cenario
    with pytest.raises(psycopg.errors.CheckViolation):
        e.executar(
            "INSERT INTO principal.atendimento (instituicao_id, atribuicao_id, turma_id, "
            "disciplina_id, dia_semana, inicio, fim, vigencia_inicio) "
            "VALUES (%s, %s, %s, %s, 8, '07:30', '08:20', '2027-02-01')",
            (a.instituicao, a.atribuicao, a.turma, a.disciplina),
        )


def test_servico_nao_apaga_registros_do_nucleo(cenario: tuple[Escritor, Escola, Escola]) -> None:
    e, a, _ = cenario
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        e.executar("DELETE FROM principal.disciplina WHERE id = %s", (a.disciplina,))


def test_atendimento_marcado_como_provisorio(cenario: tuple[Escritor, Escola, Escola]) -> None:
    e, _, _ = cenario
    comentario = e.executar("SELECT obj_description('principal.atendimento'::regclass)")
    assert comentario is not None
    assert str(comentario[0]).startswith("PROVISÓRIA (D-08)")
