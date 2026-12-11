"""Testes de falha e recuperação com o processo real do serviço (etapa 2B).

Cada cenário sobe ``python -m suporte.servico_de_teste`` (o runtime de
produção com tipos de tarefa fictícios), faz o papel do systemd pelo
``NOTIFY_SOCKET`` e confere o código de saída e o estado no banco. Cada
cenário roda cinco vezes.

Usa sinais POSIX e ``NOTIFY_SOCKET``: no Windows, estes testes são pulados e a
validação equivalente fica como pendência (D-53).
"""

import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from assistente_pedagogico.banco import migrar
from assistente_pedagogico.banco.epoca import CHAVE_TRAVA
from assistente_pedagogico.banco.papeis import PAPEL_MIGRACAO, PAPEL_SERVICO, provisionar
from assistente_pedagogico.operacao.inicializacao import CodigoSaida
from assistente_pedagogico.tarefas.repositorio import MOTIVO_QUARENTENA
from suporte.bancos import SENHAS_TESTE, url
from suporte.cluster_postgres import ClusterPostgres, cluster_temporario

pytestmark = [
    pytest.mark.integracao,
    pytest.mark.skipif(sys.platform == "win32", reason="pendência: validar no Windows (D-53)"),
]

RODADAS = range(5)
PASTA_TESTES = Path(__file__).resolve().parent
COMPONENTES = {
    "agendador": {"intervalo_s": 0.1, "limite_s": 10},
    "interativa": {"intervalo_s": 0.1, "limite_s": 10},
    "geracao": {"intervalo_s": 0.1, "limite_s": 10},
    "envio": {"intervalo_s": 0.1, "limite_s": 10},
    "manutencao": {"intervalo_s": 0.1, "limite_s": 10},
    "pesada": {"intervalo_s": 0.1, "limite_s": 1.5},
    "verificador_trava": {"intervalo_s": 0.3, "limite_s": 10},
}


class Servico:
    """Um processo do serviço e o socket de notificação que faz as vezes do systemd."""

    def __init__(
        self,
        cluster: ClusterPostgres,
        banco: str,
        pasta: Path,
        nome: str = "processo",
        extras: dict[str, str] | None = None,
    ) -> None:
        self.pasta = pasta
        self.nome = nome
        self.arquivo_saida = pasta / f"{nome}.log"
        self.marcas = pasta / "marcas"
        self.mensagens: list[str] = []
        self._notificacao = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        endereco = f"assistente-teste-{uuid.uuid4().hex}"
        self._notificacao.bind("\0" + endereco)
        self._notificacao.settimeout(0.1)
        self._fechado = threading.Event()
        self._chegou = threading.Condition()
        self._leitor = threading.Thread(target=self._ouvir, daemon=True)
        self._leitor.start()
        ambiente = {
            chave: valor
            for chave, valor in os.environ.items()
            if not chave.startswith(("AP_BANCO_", "AP_RUNTIME_", "AP_TESTE_"))
        }
        ambiente |= {
            "PYTHONPATH": str(PASTA_TESTES),
            "NOTIFY_SOCKET": "@" + endereco,
            "AP_BANCO_HOST": "127.0.0.1",
            "AP_BANCO_PORTA": str(cluster.porta),
            "AP_BANCO_NOME": banco,
            "AP_BANCO_USUARIO": PAPEL_SERVICO,
            "AP_BANCO_SENHA": "trust-no-cluster-de-teste",
            "AP_RUNTIME_PASTA_DADOS": str(pasta / "dados"),
            "AP_RUNTIME_COMPONENTES": json.dumps(COMPONENTES),
            "AP_RUNTIME_INTERVALO_VIGIA_S": "0.1",
            "AP_RUNTIME_ESPACO_MINIMO_MB": "0",
            "AP_RUNTIME_ESPERA_DESLIGAMENTO_S": "2",
            "AP_RUNTIME_GRACA_ENCERRAMENTO_S": "2",
            "AP_RUNTIME_ESPERA_BANCO_MAX_S": "10",
            "AP_TESTE_MARCAS": str(self.marcas),
            "AP_TESTE_INSTANCIA": nome,
        }
        ambiente |= extras or {}
        pasta.mkdir(parents=True, exist_ok=True)
        self._saida = self.arquivo_saida.open("ab")
        self.processo = subprocess.Popen(
            [sys.executable, "-m", "suporte.servico_de_teste"],
            cwd=pasta,
            env=ambiente,
            stdout=self._saida,
            stderr=subprocess.STDOUT,
        )

    def _ouvir(self) -> None:
        """Lê o socket o tempo todo, como o systemd: o serviço nunca fica sem leitor."""
        while not self._fechado.is_set():
            try:
                dado = self._notificacao.recv(4096)
            except TimeoutError:
                continue
            except OSError:
                return
            with self._chegou:
                self.mensagens.append(dado.decode("utf-8"))
                self._chegou.notify_all()

    def aguardar_mensagem(self, esperada: str, limite_s: float = 20) -> bool:
        fim = time.monotonic() + limite_s
        with self._chegou:
            while esperada not in self.mensagens:
                restante = fim - time.monotonic()
                if restante <= 0 or self.processo.poll() is not None:
                    break
                self._chegou.wait(min(restante, 0.1))
        time.sleep(0.05)  # mensagens já enviadas por um processo que acabou de sair
        return esperada in self.mensagens

    def pronto(self, limite_s: float = 20) -> None:
        assert self.aguardar_mensagem("READY=1", limite_s), self.log()

    def codigo(self, limite_s: float = 30) -> int:
        try:
            codigo = self.processo.wait(limite_s)
        except subprocess.TimeoutExpired:
            self.processo.send_signal(signal.SIGUSR1)  # pilhas das threads na saída
            time.sleep(0.5)
            pytest.fail(f"o serviço não saiu em {limite_s} s\n{self.log()}")
        time.sleep(0.1)  # o leitor recolhe o que chegou antes da saída
        return codigo

    def sinal(self, sinal: signal.Signals) -> None:
        self.processo.send_signal(sinal)

    def matar(self) -> None:
        self.processo.kill()
        self.processo.wait(10)

    def marca(self, tipo: str, tarefa_id: int, limite_s: float = 15) -> Path:
        alvo = f"{tipo}-{tarefa_id}-{self.processo.pid}"
        fim = time.monotonic() + limite_s
        while time.monotonic() < fim:
            caminho = self.marcas / alvo
            if caminho.exists():
                return caminho
            time.sleep(0.02)
        pytest.fail(f"a tarefa {tarefa_id} não começou neste processo\n{self.log()}")

    def log(self) -> str:
        self._saida.flush()
        conteudo = self.arquivo_saida.read_text(encoding="utf-8", errors="replace")
        return "--- saída do serviço ---\n" + "\n".join(conteudo.splitlines()[-40:])

    def fechar(self) -> None:
        if self.processo.poll() is None:
            self.processo.kill()
            self.processo.wait(10)
        self._fechado.set()
        self._leitor.join(2)
        self._notificacao.close()
        self._saida.close()


class Banco:
    """Preparo de dados como ``app_migracao`` (isenta do fencing); leituras como superusuário."""

    def __init__(self, cluster: ClusterPostgres, nome: str) -> None:
        self.cluster = cluster
        self.nome = nome

    def criar(self, tipo: str, parametros: dict[str, Any] | None = None) -> int:
        with self.cluster.conectar(PAPEL_MIGRACAO, self.nome) as c:
            c.execute("SET ROLE app_dono")
            linha = c.execute(
                "INSERT INTO principal.tarefa (tipo, chave_idempotencia, parametros) "
                "VALUES (%s, %s, %s::jsonb) RETURNING id",
                (tipo, uuid.uuid4().hex, json.dumps(parametros or {})),
            ).fetchone()
        assert linha is not None
        return int(linha[0])

    def situacao(self, tarefa_id: int) -> tuple[str, int, int]:
        with self.cluster.conectar(banco=self.nome) as c:
            linha = c.execute(
                "SELECT estado, tentativas, travamentos FROM principal.tarefa WHERE id = %s",
                (tarefa_id,),
            ).fetchone()
        assert linha is not None
        return str(linha[0]), int(linha[1]), int(linha[2])

    def valor(self, consulta: str, *parametros: object) -> Any:
        with self.cluster.conectar(banco=self.nome) as c:
            linha = c.execute(consulta, parametros).fetchone()
        return None if linha is None else linha[0]

    def derrubar_conexao_da_trava(self) -> int:
        with self.cluster.conectar(banco=self.nome) as c:
            linhas = c.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_locks "
                "WHERE locktype = 'advisory' AND classid = %s AND objid = %s AND granted "
                "AND database = (SELECT oid FROM pg_database WHERE datname = current_database())",
                CHAVE_TRAVA,
            ).fetchall()
        return len(linhas)


def _esperar(condicao: Callable[[], bool], limite_s: float = 15) -> None:
    fim = time.monotonic() + limite_s
    while time.monotonic() < fim:
        if condicao():
            return
        time.sleep(0.05)
    pytest.fail("condição não ocorreu no limite de tempo")


@pytest.fixture
def banco(cluster_provisionado: ClusterPostgres, banco_migrado: str) -> Banco:
    return Banco(cluster_provisionado, banco_migrado)


@pytest.fixture
def servicos(tmp_path: Path) -> Iterator[Callable[..., Servico]]:
    criados: list[Servico] = []

    def criar(b: Banco, nome: str = "processo", extras: dict[str, str] | None = None) -> Servico:
        servico = Servico(b.cluster, b.nome, tmp_path, f"{nome}-{len(criados)}", extras)
        criados.append(servico)
        return servico

    yield criar
    for servico in criados:
        servico.fechar()


Fabrica = Callable[..., Servico]


# --- cenários ------------------------------------------------------------


@pytest.mark.parametrize("rodada", RODADAS)
def test_sigterm_desliga_sem_contar_travamento(
    rodada: int, banco: Banco, servicos: Fabrica
) -> None:
    tarefa = banco.criar("cooperativa", {"s": 60})
    servico = servicos(banco)
    servico.pronto()
    servico.marca("cooperativa", tarefa)
    assert banco.situacao(tarefa) == ("executando", 1, 0)

    servico.sinal(signal.SIGTERM)
    assert servico.codigo() == CodigoSaida.NORMAL
    assert banco.situacao(tarefa) == ("pronta", 0, 0)
    assert "STOPPING=1" in servico.mensagens
    assert servico.mensagens.index("STOPPING=1") == len(servico.mensagens) - 1


@pytest.mark.parametrize("rodada", RODADAS)
def test_kill_9_conta_um_travamento_e_a_tarefa_conclui(
    rodada: int, banco: Banco, servicos: Fabrica
) -> None:
    tarefa = banco.criar("cooperativa", {"s": 1.5})
    primeiro = servicos(banco)
    primeiro.pronto()
    primeiro.marca("cooperativa", tarefa)
    primeiro.matar()
    assert banco.situacao(tarefa) == ("executando", 1, 0)

    segundo = servicos(banco)
    segundo.pronto()
    segundo.marca("cooperativa", tarefa)
    _esperar(lambda: banco.situacao(tarefa)[0] == "concluida")
    assert banco.situacao(tarefa) == ("concluida", 2, 1)
    segundo.sinal(signal.SIGTERM)
    assert segundo.codigo() == CodigoSaida.NORMAL


@pytest.mark.parametrize("rodada", RODADAS)
def test_dois_kill_9_levam_a_quarentena(rodada: int, banco: Banco, servicos: Fabrica) -> None:
    tarefa = banco.criar("cooperativa", {"s": 60})
    for _ in range(2):
        servico = servicos(banco)
        servico.pronto()
        servico.marca("cooperativa", tarefa)
        servico.matar()

    terceiro = servicos(banco)
    terceiro.pronto()
    estado, _tentativas, travamentos = banco.situacao(tarefa)
    assert (estado, travamentos) == ("falhou", 2)
    assert banco.valor("SELECT erro FROM principal.tarefa WHERE id = %s", tarefa) == (
        MOTIVO_QUARENTENA
    )
    time.sleep(0.5)  # a tarefa em quarentena não é reivindicada de novo
    assert not list(terceiro.marcas.glob(f"cooperativa-{tarefa}-{terceiro.processo.pid}"))
    terceiro.sinal(signal.SIGTERM)
    assert terceiro.codigo() == CodigoSaida.NORMAL


@pytest.mark.parametrize("rodada", RODADAS)
def test_componente_travado_sai_com_20_e_so_penaliza_a_tarefa_travada(
    rodada: int, banco: Banco, servicos: Fabrica
) -> None:
    travada = banco.criar("travada")
    saudavel = banco.criar("cooperativa", {"s": 60})
    servico = servicos(banco)
    servico.pronto()
    servico.marca("travada", travada)
    servico.marca("cooperativa", saudavel)

    assert servico.codigo() == CodigoSaida.TRAVAMENTO
    assert "WATCHDOG=1" in servico.mensagens
    assert banco.situacao(travada) == ("executando", 1, 0)
    assert banco.situacao(saudavel) == ("pronta", 0, 0)
    assert banco.valor("SELECT componente FROM principal.incidente WHERE tipo = 'travamento'") == (
        "pesada"
    )

    seguinte = servicos(banco)  # a recuperação conta o travamento só da tarefa travada
    seguinte.pronto()
    assert banco.situacao(travada)[2] == 1
    assert banco.situacao(saudavel)[2] == 0
    seguinte.matar()


@pytest.mark.parametrize("rodada", RODADAS)
def test_perda_da_conexao_da_trava_sai_com_21(rodada: int, banco: Banco, servicos: Fabrica) -> None:
    servico = servicos(banco)
    servico.pronto()
    assert banco.derrubar_conexao_da_trava() == 1
    assert servico.codigo() == CodigoSaida.PERDA_DA_TRAVA_OU_EPOCA


@pytest.mark.parametrize("rodada", RODADAS)
def test_segunda_instancia_sai_com_10(rodada: int, banco: Banco, servicos: Fabrica) -> None:
    primeira = servicos(banco, "a")
    primeira.pronto()
    epoca = banco.valor("SELECT epoca FROM principal.controle_instancia")

    segunda = servicos(banco, "b")
    assert segunda.codigo() == CodigoSaida.OUTRA_INSTANCIA
    assert "READY=1" not in segunda.mensagens
    assert banco.valor("SELECT epoca FROM principal.controle_instancia") == epoca
    assert primeira.processo.poll() is None

    primeira.sinal(signal.SIGTERM)
    assert primeira.codigo() == CodigoSaida.NORMAL


@pytest.mark.parametrize("rodada", RODADAS)
def test_falha_na_recuperacao_sai_com_13_sem_reivindicar(
    rodada: int, banco: Banco, servicos: Fabrica
) -> None:
    tarefa = banco.criar("rapida")
    servico = servicos(banco, extras={"AP_TESTE_FALHAR_RECUPERACAO": "1"})
    assert servico.codigo() == CodigoSaida.FALHA_NA_RECUPERACAO
    assert "READY=1" not in servico.mensagens
    assert banco.situacao(tarefa) == ("pronta", 0, 0)
    assert not servico.marcas.exists()


@pytest.mark.parametrize("rodada", RODADAS)
def test_banco_sem_migracoes_sai_com_12(
    rodada: int,
    cluster_provisionado: ClusterPostgres,
    banco_vazio: str,
    servicos: Fabrica,
) -> None:
    servico = servicos(Banco(cluster_provisionado, banco_vazio))
    assert servico.codigo() == CodigoSaida.SCHEMA_INCOMPATIVEL


@pytest.mark.parametrize("rodada", RODADAS)
def test_heartbeats_no_banco_e_comando_status(rodada: int, banco: Banco, servicos: Fabrica) -> None:
    servico = servicos(banco)
    servico.pronto()
    esperados = {
        "agendador",
        "interativa",
        "geracao",
        "envio",
        "pesada",
        "manutencao",
        "verificador_trava",
        "vigia",
    }

    def componentes() -> set[str]:
        with banco.cluster.conectar(banco=banco.nome) as c:
            linhas = c.execute(
                "SELECT componente FROM principal.heartbeat_componente "
                "WHERE atualizado_em > now() - interval '5 seconds'"
            ).fetchall()
        return {str(linha[0]) for linha in linhas}

    _esperar(lambda: esperados <= componentes())
    assert servico.aguardar_mensagem("WATCHDOG=1")

    ambiente = {k: v for k, v in os.environ.items() if not k.startswith("AP_")}
    ambiente |= {
        "AP_BANCO_PORTA": str(banco.cluster.porta),
        "AP_BANCO_NOME": banco.nome,
        "AP_BANCO_SENHA": "trust-no-cluster-de-teste",
    }
    status = subprocess.run(
        [sys.executable, "-m", "assistente_pedagogico.cli", "status"],
        cwd=servico.pasta,
        env=ambiente,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert status.returncode == 0, status.stderr
    saude = json.loads(status.stdout)
    assert {h["componente"] for h in saude["heartbeats"]} >= esperados
    assert saude["instancia"]["instancia_id"] == servico.nome

    servico.sinal(signal.SIGTERM)
    assert servico.codigo() == CodigoSaida.NORMAL


# --- banco fora do ar durante a espera ------------------------------------


@pytest.fixture(scope="module")
def cluster_proprio() -> Iterator[ClusterPostgres]:
    """Cluster só deste cenário: ele é parado e religado."""
    with cluster_temporario() as cluster:
        with cluster.conectar() as c:
            provisionar(c, "assistente_religado", SENHAS_TESTE)
        migrar.aplicar(url(cluster, PAPEL_MIGRACAO, "assistente_religado"))
        yield cluster


@pytest.mark.parametrize("rodada", RODADAS)
def test_banco_volta_durante_a_espera(
    rodada: int, cluster_proprio: ClusterPostgres, servicos: Fabrica
) -> None:
    banco = Banco(cluster_proprio, "assistente_religado")
    cluster_proprio.parar()
    try:
        servico = servicos(banco)
        time.sleep(1.5)
        assert servico.processo.poll() is None, "deve esperar o banco, não sair"
        assert "READY=1" not in servico.mensagens
    finally:
        cluster_proprio.religar()
    servico.pronto(30)
    servico.sinal(signal.SIGTERM)
    assert servico.codigo() == CodigoSaida.NORMAL


@pytest.mark.parametrize("rodada", RODADAS)
def test_banco_que_nao_volta_sai_com_11(
    rodada: int, cluster_proprio: ClusterPostgres, servicos: Fabrica
) -> None:
    banco = Banco(cluster_proprio, "assistente_religado")
    cluster_proprio.parar()
    try:
        servico = servicos(banco, extras={"AP_RUNTIME_ESPERA_BANCO_MAX_S": "1"})
        assert servico.codigo() == CodigoSaida.BANCO_INDISPONIVEL
    finally:
        cluster_proprio.religar()
