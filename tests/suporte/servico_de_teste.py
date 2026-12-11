"""Serviço real para os testes de processo: o runtime de produção com tipos de teste.

Roda como ``python -m suporte.servico_de_teste`` (com ``tests`` no
``PYTHONPATH``). A configuração vem das mesmas variáveis do serviço
(``AP_BANCO_*``, ``AP_RUNTIME_*``) e de algumas próprias dos testes:

* ``AP_TESTE_MARCAS``: pasta onde cada execução de tarefa deixa uma marca;
* ``AP_TESTE_FALHAR_RECUPERACAO=1``: acrescenta um procedimento que falha;
* ``AP_TESTE_INSTANCIA``: identificação da instância.

Tipos de tarefa (todos fictícios):

* ``cooperativa`` (fila geracao): bate heartbeat, respeita o pedido de parada
  e termina depois de ``parametros["s"]`` segundos;
* ``travada`` (fila pesada): para de bater heartbeat e não termina;
* ``rapida`` (fila interativa): termina na hora.
"""

import faulthandler
import logging
import os
import signal
import sys
import time
from pathlib import Path

from sqlalchemy import Connection

from assistente_pedagogico.configuracao import ConfiguracaoBanco, ConfiguracaoRuntime
from assistente_pedagogico.operacao import systemd
from assistente_pedagogico.operacao.recuperacao import (
    ProcedimentoDeRecuperacao,
    recuperacao_padrao,
)
from assistente_pedagogico.operacao.runtime import Runtime
from assistente_pedagogico.tarefas.repositorio import Tarefa
from assistente_pedagogico.tarefas.tipos import (
    ContextoExecucao,
    Fila,
    RegistroDeTipos,
    TipoTarefa,
)
from assistente_pedagogico.tarefas.workers import ExecucaoInterrompida


def _marcar(tarefa: Tarefa) -> None:
    pasta = Path(os.environ["AP_TESTE_MARCAS"])
    pasta.mkdir(parents=True, exist_ok=True)
    marca = pasta / f"{tarefa.tipo}-{tarefa.id}-{os.getpid()}"
    marca.write_text(str(tarefa.tentativas), encoding="utf-8")


def _cooperativa(tarefa: Tarefa, contexto: ContextoExecucao) -> None:
    _marcar(tarefa)
    fim = time.monotonic() + float(tarefa.parametros.get("s", 60))
    while time.monotonic() < fim:
        contexto.batimento()
        if contexto.cancelado.is_set():
            raise ExecucaoInterrompida
        time.sleep(0.05)


def _travada(tarefa: Tarefa, _contexto: ContextoExecucao) -> None:
    _marcar(tarefa)
    time.sleep(3600)


def _rapida(tarefa: Tarefa, _contexto: ContextoExecucao) -> None:
    _marcar(tarefa)


def registro_de_teste() -> RegistroDeTipos:
    registro = RegistroDeTipos()
    registro.registrar(TipoTarefa("cooperativa", Fila.GERACAO, _cooperativa))
    registro.registrar(TipoTarefa("travada", Fila.PESADA, _travada))
    registro.registrar(TipoTarefa("rapida", Fila.INTERATIVA, _rapida))
    return registro


def _falha_forcada(_c: Connection, _e: int, _r: RegistroDeTipos) -> None:
    raise RuntimeError("falha forçada pelo teste")


def main() -> None:
    if hasattr(signal, "SIGUSR1"):  # diagnóstico: pilhas de todas as threads
        faulthandler.register(signal.SIGUSR1, all_threads=True)
    recuperacao = recuperacao_padrao()
    if os.environ.get("AP_TESTE_FALHAR_RECUPERACAO") == "1":
        recuperacao.acrescentar(ProcedimentoDeRecuperacao("falha_forcada", _falha_forcada))
    try:
        banco = ConfiguracaoBanco()  # type: ignore[call-arg]
        config = ConfiguracaoRuntime()
    except Exception as erro:
        print(f"configuração inválida: {erro}", file=sys.stderr)
        os._exit(14)
    runtime = Runtime(
        banco,
        config,
        registro_de_teste(),
        recuperacao=recuperacao,
        instancia_id=os.environ.get("AP_TESTE_INSTANCIA"),
        notificar=systemd.notificar,
    )
    codigo = runtime.executar()
    logging.shutdown()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(codigo)


if __name__ == "__main__":
    main()
