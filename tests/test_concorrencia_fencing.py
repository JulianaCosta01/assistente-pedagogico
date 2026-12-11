"""Testes de concorrência do fencing (D-22: T1, T2 e a parte de T5 da etapa 1, D-27).

T3 (escrita sem época declarada) está em test_fencing.py.
A intercalação é forçada por eventos entre threads, sem pausas por tempo; a
única espera é por uma condição observável no banco (sessão bloqueada em lock).
"""

import random
import threading
import time
from collections.abc import Callable, Iterator
from functools import partial

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from assistente_pedagogico.banco.epoca import eh_epoca_vencida
from assistente_pedagogico.tarefas import repositorio
from suporte.bancos import criar_tabela_protegida
from suporte.cluster_postgres import ClusterPostgres
from suporte.instancias import InstanciaDeTeste

pytestmark = pytest.mark.integracao

NovaInstancia = Callable[[str], InstanciaDeTeste]
GRAVAR_RESULTADO = text("INSERT INTO principal.registro_teste (valor) VALUES (:valor)")


@pytest.fixture
def nova_instancia(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> Iterator[NovaInstancia]:
    criar_tabela_protegida(cluster_provisionado, banco_migrado)
    criadas: list[InstanciaDeTeste] = []

    def criar(nome: str) -> InstanciaDeTeste:
        instancia = InstanciaDeTeste(cluster_provisionado, banco_migrado, nome)
        criadas.append(instancia)
        return instancia

    yield criar
    for instancia in criadas:
        instancia.encerrar()


def _derrubar_trava(cluster: ClusterPostgres, instancia: InstanciaDeTeste) -> None:
    pid = instancia.trava.pid
    assert pid is not None
    with cluster.conectar() as c:
        c.execute("SELECT pg_terminate_backend(%s)", (pid,))


RECUSADA = "recusada pelo fencing"
SEM_EFEITO = "sem efeito"
GRAVOU = "gravou"


def _tentar(acao: Callable[[], bool | None]) -> str:
    """Desfecho de uma tentativa de escrita da instância antiga.

    ``acao`` devolve False quando a operação não afetou nenhuma linha (ex.:
    concluir uma tarefa que já mudou de dono): sem linha, o trigger nem dispara,
    e nada foi gravado. Qualquer outro sucesso é uma gravação.
    """
    try:
        resultado = acao()
    except DBAPIError as erro:
        if eh_epoca_vencida(erro):
            return RECUSADA
        raise
    return SEM_EFEITO if resultado is False else GRAVOU


def _aguardar(condicao: Callable[[], bool], limite_s: float = 10.0) -> None:
    """Espera uma condição observável (não uma duração fixa)."""
    fim = time.monotonic() + limite_s
    while not condicao():
        if time.monotonic() > fim:
            raise AssertionError("condição não ocorreu no limite de tempo")
        time.sleep(0.01)


# --------------------------------------------------------------------------
# T1
# --------------------------------------------------------------------------


def test_t1_instancia_antiga_nao_grava_apos_perder_a_trava(
    nova_instancia: NovaInstancia, cluster_provisionado: ClusterPostgres
) -> None:
    a = nova_instancia("A")
    a.iniciar()
    with a.motor.begin() as c:
        repositorio.criar(c, "teste", "t1")
        repositorio.criar(c, "teste", "t1-extra")
    a_reivindicou = threading.Event()
    liberar_a = threading.Event()
    desfechos_de_a: dict[str, str] = {}

    def executar_a() -> None:
        with a.motor.begin() as c:
            tarefa = repositorio.reivindicar(c, a.token, lease=_UMA_HORA)
        assert tarefa is not None
        a_reivindicou.set()
        liberar_a.wait()  # barreira: A "dorme" enquanto B assume

        def concluir() -> bool:
            with a.motor.begin() as c:
                return repositorio.concluir(c, tarefa.id, a.token)

        def gravar() -> None:
            with a.motor.begin() as c:
                c.execute(GRAVAR_RESULTADO, {"valor": "resultado de A"})

        def reivindicar_outra() -> bool:
            with a.motor.begin() as c:
                return repositorio.reivindicar(c, a.token) is not None

        desfechos_de_a["concluir"] = _tentar(concluir)
        desfechos_de_a["gravar"] = _tentar(gravar)
        desfechos_de_a["reivindicar"] = _tentar(reivindicar_outra)

    thread_a = threading.Thread(target=executar_a)
    thread_a.start()
    assert a_reivindicou.wait(10)

    _derrubar_trava(cluster_provisionado, a)
    b = nova_instancia("B")
    b.iniciar()
    assert b.token == a.token + 1
    with b.motor.begin() as c:
        tarefa_b = repositorio.reivindicar(c, b.token, tipos=["teste"])
        assert tarefa_b is not None
        c.execute(GRAVAR_RESULTADO, {"valor": "resultado de B"})
        assert repositorio.concluir(c, tarefa_b.id, b.token)

    liberar_a.set()
    thread_a.join(10)
    assert not thread_a.is_alive()

    # Gravar e reivindicar tocam linhas: o fencing tem de recusar.
    assert desfechos_de_a["gravar"] == RECUSADA
    assert desfechos_de_a["reivindicar"] == RECUSADA
    # A tarefa já mudou de dono: concluir não encontra linha e não grava nada.
    assert desfechos_de_a["concluir"] in (RECUSADA, SEM_EFEITO)
    assert a.trava.verificar() is False, "A deveria detectar a perda da trava"
    with b.motor.connect() as c:
        resultados = c.execute(text("SELECT valor FROM principal.registro_teste")).scalars()
        assert list(resultados) == ["resultado de B"]
        dono = c.execute(
            text("SELECT estado, epoca_dono FROM principal.tarefa WHERE id = :id"),
            {"id": tarefa_b.id},
        ).one()
    assert tuple(dono) == ("concluida", b.token)


_UMA_HORA = __import__("datetime").timedelta(hours=1)


# --------------------------------------------------------------------------
# T2
# --------------------------------------------------------------------------


def test_t2_troca_de_epoca_espera_transacao_antiga_em_voo(
    nova_instancia: NovaInstancia, cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> None:
    a = nova_instancia("A")
    a.iniciar()
    b = nova_instancia("B")
    ordem: list[str] = []

    conexao_a = a.motor.connect()
    transacao_a = conexao_a.begin()
    conexao_a.execute(GRAVAR_RESULTADO, {"valor": "em voo"})  # segura FOR SHARE da época

    _derrubar_trava(cluster_provisionado, a)  # A perde a trava com a transação aberta

    def executar_b() -> None:
        b.iniciar()  # adquire a trava e tenta incrementar a época
        ordem.append("B assumiu")
        with b.motor.connect() as c:
            vistos = c.execute(text("SELECT valor FROM principal.registro_teste")).scalars()
            ordem.append(f"B viu {list(vistos)}")

    thread_b = threading.Thread(target=executar_b)
    thread_b.start()

    def b_bloqueado() -> bool:
        with cluster_provisionado.conectar(banco=banco_migrado) as c:
            linha = c.execute(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE application_name = 'assistente-trava' AND wait_event_type = 'Lock'"
            ).fetchone()
        return linha is not None and linha[0] == 1

    _aguardar(b_bloqueado)
    ordem.append("A commit")
    transacao_a.commit()
    conexao_a.close()

    thread_b.join(10)
    assert not thread_b.is_alive()
    assert ordem == ["A commit", "B assumiu", "B viu ['em voo']"]
    assert b.token == a.token + 1


# --------------------------------------------------------------------------
# T5 (parte da etapa 1: invariantes de tarefas)
# --------------------------------------------------------------------------

REPETICOES_T5 = 200
SEMENTE_T5 = 20261211


def test_t5_invariantes_de_tarefas_com_perdas_aleatorias(
    nova_instancia: NovaInstancia, cluster_provisionado: ClusterPostgres
) -> None:
    sorteio = random.Random(SEMENTE_T5)  # noqa: S311 (reprodutibilidade, não segurança)
    atual = nova_instancia("inicial")
    atual.iniciar()
    escritas_vencidas_aceitas = 0
    conclusoes: dict[int, list[int]] = {}

    for i in range(REPETICOES_T5):
        with atual.motor.begin() as c:
            repositorio.criar(c, "t5", f"t5-{i}")
            tarefa = repositorio.reivindicar(c, atual.token, tipos=["t5"])
        assert tarefa is not None
        ponto_de_perda = sorteio.choice(["antes_do_resultado", "antes_de_concluir", "nenhum"])

        def gravar(instancia: InstanciaDeTeste, tarefa_id: int) -> None:
            with instancia.motor.begin() as c:
                c.execute(GRAVAR_RESULTADO, {"valor": f"{tarefa_id}:{instancia.token}"})

        def concluir(instancia: InstanciaDeTeste, tarefa_id: int) -> bool:
            with instancia.motor.begin() as c:
                concluiu = repositorio.concluir(c, tarefa_id, instancia.token)
            if concluiu:
                conclusoes.setdefault(tarefa_id, []).append(instancia.token)
            return concluiu

        if ponto_de_perda == "nenhum":
            gravar(atual, tarefa.id)
            concluir(atual, tarefa.id)
            continue

        if ponto_de_perda == "antes_de_concluir":
            gravar(atual, tarefa.id)

        antiga = atual
        _derrubar_trava(cluster_provisionado, antiga)
        atual = nova_instancia(f"i{i}")
        atual.iniciar()
        with atual.motor.begin() as c:
            retomada = repositorio.reivindicar(c, atual.token, tipos=["t5"])
        assert retomada is not None
        assert retomada.id == tarefa.id
        gravar(atual, tarefa.id)
        concluir(atual, tarefa.id)

        desfecho_gravar = _tentar(partial(gravar, antiga, tarefa.id))
        desfecho_concluir = _tentar(partial(concluir, antiga, tarefa.id))
        if desfecho_gravar != RECUSADA or desfecho_concluir == GRAVOU:
            escritas_vencidas_aceitas += 1
        antiga.encerrar()

    assert escritas_vencidas_aceitas == 0
    assert all(len(donos) == 1 for donos in conclusoes.values()), "tarefa concluída duas vezes"
    with atual.motor.connect() as c:
        estados = c.execute(
            text("SELECT estado, count(*) FROM principal.tarefa GROUP BY estado")
        ).all()
    assert [tuple(e) for e in estados] == [("concluida", REPETICOES_T5)]
    assert len(conclusoes) == REPETICOES_T5
