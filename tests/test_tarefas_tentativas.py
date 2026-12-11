"""Testes de tentativas, desligamento gracioso e quarentena (D-30, D-35)."""

from collections.abc import Callable, Iterator
from datetime import timedelta

import pytest
from sqlalchemy import text

from assistente_pedagogico.banco.papeis import PAPEL_MIGRACAO
from assistente_pedagogico.tarefas import repositorio
from suporte.cluster_postgres import ClusterPostgres
from suporte.instancias import InstanciaDeTeste

pytestmark = pytest.mark.integracao

ESPERAS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15))
MAX_EXECUCOES = 4

NovaInstancia = Callable[[str], InstanciaDeTeste]


@pytest.fixture
def nova_instancia(
    cluster_provisionado: ClusterPostgres, banco_migrado: str
) -> Iterator[NovaInstancia]:
    criadas: list[InstanciaDeTeste] = []

    def criar(nome: str) -> InstanciaDeTeste:
        instancia = InstanciaDeTeste(cluster_provisionado, banco_migrado, nome)
        instancia.iniciar()
        criadas.append(instancia)
        return instancia

    yield criar
    for instancia in criadas:
        instancia.encerrar()


@pytest.fixture
def antecipar(cluster_provisionado: ClusterPostgres, banco_migrado: str) -> Callable[[], None]:
    """Torna vencidas as esperas (simula a passagem do tempo)."""

    def executar() -> None:
        with cluster_provisionado.conectar(PAPEL_MIGRACAO, banco_migrado) as c:
            c.execute("SET ROLE app_dono")
            c.execute("UPDATE principal.tarefa SET agendada_para = now() - interval '1 second'")

    return executar


def _situacao(i: InstanciaDeTeste, tarefa_id: int) -> dict[str, object]:
    with i.motor.connect() as c:
        linha = c.execute(
            text(
                "SELECT estado, tentativas, travamentos, epoca_dono, erro, "
                "       round(extract(epoch FROM agendada_para - now())) AS espera_s "
                "  FROM principal.tarefa WHERE id = :id"
            ),
            {"id": tarefa_id},
        ).one()
    return dict(linha._mapping)


def _criar_e_reivindicar(i: InstanciaDeTeste, chave: str = "t1", tipo: str = "teste") -> int:
    with i.motor.begin() as c:
        repositorio.criar(c, tipo, chave)
        tarefa = repositorio.reivindicar(c, i.token, tipos=[tipo])
    assert tarefa is not None
    return tarefa.id


def _falhar(i: InstanciaDeTeste, tarefa_id: int) -> str | None:
    with i.motor.begin() as c:
        return repositorio.falhar(c, tarefa_id, i.token, "Erro x", ESPERAS, MAX_EXECUCOES)


def test_quatro_execucoes_com_esperas_de_1_5_e_15_minutos(
    nova_instancia: NovaInstancia, antecipar: Callable[[], None]
) -> None:
    i = nova_instancia("a")
    tarefa_id = _criar_e_reivindicar(i)

    esperas_observadas = []
    for execucao in range(1, MAX_EXECUCOES):
        assert _falhar(i, tarefa_id) == "pronta"
        situacao = _situacao(i, tarefa_id)
        assert situacao["tentativas"] == execucao
        esperas_observadas.append(situacao["espera_s"])
        antecipar()
        with i.motor.begin() as c:
            assert repositorio.reivindicar(c, i.token) is not None

    assert esperas_observadas == [60, 300, 900]
    assert _falhar(i, tarefa_id) == "falhou"
    assert _situacao(i, tarefa_id)["tentativas"] == MAX_EXECUCOES


def test_falhar_tarefa_de_outra_epoca_nao_altera_nada(nova_instancia: NovaInstancia) -> None:
    i = nova_instancia("a")
    tarefa_id = _criar_e_reivindicar(i)
    with i.motor.begin() as c:
        resultado = repositorio.falhar(c, tarefa_id, i.token + 99, "x", ESPERAS, MAX_EXECUCOES)
    assert resultado is None
    assert _situacao(i, tarefa_id)["estado"] == "executando"


def test_erro_e_truncado(nova_instancia: NovaInstancia) -> None:
    i = nova_instancia("a")
    tarefa_id = _criar_e_reivindicar(i)
    with i.motor.begin() as c:
        repositorio.falhar(c, tarefa_id, i.token, "x" * 2000, ESPERAS, MAX_EXECUCOES)
    erro = _situacao(i, tarefa_id)["erro"]
    assert isinstance(erro, str)
    assert len(erro) == repositorio.TAMANHO_MAXIMO_ERRO


def test_esperas_incoerentes_sao_recusadas(nova_instancia: NovaInstancia) -> None:
    i = nova_instancia("a")
    tarefa_id = _criar_e_reivindicar(i)
    with i.motor.begin() as c, pytest.raises(ValueError, match="uma espera para cada"):
        repositorio.falhar(c, tarefa_id, i.token, "x", ESPERAS[:2], MAX_EXECUCOES)


def test_desligamento_gracioso_nao_conta_travamento_nem_execucao(
    nova_instancia: NovaInstancia,
) -> None:
    """Ajuste 2: desligamento gracioso não incrementa travamentos."""
    a = nova_instancia("a")
    tarefa_id = _criar_e_reivindicar(a)
    with a.motor.begin() as c:
        assert repositorio.liberar_leases(c, a.token) == 1
    a.trava.liberar()

    situacao = _situacao(a, tarefa_id)
    assert situacao["estado"] == "pronta"
    assert situacao["travamentos"] == 0
    assert situacao["tentativas"] == 0
    assert situacao["epoca_dono"] is None

    b = nova_instancia("b")
    with b.motor.begin() as c:
        recuperacao = repositorio.recuperar_abandonadas(c, b.token)
    assert recuperacao == repositorio.ResultadoRecuperacao(retomadas=[], em_quarentena=[])
    assert _situacao(b, tarefa_id)["travamentos"] == 0


def test_liberar_leases_so_afeta_a_propria_epoca(nova_instancia: NovaInstancia) -> None:
    a = nova_instancia("a")
    tarefa_a = _criar_e_reivindicar(a, "da-a", tipo="tipo_a")
    a.trava.liberar()  # simula queda abrupta: A não libera seus leases
    b = nova_instancia("b")
    tarefa_b = _criar_e_reivindicar(b, "da-b", tipo="tipo_b")

    with b.motor.begin() as c:
        assert repositorio.liberar_leases(c, b.token) == 1
    assert _situacao(b, tarefa_a)["estado"] == "executando"
    assert _situacao(b, tarefa_b)["estado"] == "pronta"


def test_encerramento_abrupto_conta_travamento_e_retoma(nova_instancia: NovaInstancia) -> None:
    """Ajuste 3: só a tarefa abandonada por queda conta travamento."""
    a = nova_instancia("a")
    tarefa_id = _criar_e_reivindicar(a)
    a.trava.liberar()  # queda abrupta: lease não liberado

    b = nova_instancia("b")
    with b.motor.begin() as c:
        recuperacao = repositorio.recuperar_abandonadas(c, b.token)
    assert recuperacao.retomadas == [tarefa_id]
    assert recuperacao.em_quarentena == []
    situacao = _situacao(b, tarefa_id)
    assert situacao["estado"] == "pronta"
    assert situacao["travamentos"] == 1


def test_segundo_encerramento_abrupto_leva_a_quarentena(nova_instancia: NovaInstancia) -> None:
    a = nova_instancia("a")
    tarefa_id = _criar_e_reivindicar(a)
    a.trava.liberar()

    b = nova_instancia("b")
    with b.motor.begin() as c:
        repositorio.recuperar_abandonadas(c, b.token)
        assert repositorio.reivindicar(c, b.token) is not None
    b.trava.liberar()  # a mesma tarefa derruba o processo de novo

    c_ = nova_instancia("c")
    with c_.motor.begin() as c:
        recuperacao = repositorio.recuperar_abandonadas(c, c_.token)
        assert repositorio.reivindicar(c, c_.token) is None, "tarefa em quarentena não executa"
    assert recuperacao.em_quarentena == [tarefa_id]
    situacao = _situacao(c_, tarefa_id)
    assert situacao["estado"] == "falhou"
    assert situacao["erro"] == repositorio.MOTIVO_QUARENTENA
    assert situacao["travamentos"] == 2


def test_recuperacao_ignora_tarefas_da_propria_epoca_e_concluidas(
    nova_instancia: NovaInstancia,
) -> None:
    a = nova_instancia("a")
    em_execucao = _criar_e_reivindicar(a, "em-execucao")
    concluida = _criar_e_reivindicar(a, "concluida")
    with a.motor.begin() as c:
        repositorio.concluir(c, concluida, a.token)
        recuperacao = repositorio.recuperar_abandonadas(c, a.token)
    assert recuperacao == repositorio.ResultadoRecuperacao(retomadas=[], em_quarentena=[])
    assert _situacao(a, em_execucao)["estado"] == "executando"
    assert _situacao(a, concluida)["travamentos"] == 0
