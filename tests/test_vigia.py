"""Testes do vigia (D-47, D-50)."""

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import text

from assistente_pedagogico.operacao.batimentos import Batimentos
from assistente_pedagogico.operacao.inicializacao import CodigoSaida
from assistente_pedagogico.operacao.vigia import NOME_ARQUIVO_HEARTBEAT, Vigia
from suporte.cluster_postgres import ClusterPostgres
from suporte.instancias import InstanciaDeTeste

pytestmark = pytest.mark.integracao

Falhas = list[tuple[CodigoSaida, str, str | None]]


@pytest.fixture
def instancia(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> Iterator[InstanciaDeTeste]:
    i = InstanciaDeTeste(cluster_provisionado, banco_migrado, "a")
    i.iniciar()
    yield i
    i.encerrar()


def _vigia(
    i: InstanciaDeTeste, batimentos: Batimentos, pasta: Path, falhas: Falhas, **extras: object
) -> Vigia:
    return Vigia(
        i.motor,
        i.token,
        batimentos,
        pasta / NOME_ARQUIVO_HEARTBEAT,
        threading.Event(),
        lambda codigo, motivo, componente: falhas.append((codigo, motivo, componente)),
        0.05,
        **extras,
    )


def _heartbeats(i: InstanciaDeTeste) -> dict[str, int]:
    with i.motor.connect() as c:
        linhas = c.execute(
            text("SELECT componente, epoca FROM principal.heartbeat_componente")
        ).all()
    return {str(linha.componente): int(linha.epoca) for linha in linhas}


def test_grava_heartbeats_de_todos_os_componentes(
    instancia: InstanciaDeTeste, tmp_path: Path
) -> None:
    """Cuidado obrigatório 4: heartbeats em heartbeat_componente."""
    batimentos = Batimentos()
    batimentos.registrar("agendador")
    batimentos.registrar("geracao")
    falhas: Falhas = []
    assert _vigia(instancia, batimentos, tmp_path, falhas).verificar_uma_vez() is True

    assert _heartbeats(instancia) == {
        "agendador": instancia.token,
        "geracao": instancia.token,
        "vigia": instancia.token,
    }
    assert falhas == []


def test_arquivo_de_heartbeat_atomico(instancia: InstanciaDeTeste, tmp_path: Path) -> None:
    vigia = _vigia(instancia, Batimentos(), tmp_path, [])
    vigia.verificar_uma_vez()
    conteudo = vigia.arquivo_heartbeat.read_text(encoding="utf-8").split()
    assert len(conteudo) == 2
    assert int(conteudo[1]) == instancia.token
    assert sorted(p.name for p in tmp_path.iterdir()) == [NOME_ARQUIVO_HEARTBEAT]


def test_epoca_vencida_e_fatal_e_nao_atualiza_o_arquivo(
    instancia: InstanciaDeTeste,
    cluster_provisionado: ClusterPostgres,
    banco_migrado: str,
    tmp_path: Path,
) -> None:
    falhas: Falhas = []
    vigia = _vigia(instancia, Batimentos(), tmp_path, falhas)
    assert vigia.verificar_uma_vez()
    antes = vigia.arquivo_heartbeat.read_text(encoding="utf-8")

    instancia.trava.liberar()
    nova = InstanciaDeTeste(cluster_provisionado, banco_migrado, "b")
    nova.iniciar()
    try:
        assert vigia.verificar_uma_vez() is False
    finally:
        nova.encerrar()

    assert [codigo for codigo, _, _ in falhas] == [CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA]
    assert vigia.arquivo_heartbeat.read_text(encoding="utf-8") == antes


def test_falha_no_arquivo_e_informada(instancia: InstanciaDeTeste, tmp_path: Path) -> None:
    vigia = _vigia(instancia, Batimentos(), tmp_path / "inexistente", [])
    assert vigia.verificar_uma_vez() is False
