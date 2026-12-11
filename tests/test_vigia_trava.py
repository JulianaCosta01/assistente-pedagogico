"""Verificação periódica da trava e da época pelo vigia (D-47)."""

import threading
import time
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from assistente_pedagogico.banco.epoca import eh_epoca_vencida
from assistente_pedagogico.banco.papeis import PAPEL_MIGRACAO
from assistente_pedagogico.operacao.batimentos import Batimentos
from assistente_pedagogico.operacao.inicializacao import CodigoSaida
from assistente_pedagogico.operacao.vigia import NOME_ARQUIVO_HEARTBEAT, Vigia
from assistente_pedagogico.tarefas.tipos import Fila, RegistroDeTipos, TipoTarefa
from assistente_pedagogico.tarefas.workers import ConjuntoDeWorkers
from suporte.bancos import criar_tabela_protegida
from suporte.cluster_postgres import ClusterPostgres
from suporte.instancias import InstanciaDeTeste

pytestmark = pytest.mark.integracao

Falhas = list[tuple[CodigoSaida, str, str | None]]


@pytest.fixture
def instancia(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> Iterator[InstanciaDeTeste]:
    i = InstanciaDeTeste(cluster_provisionado, banco_migrado, "A")
    i.iniciar()
    yield i
    i.encerrar()


def _vigia(
    i: InstanciaDeTeste, pasta: Path, falhas: Falhas, ao_perder: Callable[[], None]
) -> Vigia:
    return Vigia(
        i.motor,
        i.token,
        Batimentos(),
        pasta / NOME_ARQUIVO_HEARTBEAT,
        threading.Event(),
        lambda c, m, comp: falhas.append((c, m, comp)),
        0.05,
        trava=i.trava,
        intervalo_trava_s=0,
        ao_perder_trava=ao_perder,
    )


def _derrubar_trava(cluster: ClusterPostgres, i: InstanciaDeTeste) -> None:
    pid = i.trava.pid
    assert pid is not None
    with cluster.conectar() as c:
        c.execute("SELECT pg_terminate_backend(%s)", (pid,))


def test_trava_integra_nao_gera_falha(instancia: InstanciaDeTeste, tmp_path: Path) -> None:
    falhas: Falhas = []
    assert _vigia(instancia, tmp_path, falhas, lambda: None).verificar_uma_vez() is True
    assert falhas == []


def test_perda_da_trava_para_operacoes_antes_de_encerrar(
    instancia: InstanciaDeTeste, cluster_provisionado: ClusterPostgres, tmp_path: Path
) -> None:
    ordem: list[str] = []
    falhas: Falhas = []

    def encerrar(codigo: CodigoSaida, motivo: str, componente: str | None) -> None:
        ordem.append("encerrar")
        falhas.append((codigo, motivo, componente))

    vigia = Vigia(
        instancia.motor,
        instancia.token,
        Batimentos(),
        tmp_path / NOME_ARQUIVO_HEARTBEAT,
        threading.Event(),
        encerrar,
        0.05,
        trava=instancia.trava,
        intervalo_trava_s=0,
        ao_perder_trava=lambda: ordem.append("parar"),
    )
    _derrubar_trava(cluster_provisionado, instancia)
    assert vigia.verificar_uma_vez() is False
    assert ordem == ["parar", "encerrar"]
    assert falhas[0][0] is CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA
    assert falhas[0][2] == "verificador_trava"


def test_epoca_trocada_no_banco_e_detectada(
    instancia: InstanciaDeTeste,
    cluster_provisionado: ClusterPostgres,
    banco_migrado: str,
    tmp_path: Path,
) -> None:
    with cluster_provisionado.conectar(PAPEL_MIGRACAO, banco_migrado) as c:
        c.execute("SET ROLE app_dono")
        c.execute("UPDATE principal.controle_instancia SET epoca = epoca + 1")
    falhas: Falhas = []
    paradas: list[bool] = []
    assert (
        _vigia(instancia, tmp_path, falhas, lambda: paradas.append(True)).verificar_uma_vez()
        is False
    )
    assert paradas == [True]
    assert "época trocada" in falhas[0][1]


def test_verificacao_da_trava_respeita_o_intervalo(
    instancia: InstanciaDeTeste, cluster_provisionado: ClusterPostgres, tmp_path: Path
) -> None:
    agora = [0.0]
    falhas: Falhas = []
    vigia = Vigia(
        instancia.motor,
        instancia.token,
        Batimentos(relogio=lambda: agora[0]),
        tmp_path / NOME_ARQUIVO_HEARTBEAT,
        threading.Event(),
        lambda c, m, comp: falhas.append((c, m, comp)),
        0.05,
        relogio=lambda: agora[0],
        trava=instancia.trava,
        intervalo_trava_s=30,
    )
    assert vigia.verificar_uma_vez()  # primeira verificação
    _derrubar_trava(cluster_provisionado, instancia)
    agora[0] += 10
    assert vigia.verificar_uma_vez(), "antes do intervalo a trava não é verificada"
    agora[0] += 21
    assert vigia.verificar_uma_vez() is False
    assert falhas[0][0] is CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA


def _aguardar(condicao: Callable[[], bool], limite_s: float = 10.0) -> None:
    fim = time.monotonic() + limite_s
    while not condicao():
        if time.monotonic() > fim:
            raise AssertionError("condição não ocorreu no limite de tempo")
        time.sleep(0.02)


def test_janela_entre_a_perda_da_trava_e_a_troca_de_epoca(
    instancia: InstanciaDeTeste,
    cluster_provisionado: ClusterPostgres,
    banco_migrado: str,
    tmp_path: Path,
) -> None:
    """D-47: na janela, o banco ainda aceita a época antiga; a proteção é a parada
    imediata. Depois que a nova instância incrementa a época, o banco recusa tudo."""
    tabela = criar_tabela_protegida(cluster_provisionado, banco_migrado)
    executadas: list[int] = []
    registro = RegistroDeTipos()
    registro.registrar(TipoTarefa("ok", Fila.INTERATIVA, lambda t, _c: executadas.append(t.id)))
    conjunto = ConjuntoDeWorkers(
        registro,
        instancia.motor,
        instancia.token,
        Batimentos(),
        lambda _f, _e: None,
        dict.fromkeys(Fila, 0.02),
        timedelta(minutes=20),
    )
    conjunto.iniciar()
    falhas: Falhas = []
    vigia = _vigia(instancia, tmp_path, falhas, conjunto.solicitar_parada)

    # 1. A perde a trava e o vigia detecta: novas operações param na hora.
    _derrubar_trava(cluster_provisionado, instancia)
    assert vigia.verificar_uma_vez() is False
    assert conjunto.aguardar(5), "os workers de A devem parar"

    # 2. Janela: a época de A ainda é a atual; o banco ainda aceitaria escrita de A...
    with instancia.motor.begin() as c:
        c.execute(text(f"INSERT INTO {tabela} (valor) VALUES ('na janela')"))  # noqa: S608
    # ...mas A não reivindica mais nada: uma tarefa nova fica intocada.
    with cluster_provisionado.conectar(PAPEL_MIGRACAO, banco_migrado) as c:
        c.execute("SET ROLE app_dono")
        c.execute(
            "INSERT INTO principal.tarefa (tipo, chave_idempotencia) VALUES ('ok', 'na-janela')"
        )
    # Espera fixa intencional: provar que algo NÃO acontece exige dar tempo para
    # que pudesse acontecer (0,3 s = 15 intervalos dos workers).
    time.sleep(0.3)
    assert executadas == []

    # 3. B assume e incrementa a época: a partir daqui o banco recusa A.
    b = InstanciaDeTeste(cluster_provisionado, banco_migrado, "B")
    b.iniciar()
    try:
        with pytest.raises(DBAPIError) as erro, instancia.motor.begin() as c:
            c.execute(text(f"INSERT INTO {tabela} (valor) VALUES ('depois')"))  # noqa: S608
        assert eh_epoca_vencida(erro.value)
        with b.motor.connect() as c:
            estado = c.execute(
                text("SELECT estado FROM principal.tarefa WHERE chave_idempotencia = 'na-janela'")
            ).scalar_one()
        assert estado == "pronta"
    finally:
        b.encerrar()
    assert falhas[0][0] is CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA
