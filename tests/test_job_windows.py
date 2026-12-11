"""Job Objects do Windows (D-41).

O layout das estruturas é verificado em qualquer sistema de 64 bits, porque
usa tipos de tamanho fixo. As chamadas à API só rodam no Windows.
"""

import ctypes
import sys

import pytest

from assistente_pedagogico.operacao.job_windows import (
    CREATE_SUSPENDED,
    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    ContadoresDeEntradaESaida,
    InformacaoLimiteBasica,
    InformacaoLimiteEstendida,
)

SESSENTA_E_QUATRO_BITS = ctypes.sizeof(ctypes.c_void_p) == 8


def test_constantes_da_api() -> None:
    assert JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE == 0x2000
    assert JOB_OBJECT_EXTENDED_LIMIT_INFORMATION == 9
    assert CREATE_SUSPENDED == 0x4


@pytest.mark.skipif(not SESSENTA_E_QUATRO_BITS, reason="layout documentado para 64 bits")
def test_layout_igual_ao_do_windows_64_bits() -> None:
    """Tamanhos e deslocamentos de JOBOBJECT_EXTENDED_LIMIT_INFORMATION (x64)."""
    assert ctypes.sizeof(InformacaoLimiteBasica) == 64
    assert ctypes.sizeof(ContadoresDeEntradaESaida) == 48
    assert ctypes.sizeof(InformacaoLimiteEstendida) == 144
    assert InformacaoLimiteBasica.LimitFlags.offset == 16
    assert InformacaoLimiteBasica.ActiveProcessLimit.offset == 40
    assert InformacaoLimiteBasica.PriorityClass.offset == 56
    assert InformacaoLimiteEstendida.IoInfo.offset == 64
    assert InformacaoLimiteEstendida.ProcessMemoryLimit.offset == 112


@pytest.mark.skipif(sys.platform != "win32", reason="API do Windows")
def test_subprocesso_roda_dentro_de_um_job() -> None:  # pragma: no cover (só Windows)
    import subprocess

    from assistente_pedagogico.operacao import job_windows

    job = job_windows.JobDoWindows()  # type: ignore[attr-defined,unused-ignore]
    processo = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        creationflags=CREATE_SUSPENDED,
    )
    try:
        handle = int(getattr(processo, "_handle"))  # noqa: B009 (atributo do Windows)
        job.associar_e_retomar(handle)
        dentro = ctypes.c_int()
        kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined,unused-ignore]
        assert kernel32.IsProcessInJob(handle, None, ctypes.byref(dentro))
        assert dentro.value == 1
    finally:
        job.encerrar()
        job.fechar()
    assert processo.wait(10) is not None
