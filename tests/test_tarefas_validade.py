"""Testes da validade das tarefas (D-12, D-31; RN-12)."""

from collections.abc import Iterator
from datetime import timedelta

import pytest
from sqlalchemy import text

from assistente_pedagogico.banco.papeis import PAPEL_MIGRACAO
from assistente_pedagogico.tarefas import repositorio
from assistente_pedagogico.tarefas.tipos import (
    AoVencer,
    Fila,
    RegistroDeTipos,
    TipoTarefa,
    criar_tarefa,
)
from assistente_pedagogico.tarefas.validade import ResultadoValidade, aplicar_validade
from suporte.cluster_postgres import ClusterPostgres
from suporte.instancias import InstanciaDeTeste

pytestmark = pytest.mark.integracao


def _registro() -> RegistroDeTipos:
    registro = RegistroDeTipos()
    registro.registrar(
        TipoTarefa(
            "gerar_semana",
            Fila.GERACAO,
            lambda _t, _c: None,
            validade_padrao=timedelta(hours=1),
            ao_vencer=AoVencer.CONSULTAR_PROFESSORA,
        )
    )
    registro.registrar(
        TipoTarefa(
            "lembrete", Fila.INTERATIVA, lambda _t, _c: None, validade_padrao=timedelta(hours=1)
        )
    )
    registro.registrar(TipoTarefa("ingestao", Fila.PESADA, lambda _t, _c: None))
    return registro


class Cenario:
    def __init__(self, instancia: InstanciaDeTeste, cluster: ClusterPostgres, banco: str) -> None:
        self.i = instancia
        self.cluster = cluster
        self.banco = banco
        self.registro = _registro()

    def criar(self, tipo: str, chave: str) -> int:
        with self.i.motor.begin() as c:
            tarefa_id = criar_tarefa(c, self.registro, tipo, chave)
        assert tarefa_id is not None
        return tarefa_id

    def vencer_tudo(self) -> None:
        """Simula a passagem do tempo: toda validade fica no passado."""
        with self.cluster.conectar(PAPEL_MIGRACAO, self.banco) as c:
            c.execute("SET ROLE app_dono")
            c.execute(
                "UPDATE principal.tarefa SET valida_ate = now() - interval '1 minute' "
                "WHERE valida_ate IS NOT NULL"
            )

    def estado(self, tarefa_id: int) -> str:
        with self.i.motor.connect() as c:
            return str(
                c.execute(
                    text("SELECT estado FROM principal.tarefa WHERE id = :id"), {"id": tarefa_id}
                ).scalar_one()
            )

    def aplicar(self) -> ResultadoValidade:
        with self.i.motor.begin() as c:
            return aplicar_validade(c, self.registro)


@pytest.fixture
def cenario(cluster_provisionado: ClusterPostgres, banco_migrado: str) -> Iterator[Cenario]:
    instancia = InstanciaDeTeste(cluster_provisionado, banco_migrado, "a")
    instancia.iniciar()
    yield Cenario(instancia, cluster_provisionado, banco_migrado)
    instancia.encerrar()


def test_geracao_vencida_aguarda_a_professora(cenario: Cenario) -> None:
    geracao = cenario.criar("gerar_semana", "g1")
    cenario.vencer_tudo()
    resultado = cenario.aplicar()
    assert resultado.aguardando_professora == [geracao]
    assert cenario.estado(geracao) == "aguardando_professora"


def test_outros_tipos_vencidos_expiram(cenario: Cenario) -> None:
    lembrete = cenario.criar("lembrete", "l1")
    cenario.vencer_tudo()
    assert cenario.aplicar().expiradas == [lembrete]
    assert cenario.estado(lembrete) == "expirada"


def test_tarefa_no_prazo_e_sem_validade_ficam_intactas(cenario: Cenario) -> None:
    no_prazo = cenario.criar("lembrete", "l1")
    sem_validade = cenario.criar("ingestao", "i1")
    assert cenario.aplicar() == ResultadoValidade(aguardando_professora=[], expiradas=[])
    assert cenario.estado(no_prazo) == "pronta"
    assert cenario.estado(sem_validade) == "pronta"


def test_tarefa_em_execucao_nao_e_afetada(cenario: Cenario) -> None:
    tarefa_id = cenario.criar("lembrete", "l1")
    with cenario.i.motor.begin() as c:
        assert repositorio.reivindicar(c, cenario.i.token) is not None
    cenario.vencer_tudo()
    cenario.aplicar()
    assert cenario.estado(tarefa_id) == "executando"


def test_tarefa_vencida_nunca_e_reivindicada(cenario: Cenario) -> None:
    """RN-12: mesmo antes de a validade ser aplicada, nada vencido é executado."""
    cenario.criar("gerar_semana", "g1")
    cenario.vencer_tudo()
    with cenario.i.motor.begin() as c:
        assert repositorio.reivindicar(c, cenario.i.token) is None


def test_aplicar_duas_vezes_nao_muda_nada(cenario: Cenario) -> None:
    cenario.criar("lembrete", "l1")
    cenario.vencer_tudo()
    cenario.aplicar()
    assert cenario.aplicar() == ResultadoValidade(aguardando_professora=[], expiradas=[])
