"""Cálculo de recorrência e conversão de fuso (D-39). Sem banco de dados."""

import importlib.util
import zoneinfo
from collections.abc import Iterator
from datetime import UTC, datetime, time

import pytest

from assistente_pedagogico.tarefas.agendamento import ocorrencias_entre

SEXTA = 5
SP = "America/Sao_Paulo"


def _utc(ano: int, mes: int, dia: int, hora: int = 0, minuto: int = 0) -> datetime:
    return datetime(ano, mes, dia, hora, minuto, tzinfo=UTC)


def test_sexta_14h_em_sao_paulo_e_17h_utc() -> None:
    ocorrencias = ocorrencias_entre([SEXTA], time(14, 0), SP, _utc(2027, 3, 1), _utc(2027, 3, 8))
    assert ocorrencias == [_utc(2027, 3, 5, 17, 0)]


def test_varios_dias_da_semana_em_ordem() -> None:
    ocorrencias = ocorrencias_entre([1, 3], time(7, 30), SP, _utc(2027, 3, 1), _utc(2027, 3, 8))
    assert ocorrencias == [_utc(2027, 3, 1, 10, 30), _utc(2027, 3, 3, 10, 30)]


def test_intervalo_exclui_o_inicio_e_inclui_o_fim() -> None:
    exatamente = _utc(2027, 3, 5, 17, 0)
    assert ocorrencias_entre([SEXTA], time(14), SP, exatamente, _utc(2027, 3, 6)) == []
    assert ocorrencias_entre([SEXTA], time(14), SP, _utc(2027, 3, 5), exatamente) == [exatamente]


def test_horario_local_noturno_cai_no_dia_seguinte_em_utc() -> None:
    ocorrencias = ocorrencias_entre([SEXTA], time(22, 30), SP, _utc(2027, 3, 1), _utc(2027, 3, 8))
    assert ocorrencias == [_utc(2027, 3, 6, 1, 30)]


def test_usa_a_base_iana_e_nao_um_deslocamento_fixo() -> None:
    """Em 09/11/2018, São Paulo estava em horário de verão (UTC-2); em 01/03/2019, não.

    Com deslocamento fixo de -3, a primeira ocorrência daria 17:00 UTC.
    """
    em_horario_de_verao = ocorrencias_entre(
        [SEXTA], time(14), SP, _utc(2018, 11, 5), _utc(2018, 11, 12)
    )
    fora_do_horario_de_verao = ocorrencias_entre(
        [SEXTA], time(14), SP, _utc(2019, 2, 25), _utc(2019, 3, 4)
    )
    assert em_horario_de_verao == [_utc(2018, 11, 9, 16, 0)]
    assert fora_do_horario_de_verao == [_utc(2019, 3, 1, 17, 0)]


def test_horario_inexistente_na_virada_do_horario_de_verao_gera_uma_ocorrencia() -> None:
    """00:30 de 04/11/2018 não existiu em São Paulo (00:00 virou 01:00)."""
    ocorrencias = ocorrencias_entre([7], time(0, 30), SP, _utc(2018, 11, 3), _utc(2018, 11, 5))
    assert len(ocorrencias) == 1


def test_outro_fuso_configurado() -> None:
    ocorrencias = ocorrencias_entre(
        [SEXTA], time(14), "America/Manaus", _utc(2027, 3, 1), _utc(2027, 3, 8)
    )
    assert ocorrencias == [_utc(2027, 3, 5, 18, 0)]


def test_instantes_sem_fuso_sao_recusados() -> None:
    with pytest.raises(ValueError, match="fuso horário"):
        ocorrencias_entre([SEXTA], time(14), SP, datetime(2027, 3, 1), _utc(2027, 3, 8))  # noqa: DTZ001


@pytest.mark.parametrize("dias", [[], [0], [8]])
def test_dias_invalidos_sao_recusados(dias: list[int]) -> None:
    with pytest.raises(ValueError, match="dias da semana"):
        ocorrencias_entre(dias, time(14), SP, _utc(2027, 3, 1), _utc(2027, 3, 8))


def test_fuso_inexistente_e_recusado() -> None:
    with pytest.raises(zoneinfo.ZoneInfoNotFoundError):
        ocorrencias_entre(
            [SEXTA], time(14), "America/Inexistente", _utc(2027, 3, 1), _utc(2027, 3, 8)
        )


@pytest.fixture
def somente_pacote_tzdata() -> Iterator[None]:
    """Força o zoneinfo a usar só o pacote tzdata, como acontece no Windows."""
    zoneinfo.reset_tzpath(to=[])
    zoneinfo.ZoneInfo.clear_cache()
    yield
    zoneinfo.reset_tzpath()
    zoneinfo.ZoneInfo.clear_cache()


@pytest.mark.skipif(
    importlib.util.find_spec("tzdata") is None,
    reason="pacote tzdata não instalado (é dependência só no Windows)",
)
def test_calculo_com_o_pacote_tzdata(somente_pacote_tzdata: None) -> None:
    em_horario_de_verao = ocorrencias_entre(
        [SEXTA], time(14), SP, _utc(2018, 11, 5), _utc(2018, 11, 12)
    )
    assert em_horario_de_verao == [_utc(2018, 11, 9, 16, 0)]
    assert ocorrencias_entre([SEXTA], time(14), SP, _utc(2027, 3, 1), _utc(2027, 3, 8)) == [
        _utc(2027, 3, 5, 17, 0)
    ]
