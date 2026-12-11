"""Testes dos sinais de desligamento (D-51)."""

import signal
import sys
import threading

import pytest

from assistente_pedagogico.operacao import sinais


def test_sinais_por_plataforma() -> None:
    esperados = (
        [signal.SIGINT, signal.SIGBREAK]  # type: ignore[attr-defined,unused-ignore]
        if sys.platform == "win32"
        else [signal.SIGTERM, signal.SIGINT]
    )
    assert sinais.sinais_de_desligamento() == esperados


@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM real só no POSIX")
@pytest.mark.parametrize("sinal", [signal.SIGTERM, signal.SIGINT])
def test_sinal_real_chama_o_desligamento(sinal: signal.Signals) -> None:
    recebidos: list[signal.Signals] = []
    restaurar = sinais.instalar(recebidos.append)
    try:
        signal.raise_signal(sinal)
    finally:
        restaurar()
    assert recebidos == [sinal]


def test_restaurar_devolve_os_tratadores_anteriores() -> None:
    antes = {s: signal.getsignal(s) for s in sinais.sinais_de_desligamento()}
    restaurar = sinais.instalar(lambda _s: None)
    restaurar()
    assert {s: signal.getsignal(s) for s in sinais.sinais_de_desligamento()} == antes


def test_instalar_fora_da_thread_principal_e_recusado() -> None:
    erros: list[BaseException] = []

    def tentar() -> None:
        try:
            sinais.instalar(lambda _s: None)
        except ValueError as erro:
            erros.append(erro)

    t = threading.Thread(target=tentar)
    t.start()
    t.join()
    assert len(erros) == 1
