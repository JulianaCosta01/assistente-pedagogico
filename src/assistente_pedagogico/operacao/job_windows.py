"""Job Objects do Windows para encerrar toda a árvore de um subprocesso (D-41).

O subprocesso é criado suspenso, associado a um Job com
``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`` e só então retomado. Todo descendente
herda o Job. ``TerminateJobObject`` mata todos os membros, inclusive netos de um
processo-pai que já terminou, o que ``taskkill /T`` não garante.

As estruturas usam tipos de tamanho fixo (DWORD = 32 bits), para que o layout
seja o mesmo do Windows de 64 bits e possa ser verificado em qualquer sistema.
As chamadas à API só existem no Windows.
"""

import sys
from ctypes import Structure, c_int64, c_size_t, c_uint32, c_uint64

JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9  # JOBOBJECTINFOCLASS
CREATE_SUSPENDED = 0x00000004
CREATE_NEW_PROCESS_GROUP = 0x00000200


class InformacaoLimiteBasica(Structure):
    """JOBOBJECT_BASIC_LIMIT_INFORMATION."""

    _fields_ = (
        ("PerProcessUserTimeLimit", c_int64),
        ("PerJobUserTimeLimit", c_int64),
        ("LimitFlags", c_uint32),
        ("MinimumWorkingSetSize", c_size_t),
        ("MaximumWorkingSetSize", c_size_t),
        ("ActiveProcessLimit", c_uint32),
        ("Affinity", c_size_t),
        ("PriorityClass", c_uint32),
        ("SchedulingClass", c_uint32),
    )


class ContadoresDeEntradaESaida(Structure):
    """IO_COUNTERS."""

    _fields_ = (
        ("ReadOperationCount", c_uint64),
        ("WriteOperationCount", c_uint64),
        ("OtherOperationCount", c_uint64),
        ("ReadTransferCount", c_uint64),
        ("WriteTransferCount", c_uint64),
        ("OtherTransferCount", c_uint64),
    )


class InformacaoLimiteEstendida(Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION."""

    _fields_ = (
        ("BasicLimitInformation", InformacaoLimiteBasica),
        ("IoInfo", ContadoresDeEntradaESaida),
        ("ProcessMemoryLimit", c_size_t),
        ("JobMemoryLimit", c_size_t),
        ("PeakProcessMemoryUsed", c_size_t),
        ("PeakJobMemoryUsed", c_size_t),
    )


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")

    _kernel32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.SetInformationJobObject.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    )
    _kernel32.SetInformationJobObject.restype = wintypes.BOOL
    _kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _kernel32.TerminateJobObject.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _ntdll.NtResumeProcess.argtypes = (wintypes.HANDLE,)
    _ntdll.NtResumeProcess.restype = ctypes.c_long

    def _erro(funcao: str) -> OSError:
        codigo = ctypes.get_last_error()
        return OSError(codigo, f"{funcao} falhou (código {codigo})")

    class JobDoWindows:
        """Job que mata todos os processos membros ao ser encerrado ou fechado."""

        def __init__(self) -> None:
            handle = _kernel32.CreateJobObjectW(None, None)
            if not handle:
                raise _erro("CreateJobObjectW")
            self._handle: int | None = handle
            info = InformacaoLimiteEstendida()
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not _kernel32.SetInformationJobObject(
                handle,
                JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                ctypes.byref(info),
                ctypes.sizeof(info),
            ):
                erro = _erro("SetInformationJobObject")
                self.fechar()
                raise erro

        def associar_e_retomar(self, handle_processo: int) -> None:
            """Coloca o processo (criado suspenso) no Job e só então o retoma."""
            if not _kernel32.AssignProcessToJobObject(self._handle, handle_processo):
                raise _erro("AssignProcessToJobObject")
            status = _ntdll.NtResumeProcess(handle_processo)
            if status != 0:
                raise OSError(status, f"NtResumeProcess falhou (status {status:#x})")

        def encerrar(self) -> None:
            """Mata todos os membros do Job. Sem efeito se já estiver vazio."""
            if self._handle is not None:
                _kernel32.TerminateJobObject(self._handle, 1)

        def fechar(self) -> None:
            if self._handle is not None:
                _kernel32.CloseHandle(self._handle)
                self._handle = None
