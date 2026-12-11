"""Comando ``assistente`` (D-49): ``executar``, ``status`` e ``verificar``.

* ``executar``: roda o serviço em primeiro plano e sai com o código da D-34/D-42.
* ``status``: imprime em JSON os indicadores de saúde lidos do banco.
* ``verificar``: confere, sem alterar nada, banco, versão do schema, trava,
  pasta de dados e arquivo do vigia. Sai com 0 se tudo estiver certo e 1 se não.

``status`` e ``verificar`` só leem: podem rodar com o serviço ligado.
"""

import argparse
import json
import logging
import os
import shutil
import sys
import time
from collections.abc import Sequence
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError, OperationalError

from assistente_pedagogico.banco.epoca import CHAVE_TRAVA
from assistente_pedagogico.banco.versao import comparar_versao
from assistente_pedagogico.configuracao import ConfiguracaoBanco, ConfiguracaoRuntime
from assistente_pedagogico.operacao.inicializacao import CodigoSaida
from assistente_pedagogico.operacao.runtime import Notificar, Runtime
from assistente_pedagogico.operacao.saude import coletar_saude
from assistente_pedagogico.operacao.vigia import NOME_ARQUIVO_HEARTBEAT
from assistente_pedagogico.tarefas.catalogo import registro_de_producao

_TRAVA_DETIDA_POR_ALGUEM = """
SELECT EXISTS (
    SELECT 1 FROM pg_locks
     WHERE locktype = 'advisory'
       AND database = (SELECT oid FROM pg_database WHERE datname = current_database())
       AND classid = :classe AND objid = :objeto AND objsubid = 2
       AND granted
)
"""


def _carregar() -> tuple[ConfiguracaoBanco, ConfiguracaoRuntime]:
    return ConfiguracaoBanco(), ConfiguracaoRuntime()  # type: ignore[call-arg]


def _motor_de_leitura(banco: ConfiguracaoBanco) -> Engine:
    """Motor sem época declarada: só para leitura."""
    return create_engine(banco.url(), pool_size=1, connect_args={"connect_timeout": 5})


def _imprimir(dados: dict[str, Any]) -> None:
    print(json.dumps(dados, ensure_ascii=False, indent=2))


def _notificador_padrao() -> Notificar:
    from assistente_pedagogico.operacao import systemd

    return systemd.notificar


def comando_executar(notificar: Notificar | None = None) -> int:
    try:
        banco, config = _carregar()
    except ValidationError as erro:
        print(f"configuração inválida:\n{erro}", file=sys.stderr)
        return int(CodigoSaida.AMBIENTE_LOCAL_INVALIDO)
    runtime = Runtime(
        banco,
        config,
        registro_de_producao(),
        notificar=notificar if notificar is not None else _notificador_padrao(),
    )
    return runtime.executar()


def comando_status() -> int:
    try:
        banco, _config = _carregar()
    except ValidationError as erro:
        print(f"configuração inválida:\n{erro}", file=sys.stderr)
        return int(CodigoSaida.AMBIENTE_LOCAL_INVALIDO)
    motor = _motor_de_leitura(banco)
    try:
        with motor.connect() as conexao:
            comparacao = comparar_versao(conexao)
            if not comparacao.compativel:
                _imprimir(
                    {"schema": {"esperada": comparacao.esperada, "no_banco": comparacao.no_banco}}
                )
                return int(CodigoSaida.SCHEMA_INCOMPATIVEL)
            _imprimir(coletar_saude(conexao, registro_de_producao()))
            return 0
    except OperationalError as erro:
        print(f"banco indisponível: {type(erro.orig).__name__}", file=sys.stderr)
        return int(CodigoSaida.BANCO_INDISPONIVEL)
    finally:
        motor.dispose()


def _verificar_banco(banco: ConfiguracaoBanco) -> dict[str, Any]:
    motor = _motor_de_leitura(banco)
    try:
        with motor.connect() as conexao:
            comparacao = comparar_versao(conexao)
            resultado: dict[str, Any] = {
                "banco": {"ok": True},
                "schema": {
                    "ok": comparacao.compativel,
                    "esperada": comparacao.esperada,
                    "no_banco": comparacao.no_banco,
                },
            }
            if comparacao.compativel:
                detida = conexao.execute(
                    text(_TRAVA_DETIDA_POR_ALGUEM),
                    {"classe": CHAVE_TRAVA[0], "objeto": CHAVE_TRAVA[1]},
                ).scalar_one()
                epoca = conexao.execute(
                    text("SELECT epoca FROM principal.controle_instancia")
                ).scalar_one()
                resultado["trava"] = {"ok": True, "detida": bool(detida), "epoca": int(epoca)}
            return resultado
    except (OperationalError, DBAPIError) as erro:
        return {"banco": {"ok": False, "erro": type(erro.orig).__name__}}
    finally:
        motor.dispose()


def _verificar_pasta(config: ConfiguracaoRuntime) -> dict[str, Any]:
    pasta = config.pasta_dados
    if not pasta.is_dir():
        return {"pasta": {"ok": False, "caminho": str(pasta), "erro": "não existe"}}
    gravavel = os.access(pasta, os.W_OK)
    livre_mb = shutil.disk_usage(pasta).free // (1024 * 1024)
    resultado: dict[str, Any] = {
        "pasta": {
            "ok": gravavel and livre_mb >= config.espaco_minimo_mb,
            "caminho": str(pasta),
            "gravavel": gravavel,
            "livre_mb": livre_mb,
            "minimo_mb": config.espaco_minimo_mb,
        }
    }
    arquivo = pasta / NOME_ARQUIVO_HEARTBEAT
    if arquivo.exists():
        resultado["arquivo_vigia"] = {
            "existe": True,
            "idade_s": round(time.time() - arquivo.stat().st_mtime, 1),
        }
    else:
        resultado["arquivo_vigia"] = {"existe": False}
    return resultado


def comando_verificar() -> int:
    try:
        banco, config = _carregar()
    except ValidationError as erro:
        _imprimir({"ok": False, "configuracao": {"ok": False, "erro": str(erro)}})
        return 1
    resultado: dict[str, Any] = {"configuracao": {"ok": True}}
    resultado |= _verificar_banco(banco)
    resultado |= _verificar_pasta(config)
    ok = all(bloco.get("ok", True) for bloco in resultado.values() if isinstance(bloco, dict))
    _imprimir({"ok": ok, **resultado})
    return 0 if ok else 1


def montar_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="assistente", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="comando", required=True)
    sub.add_parser("executar", help="roda o serviço em primeiro plano")
    sub.add_parser("status", help="mostra os indicadores de saúde em JSON")
    sub.add_parser("verificar", help="confere o ambiente sem alterar nada")
    return parser


def principal(argumentos: Sequence[str] | None = None) -> int:
    opcoes = montar_parser().parse_args(argumentos)
    if opcoes.comando == "executar":
        return comando_executar()
    if opcoes.comando == "status":
        return comando_status()
    return comando_verificar()


def main() -> None:
    codigo = principal()
    if sys.argv[1:2] == ["executar"]:
        # Threads de componentes travados não podem segurar a saída do processo:
        # descarrega os logs e sai com o código, sem esperar a finalização.
        logging.shutdown()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(codigo)
    sys.exit(codigo)


if __name__ == "__main__":
    main()
