"""Agendamentos recorrentes: materialização idempotente e agendador."""

import threading
import time as tempo
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, time, timedelta

import pytest
from sqlalchemy import text

from assistente_pedagogico.operacao.batimentos import Batimentos
from assistente_pedagogico.tarefas.agendamento import (
    Agendador,
    cadastrar_agendamento,
    materializar,
)
from assistente_pedagogico.tarefas.tipos import AoVencer, Fila, RegistroDeTipos, TipoTarefa
from suporte.cluster_postgres import ClusterPostgres
from suporte.instancias import InstanciaDeTeste

pytestmark = pytest.mark.integracao

SEXTA = 5
TODOS_OS_DIAS = range(1, 8)


def _utc(ano: int, mes: int, dia: int, hora: int = 0, minuto: int = 0) -> datetime:
    return datetime(ano, mes, dia, hora, minuto, tzinfo=UTC)


def _registro() -> RegistroDeTipos:
    registro = RegistroDeTipos()
    registro.registrar(
        TipoTarefa(
            "gerar_semana",
            Fila.GERACAO,
            lambda _t, _c: None,
            validade_padrao=timedelta(hours=1),
            ao_vencer=AoVencer.CONSULTAR_PROFESSORA,
        )
    )
    return registro


@pytest.fixture
def instancia(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> Iterator[InstanciaDeTeste]:
    i = InstanciaDeTeste(cluster_provisionado, banco_migrado, "a")
    i.iniciar()
    yield i
    i.encerrar()


def _tarefas(i: InstanciaDeTeste) -> list[dict[str, object]]:
    with i.motor.connect() as c:
        linhas = c.execute(
            text(
                "SELECT chave_idempotencia, agendada_para, valida_ate, estado "
                "FROM principal.tarefa ORDER BY agendada_para"
            )
        ).all()
    return [dict(linha._mapping) for linha in linhas]


def test_cria_uma_tarefa_por_ocorrencia_no_horario_utc(instancia: InstanciaDeTeste) -> None:
    registro = _registro()
    with instancia.motor.begin() as c:
        cadastrar_agendamento(
            c, "semanal", "gerar_semana", [SEXTA], time(14), referencia=_utc(2027, 3, 1)
        )
        criadas = materializar(c, registro, agora=_utc(2027, 3, 5, 17, 5))

    [tarefa] = _tarefas(instancia)
    assert len(criadas) == 1
    assert tarefa["agendada_para"] == _utc(2027, 3, 5, 17, 0)
    assert tarefa["valida_ate"] == _utc(2027, 3, 5, 18, 0)
    assert tarefa["chave_idempotencia"] == "agendamento:semanal:2027-03-05T17:00:00+00:00"


def test_materializar_duas_vezes_nao_duplica(instancia: InstanciaDeTeste) -> None:
    registro = _registro()
    agora = _utc(2027, 3, 5, 17, 5)
    with instancia.motor.begin() as c:
        cadastrar_agendamento(
            c, "semanal", "gerar_semana", [SEXTA], time(14), referencia=_utc(2027, 3, 1)
        )
        primeira = materializar(c, registro, agora=agora)
        segunda = materializar(c, registro, agora=agora)
    assert len(primeira) == 1
    assert segunda == []
    assert len(_tarefas(instancia)) == 1


def test_idempotente_mesmo_se_a_marcacao_se_perder(instancia: InstanciaDeTeste) -> None:
    """A chave da tarefa protege mesmo se ultima_materializada voltar atrás."""
    registro = _registro()
    agora = _utc(2027, 3, 5, 17, 5)
    with instancia.motor.begin() as c:
        cadastrar_agendamento(
            c, "semanal", "gerar_semana", [SEXTA], time(14), referencia=_utc(2027, 3, 1)
        )
        materializar(c, registro, agora=agora)
        c.execute(text("UPDATE principal.agendamento_recorrente SET ultima_materializada = NULL"))
        assert materializar(c, registro, agora=agora) == []
    assert len(_tarefas(instancia)) == 1


def test_ocorrencias_perdidas_sao_todas_materializadas(instancia: InstanciaDeTeste) -> None:
    registro = _registro()
    with instancia.motor.begin() as c:
        cadastrar_agendamento(
            c, "semanal", "gerar_semana", [SEXTA], time(14), referencia=_utc(2027, 3, 1)
        )
        criadas = materializar(c, registro, agora=_utc(2027, 3, 20, 12, 0))
    assert len(criadas) == 3
    assert [t["agendada_para"] for t in _tarefas(instancia)] == [
        _utc(2027, 3, 5, 17),
        _utc(2027, 3, 12, 17),
        _utc(2027, 3, 19, 17),
    ]


def test_atraso_alem_do_limite_nao_e_materializado(instancia: InstanciaDeTeste) -> None:
    registro = _registro()
    with instancia.motor.begin() as c:
        cadastrar_agendamento(
            c, "diario", "gerar_semana", TODOS_OS_DIAS, time(9), referencia=_utc(2027, 1, 1)
        )
        criadas = materializar(
            c, registro, agora=_utc(2027, 4, 11, 13, 0), limite_atraso=timedelta(days=10)
        )
    assert len(criadas) == 10


def test_agendamento_inativo_e_ignorado(instancia: InstanciaDeTeste) -> None:
    with instancia.motor.begin() as c:
        cadastrar_agendamento(
            c, "semanal", "gerar_semana", [SEXTA], time(14), referencia=_utc(2027, 3, 1)
        )
        c.execute(text("UPDATE principal.agendamento_recorrente SET ativo = false"))
        assert materializar(c, _registro(), agora=_utc(2027, 3, 20)) == []


def test_tipo_desconhecido_nao_impede_os_demais(instancia: InstanciaDeTeste) -> None:
    with instancia.motor.begin() as c:
        cadastrar_agendamento(
            c, "a_orfao", "tipo_inexistente", [SEXTA], time(14), referencia=_utc(2027, 3, 1)
        )
        cadastrar_agendamento(
            c, "b_valido", "gerar_semana", [SEXTA], time(14), referencia=_utc(2027, 3, 1)
        )
        criadas = materializar(c, _registro(), agora=_utc(2027, 3, 5, 17, 5))
    assert len(criadas) == 1


def test_cadastro_recusa_fuso_inexistente(instancia: InstanciaDeTeste) -> None:
    from zoneinfo import ZoneInfoNotFoundError

    with instancia.motor.begin() as c, pytest.raises(ZoneInfoNotFoundError):
        cadastrar_agendamento(c, "x", "gerar_semana", [SEXTA], time(14), fuso="Lugar/Nenhum")


def _aguardar(condicao: Callable[[], bool], limite_s: float = 10.0) -> None:
    fim = tempo.monotonic() + limite_s
    while not condicao():
        if tempo.monotonic() > fim:
            raise AssertionError("condição não ocorreu no limite de tempo")
        tempo.sleep(0.02)


def test_agendador_materializa_e_aplica_a_validade(instancia: InstanciaDeTeste) -> None:
    registro = _registro()
    with instancia.motor.begin() as c:
        agora = c.execute(text("SELECT now()")).scalar_one()
        cadastrar_agendamento(
            c,
            "diario",
            "gerar_semana",
            TODOS_OS_DIAS,
            time(0),
            referencia=agora - timedelta(days=3),
        )
    batimentos = Batimentos()
    parar = threading.Event()
    fatais: list[tuple[str, BaseException]] = []
    agendador = Agendador(
        registro, instancia.motor, batimentos, parar, lambda n, e: fatais.append((n, e)), 0.05
    )
    agendador.iniciar()
    try:
        _aguardar(lambda: len(_tarefas(instancia)) >= 3)
        _aguardar(
            lambda: sum(t["estado"] == "aguardando_professora" for t in _tarefas(instancia)) >= 2
        )
        assert batimentos.idade_s("agendador") is not None
    finally:
        parar.set()
        assert agendador.aguardar(5)
    assert fatais == []
    for tarefa in _tarefas(instancia):
        assert tarefa["estado"] in ("pronta", "aguardando_professora")


def test_agendador_com_epoca_vencida_e_fatal(
    instancia: InstanciaDeTeste, cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    instancia.trava.liberar()
    nova = InstanciaDeTeste(cluster_provisionado, banco_migrado, "b")
    nova.iniciar()
    try:
        with nova.motor.begin() as c:
            cadastrar_agendamento(
                c, "semanal", "gerar_semana", [SEXTA], time(14), referencia=_utc(2020, 1, 1)
            )
        parar = threading.Event()
        fatais: list[tuple[str, BaseException]] = []
        agendador = Agendador(
            _registro(),
            instancia.motor,
            Batimentos(),
            parar,
            lambda n, e: fatais.append((n, e)),
            0.05,
        )
        agendador.iniciar()
        assert agendador.aguardar(10)
    finally:
        nova.encerrar()
    assert [nome for nome, _ in fatais] == ["agendador"]
