"""Testes do vigia (D-47, D-50)."""

import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from sqlalchemy import text

from assistente_pedagogico.configuracao import LimiteComponente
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
    i: InstanciaDeTeste,
    batimentos: Batimentos,
    pasta: Path,
    falhas: Falhas,
    limites: dict[str, LimiteComponente] | None = None,
    ativos: tuple[str, ...] = (),
    relogio: Callable[[], float] = time.monotonic,
) -> Vigia:
    return Vigia(
        i.motor,
        i.token,
        batimentos,
        pasta / NOME_ARQUIVO_HEARTBEAT,
        threading.Event(),
        lambda codigo, motivo, componente: falhas.append((codigo, motivo, componente)),
        0.05,
        limites=limites,
        ativos=ativos,
        relogio=relogio,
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


# --------------------------------------------------------------------------
# Limites por componente
# --------------------------------------------------------------------------


LIMITES = {
    "agendador": LimiteComponente(intervalo_s=1, limite_s=10),
    "geracao": LimiteComponente(intervalo_s=1, limite_s=60),
}


class Relogio:
    def __init__(self) -> None:
        self.agora = 1000.0

    def __call__(self) -> float:
        return self.agora


def _vigia_com_limites(
    i: InstanciaDeTeste, pasta: Path, falhas: Falhas, relogio: Relogio
) -> tuple[Vigia, Batimentos]:
    batimentos = Batimentos(relogio=relogio)
    vigia = _vigia(
        i,
        batimentos,
        pasta,
        falhas,
        limites=LIMITES,
        ativos=("agendador", "geracao"),
        relogio=relogio,
    )
    return vigia, batimentos


def test_componentes_dentro_do_limite(instancia: InstanciaDeTeste, tmp_path: Path) -> None:
    relogio = Relogio()
    falhas: Falhas = []
    vigia, batimentos = _vigia_com_limites(instancia, tmp_path, falhas, relogio)
    batimentos.registrar("agendador")
    batimentos.registrar("geracao")
    relogio.agora += 9
    assert vigia.verificar_uma_vez() is True
    assert falhas == []


def test_componente_atrasado_e_travamento(instancia: InstanciaDeTeste, tmp_path: Path) -> None:
    relogio = Relogio()
    falhas: Falhas = []
    vigia, batimentos = _vigia_com_limites(instancia, tmp_path, falhas, relogio)
    batimentos.registrar("agendador")
    batimentos.registrar("geracao")
    relogio.agora += 11  # agendador passou de 10 s; geração ainda dentro de 60 s

    assert vigia.verificar_uma_vez() is False
    [(codigo, _motivo, componente)] = falhas
    assert codigo is CodigoSaida.TRAVAMENTO
    assert componente == "agendador"
    assert not vigia.arquivo_heartbeat.exists(), "travado: o arquivo não é atualizado"


def test_componente_ativo_que_nunca_bateu_e_travamento_apos_o_limite(
    instancia: InstanciaDeTeste, tmp_path: Path
) -> None:
    relogio = Relogio()
    falhas: Falhas = []
    vigia, batimentos = _vigia_com_limites(instancia, tmp_path, falhas, relogio)
    batimentos.registrar("agendador")
    relogio.agora += 30
    batimentos.registrar("agendador")
    assert vigia.verificar_uma_vez() is True  # geração ainda dentro de 60 s
    relogio.agora += 31
    batimentos.registrar("agendador")
    assert vigia.verificar_uma_vez() is False
    assert [componente for _, _, componente in falhas] == ["geracao"]


def test_componente_inativo_nao_e_cobrado(instancia: InstanciaDeTeste, tmp_path: Path) -> None:
    relogio = Relogio()
    falhas: Falhas = []
    batimentos = Batimentos(relogio=relogio)
    vigia = _vigia(
        instancia,
        batimentos,
        tmp_path,
        falhas,
        limites=LIMITES,
        ativos=("agendador",),
        relogio=relogio,
    )
    batimentos.registrar("agendador")
    relogio.agora += 5
    assert vigia.verificar_uma_vez() is True


def test_componente_ativo_sem_limite_e_recusado(
    instancia: InstanciaDeTeste, tmp_path: Path
) -> None:
    with pytest.raises(ValueError, match="sem limite"):
        _vigia(instancia, Batimentos(), tmp_path, [], limites=LIMITES, ativos=("envio",))
