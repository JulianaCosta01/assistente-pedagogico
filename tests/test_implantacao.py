"""Testes dos modelos de serviço (systemd e WinSW).

A unidade do systemd é conferida com ``systemd-analyze verify`` quando a
ferramenta existe. Os arquivos do Windows só podem ser conferidos quanto à
forma aqui: a execução real do WinSW e dos scripts PowerShell é pendência.
"""

import shutil
import subprocess
import xml.etree.ElementTree as ET
from configparser import ConfigParser
from pathlib import Path

import pytest

from assistente_pedagogico.operacao.inicializacao import CodigoSaida

RAIZ = Path(__file__).resolve().parents[1]
UNIDADE = RAIZ / "implantacao" / "systemd" / "assistente.service"
WINSW = RAIZ / "implantacao" / "windows" / "assistente.xml"
SCRIPTS = [RAIZ / "implantacao" / "windows" / nome for nome in ("instalar.ps1", "vigia-tarefa.ps1")]


def _unidade() -> ConfigParser:
    leitor = ConfigParser(strict=True, interpolation=None)
    leitor.optionxform = str  # type: ignore[assignment,method-assign]
    leitor.read(UNIDADE, encoding="utf-8")
    return leitor


def test_unidade_usa_notify_watchdog_e_codigos_que_nao_reiniciam() -> None:
    servico = _unidade()["Service"]
    assert servico["Type"] == "notify"
    assert servico["Restart"] == "on-failure"
    assert servico["ExecStart"].endswith("assistente executar")
    assert int(servico["WatchdogSec"]) > 0
    sem_reinicio = {int(c) for c in servico["RestartPreventExitStatus"].split()}
    assert sem_reinicio == {
        CodigoSaida.OUTRA_INSTANCIA,
        CodigoSaida.SCHEMA_INCOMPATIVEL,
        CodigoSaida.AMBIENTE_LOCAL_INVALIDO,
    }
    # a partida precisa caber a espera máxima pelo banco (300 s por padrão)
    assert int(servico["TimeoutStartSec"]) > 300


@pytest.mark.skipif(shutil.which("systemd-analyze") is None, reason="sem systemd-analyze")
def test_unidade_passa_no_systemd_analyze(tmp_path: Path) -> None:
    texto = UNIDADE.read_text(encoding="utf-8")
    verdadeiro = shutil.which("true")
    assert verdadeiro is not None
    # Os caminhos de produção não existem nesta máquina: troca só o executável
    # e torna o EnvironmentFile opcional; o restante é conferido como está.
    texto = texto.replace("/opt/assistente/.venv/bin/assistente", verdadeiro)
    texto = texto.replace("EnvironmentFile=/", "EnvironmentFile=-/")
    copia = tmp_path / "assistente.service"
    copia.write_text(texto, encoding="utf-8")
    resultado = subprocess.run(  # noqa: S603
        [shutil.which("systemd-analyze") or "", "verify", "--man=no", str(copia)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert resultado.returncode == 0, resultado.stderr
    assert "assistente.service" not in resultado.stderr, resultado.stderr


def test_xml_do_winsw() -> None:
    raiz = ET.parse(WINSW).getroot()  # noqa: S314 (arquivo do próprio repositório)
    assert raiz.tag == "service"
    assert raiz.findtext("arguments") == "executar"
    atrasos = [f.get("delay") for f in raiz.findall("onfailure")]
    assert atrasos == ["10 sec", "1 min", "5 min"]
    assert all(f.get("action") == "restart" for f in raiz.findall("onfailure"))
    texto = WINSW.read_text(encoding="utf-8").lower()
    assert "senha" not in texto.split("-->", 1)[1]  # nada de credencial no XML


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_scripts_powershell_existem_e_sao_estritos(script: Path) -> None:
    texto = script.read_text(encoding="utf-8")
    assert "Set-StrictMode -Version Latest" in texto
    assert "$ErrorActionPreference = 'Stop'" in texto
    assert "NÃO VALIDADO EM WINDOWS REAL" in texto
