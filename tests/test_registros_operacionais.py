"""Testes de heartbeat, incidente e alerta."""

import json
import logging
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from assistente_pedagogico.banco.papeis import PAPEL_MIGRACAO
from assistente_pedagogico.operacao.logs import LOGGER_RAIZ, configurar_logs
from assistente_pedagogico.operacao.registros import (
    Gravidade,
    registrar_alerta,
    registrar_heartbeat,
    registrar_incidente,
)
from suporte.cluster_postgres import ClusterPostgres
from suporte.instancias import InstanciaDeTeste

pytestmark = pytest.mark.integracao


@pytest.fixture
def instancia(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> Iterator[InstanciaDeTeste]:
    i = InstanciaDeTeste(cluster_provisionado, banco_migrado, "a")
    i.iniciar()
    yield i
    i.encerrar()


def _eventos_do_log(arquivo: Path) -> list[dict[str, object]]:
    for manipulador in logging.getLogger(LOGGER_RAIZ).handlers:
        manipulador.flush()
    return [json.loads(linha) for linha in arquivo.read_text(encoding="utf-8").splitlines()]


def test_heartbeat_atualiza_o_mesmo_componente(instancia: InstanciaDeTeste) -> None:
    with instancia.motor.begin() as c:
        registrar_heartbeat(c, "agendador", instancia.token, {"ciclo": 1})
    with instancia.motor.begin() as c:
        registrar_heartbeat(c, "agendador", instancia.token, {"ciclo": 2})
    with instancia.motor.connect() as c:
        linhas = c.execute(
            text("SELECT componente, detalhe FROM principal.heartbeat_componente")
        ).all()
    assert [tuple(linha) for linha in linhas] == [("agendador", {"ciclo": 2})]


def test_incidente_gravado_no_banco(instancia: InstanciaDeTeste) -> None:
    gravou = registrar_incidente(
        instancia.motor, "travamento", "geracao", instancia.token, {"tarefa_id": 3}
    )
    assert gravou is True
    with instancia.motor.connect() as c:
        tipo = c.execute(text("SELECT tipo FROM principal.incidente")).scalar_one()
    assert tipo == "travamento"


def test_incidente_com_epoca_vencida_vai_para_o_log(
    instancia: InstanciaDeTeste,
    cluster_provisionado: ClusterPostgres,
    banco_migrado: str,
    tmp_path: Path,
) -> None:
    arquivo = configurar_logs(tmp_path)
    instancia.trava.liberar()
    nova = InstanciaDeTeste(cluster_provisionado, banco_migrado, "b")
    nova.iniciar()
    try:
        gravou = registrar_incidente(
            instancia.motor, "perda_da_trava", "vigia", instancia.token, {"x": 1}
        )
    finally:
        nova.encerrar()

    assert gravou is False
    [evento] = [
        e for e in _eventos_do_log(arquivo) if e["event"] == "incidente_registrado_so_no_log"
    ]
    assert evento["tipo"] == "perda_da_trava"
    assert evento["motivo"] == "epoca_vencida"


def test_incidente_com_banco_inacessivel_respeita_o_timeout(tmp_path: Path) -> None:
    arquivo = configurar_logs(tmp_path)
    motor = create_engine(
        "postgresql+psycopg://ninguem@127.0.0.1:1/nada", connect_args={"connect_timeout": 1}
    )
    gravou = registrar_incidente(motor, "teste", None, None, timeout_s=3)

    assert gravou is False
    assert any(e["event"] == "incidente_registrado_so_no_log" for e in _eventos_do_log(arquivo))


def test_alerta_repetido_na_janela_e_deduplicado(instancia: InstanciaDeTeste) -> None:
    janela = timedelta(hours=1)
    with instancia.motor.begin() as c:
        assert registrar_alerta(c, "backup_atrasado", Gravidade.CRITICO, "Backup atrasado", janela)
        assert not registrar_alerta(
            c, "backup_atrasado", Gravidade.CRITICO, "Backup atrasado", janela
        )
        assert registrar_alerta(c, "disco_cheio", Gravidade.AVISO, "Disco quase cheio", janela)
    with instancia.motor.connect() as c:
        linhas = c.execute(
            text("SELECT chave, ocorrencias FROM principal.alerta ORDER BY chave")
        ).all()
    assert [tuple(linha) for linha in linhas] == [("backup_atrasado", 2), ("disco_cheio", 1)]


def test_alerta_fora_da_janela_e_novo(
    instancia: InstanciaDeTeste, cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    janela = timedelta(minutes=30)
    with instancia.motor.begin() as c:
        registrar_alerta(c, "backup_atrasado", Gravidade.CRITICO, "Backup atrasado", janela)
    with cluster_provisionado.conectar(PAPEL_MIGRACAO, banco_migrado) as c:
        c.execute("SET ROLE app_dono")
        c.execute("UPDATE principal.alerta SET ultima_em = now() - interval '31 minutes'")
    with instancia.motor.begin() as c:
        assert registrar_alerta(c, "backup_atrasado", Gravidade.CRITICO, "Backup atrasado", janela)
    with instancia.motor.connect() as c:
        assert c.execute(text("SELECT count(*) FROM principal.alerta")).scalar() == 2
