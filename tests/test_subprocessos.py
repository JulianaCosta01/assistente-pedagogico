"""Testes de subprocessos com timeout e encerramento do grupo."""

import os
import sys
import threading
import time
from pathlib import Path

import pytest

from assistente_pedagogico.operacao.subprocessos import (
    GruposAtivos,
    ResultadoSubprocesso,
    executar,
)

PYTHON = sys.executable

# Filho que cria um neto (que dorme muito), grava o PID do neto e trava.
FILHO_COM_NETO = """
import subprocess, sys, time
neto = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
open(sys.argv[1], "w").write(str(neto.pid))
time.sleep(600)
"""


def _vivo(pid: int) -> bool:
    if os.name == "nt":
        import subprocess

        saida = subprocess.run(  # noqa: S603
            ["tasklist", "/FI", f"PID eq {pid}"],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
        ).stdout
        return str(pid) in saida
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # Zumbi (já morto, aguardando coleta) não conta como vivo.
    estado = Path(f"/proc/{pid}/stat")
    return not (estado.exists() and estado.read_text().split()[2] == "Z")


def _aguardar_morte(pid: int, limite_s: float = 5.0) -> bool:
    fim = time.monotonic() + limite_s
    while time.monotonic() < fim:
        if not _vivo(pid):
            return True
        time.sleep(0.05)
    return False


def _aguardar_arquivo(arquivo: Path, limite_s: float = 10.0) -> str:
    fim = time.monotonic() + limite_s
    while time.monotonic() < fim:
        if arquivo.exists() and arquivo.read_text():
            return arquivo.read_text()
        time.sleep(0.02)
    raise AssertionError("arquivo não apareceu")


def test_execucao_normal_captura_saida_e_codigo() -> None:
    resultado = executar([PYTHON, "-c", "print('olá'); import sys; sys.exit(3)"], timeout_s=30)
    assert resultado.codigo == 3
    assert resultado.saida.strip() == "olá"
    assert not resultado.expirou
    assert not resultado.sucesso


def test_sucesso() -> None:
    assert executar([PYTHON, "-c", "pass"], timeout_s=30).sucesso


def test_timeout_mata_filho_e_neto(tmp_path: Path) -> None:
    arquivo_pid = tmp_path / "neto.pid"
    grupos = GruposAtivos()
    resultado_holder: dict[str, ResultadoSubprocesso] = {}

    def rodar() -> None:
        resultado_holder["r"] = executar(
            [PYTHON, "-c", FILHO_COM_NETO, str(arquivo_pid)],
            timeout_s=2,
            intervalo_sondagem_s=0.1,
            grupos=grupos,
        )

    trabalho = threading.Thread(target=rodar)
    trabalho.start()
    pid_neto = int(_aguardar_arquivo(arquivo_pid))
    assert _vivo(pid_neto)
    trabalho.join(30)

    resultado = resultado_holder["r"]
    assert resultado.expirou is True
    assert _aguardar_morte(pid_neto), "o neto deveria ter sido morto junto com o filho"
    assert grupos.quantidade() == 0


def test_cancelamento_interrompe(tmp_path: Path) -> None:
    cancelado = threading.Event()
    cancelado.set()
    resultado = executar(
        [PYTHON, "-c", "import time; time.sleep(600)"],
        timeout_s=60,
        cancelado=cancelado,
        intervalo_sondagem_s=0.05,
    )
    assert resultado.cancelado
    assert not resultado.expirou


def test_sondagem_periodica_permite_heartbeat() -> None:
    chamadas: list[float] = []
    executar(
        [PYTHON, "-c", "import time; time.sleep(0.6)"],
        timeout_s=30,
        ao_sondar=lambda: chamadas.append(time.monotonic()),
        intervalo_sondagem_s=0.1,
    )
    assert len(chamadas) >= 3


def test_matar_todos_encerra_subprocessos_em_andamento(tmp_path: Path) -> None:
    arquivo_pid = tmp_path / "neto.pid"
    grupos = GruposAtivos()
    trabalho = threading.Thread(
        target=executar,
        kwargs={
            "comando": [PYTHON, "-c", FILHO_COM_NETO, str(arquivo_pid)],
            "timeout_s": 600,
            "intervalo_sondagem_s": 0.1,
            "grupos": grupos,
        },
    )
    trabalho.start()
    pid_neto = int(_aguardar_arquivo(arquivo_pid))

    assert grupos.matar_todos() == 1
    trabalho.join(30)
    assert not trabalho.is_alive()
    assert _aguardar_morte(pid_neto)
    assert grupos.quantidade() == 0


@pytest.mark.skipif(
    os.name == "nt", reason="no Windows, netos de líder encerrado não são rastreáveis"
)
def test_neto_orfao_de_lider_encerrado_tambem_e_morto(tmp_path: Path) -> None:
    arquivo_pid = tmp_path / "neto.pid"
    lider_que_sai = """
import subprocess, sys
neto = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
open(sys.argv[1], "w").write(str(neto.pid))
"""
    resultado = executar([PYTHON, "-c", lider_que_sai, str(arquivo_pid)], timeout_s=30)
    assert resultado.codigo == 0
    assert _aguardar_morte(int(arquivo_pid.read_text()))
