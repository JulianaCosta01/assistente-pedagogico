"""Testes da notificação ao systemd e da regra do WATCHDOG=1 (D-50)."""

import socket
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import URL

from assistente_pedagogico.banco.papeis import PAPEL_MIGRACAO
from assistente_pedagogico.banco.sessao import EpocaDaInstancia, criar_motor
from assistente_pedagogico.configuracao import LimiteComponente
from assistente_pedagogico.operacao import systemd
from assistente_pedagogico.operacao.batimentos import Batimentos
from assistente_pedagogico.operacao.inicializacao import CodigoSaida
from assistente_pedagogico.operacao.vigia import NOME_ARQUIVO_HEARTBEAT, Vigia
from suporte.cluster_postgres import ClusterPostgres, porta_livre
from suporte.instancias import InstanciaDeTeste

linux = pytest.mark.skipif(sys.platform == "win32", reason="NOTIFY_SOCKET só existe no Linux")


@pytest.fixture
def receptor(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[socket.socket]:
    caminho = tmp_path / "notify.sock"
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    sock.bind(str(caminho))
    sock.settimeout(2)
    monkeypatch.setenv("NOTIFY_SOCKET", str(caminho))
    yield sock
    sock.close()


@linux
def test_envia_ao_socket(receptor: socket.socket) -> None:
    assert systemd.enviar("READY=1") is True
    assert receptor.recv(100) == b"READY=1"


@linux
def test_socket_abstrato(monkeypatch: pytest.MonkeyPatch) -> None:
    nome = f"assistente-teste-{uuid.uuid4().hex}"
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.bind("\0" + nome)
        sock.settimeout(2)
        monkeypatch.setenv("NOTIFY_SOCKET", "@" + nome)
        assert systemd.enviar("WATCHDOG=1") is True
        assert sock.recv(100) == b"WATCHDOG=1"


def test_sem_systemd_nao_envia(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTIFY_SOCKET", raising=False)
    assert systemd.enviar("READY=1") is False
    systemd.notificar("READY=1")  # não levanta


@linux
def test_socket_inexistente_nao_levanta(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("NOTIFY_SOCKET", str(tmp_path / "nao_existe.sock"))
    assert systemd.enviar("READY=1") is False


def test_intervalo_do_watchdog(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WATCHDOG_USEC", "90000000")
    monkeypatch.delenv("WATCHDOG_PID", raising=False)
    assert systemd.intervalo_do_watchdog_s() == 90
    monkeypatch.setenv("WATCHDOG_PID", "1")  # destinado a outro processo
    assert systemd.intervalo_do_watchdog_s() is None


# --- WATCHDOG=1 só depois do ciclo completo ------------------------------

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
    alimentacoes: list[str],
    ativos: tuple[str, ...] = (),
) -> Vigia:
    return Vigia(
        i.motor,
        i.token,
        batimentos,
        pasta / NOME_ARQUIVO_HEARTBEAT,
        threading.Event(),
        lambda codigo, motivo, componente: falhas.append((codigo, motivo, componente)),
        0.05,
        limites={"geracao": LimiteComponente(intervalo_s=0.01, limite_s=0.2)},
        ativos=ativos,
        trava=i.trava,
        ao_concluir=lambda: alimentacoes.append("WATCHDOG=1"),
    )


@pytest.mark.integracao
def test_alimenta_somente_apos_persistir(instancia: InstanciaDeTeste, tmp_path: Path) -> None:
    alimentacoes: list[str] = []
    falhas: Falhas = []
    vigia = _vigia(instancia, Batimentos(), tmp_path, falhas, alimentacoes)
    assert vigia.verificar_uma_vez() is True
    assert alimentacoes == ["WATCHDOG=1"]
    assert (tmp_path / NOME_ARQUIVO_HEARTBEAT).exists()


@pytest.mark.integracao
def test_nao_alimenta_com_epoca_vencida(
    instancia: InstanciaDeTeste,
    tmp_path: Path,
    cluster_provisionado: ClusterPostgres,
    banco_migrado: str,
) -> None:
    alimentacoes: list[str] = []
    falhas: Falhas = []
    vigia = _vigia(instancia, Batimentos(), tmp_path, falhas, alimentacoes)
    with cluster_provisionado.conectar(PAPEL_MIGRACAO, banco_migrado) as c:
        c.execute("SET ROLE app_dono")
        c.execute("UPDATE principal.controle_instancia SET epoca = epoca + 1")
    assert vigia.verificar_uma_vez() is False
    assert alimentacoes == []
    assert [codigo for codigo, _, _ in falhas] == [CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA]


def test_nao_alimenta_com_banco_inacessivel(tmp_path: Path) -> None:
    epoca = EpocaDaInstancia()
    epoca.definir(1)
    motor = criar_motor(
        URL.create("postgresql+psycopg", username="x", host="127.0.0.1", port=porta_livre()),
        epoca,
    )
    alimentacoes: list[str] = []
    vigia = Vigia(
        motor,
        1,
        Batimentos(),
        tmp_path / NOME_ARQUIVO_HEARTBEAT,
        threading.Event(),
        lambda _c, _m, _comp: None,
        0.05,
        ao_concluir=lambda: alimentacoes.append("WATCHDOG=1"),
    )
    try:
        assert vigia.verificar_uma_vez() is False
    finally:
        motor.dispose()
    assert alimentacoes == []
    assert not (tmp_path / NOME_ARQUIVO_HEARTBEAT).exists()


@pytest.mark.integracao
def test_nao_alimenta_com_componente_travado_nem_depois(
    instancia: InstanciaDeTeste, tmp_path: Path
) -> None:
    alimentacoes: list[str] = []
    falhas: Falhas = []
    batimentos = Batimentos()
    batimentos.registrar("geracao")
    vigia = _vigia(instancia, batimentos, tmp_path, falhas, alimentacoes, ativos=("geracao",))
    threading.Event().wait(0.3)  # geracao para de bater e passa do limite
    assert vigia.verificar_uma_vez() is False
    assert [codigo for codigo, _, _ in falhas] == [CodigoSaida.TRAVAMENTO]
    batimentos.registrar("geracao")  # mesmo que volte, o watchdog não é mais alimentado
    assert vigia.verificar_uma_vez() is False
    assert alimentacoes == []


@linux
def test_receptor_que_nao_le_nao_bloqueia(receptor: socket.socket) -> None:
    """O systemd sempre lê; se não ler, o envio desiste em vez de travar o serviço."""
    for _ in range(5000):
        inicio = time.monotonic()
        if not systemd.enviar("WATCHDOG=1"):
            break
    else:
        pytest.fail("a fila do socket nunca encheu")
    # o envio que encontrou a fila cheia desistiu depois do timeout, sem travar
    assert time.monotonic() - inicio < systemd.TIMEOUT_ENVIO_S + 1
