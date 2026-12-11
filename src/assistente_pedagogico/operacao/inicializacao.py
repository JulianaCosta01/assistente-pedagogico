"""Rotina de inicialização, passos 1 a 5 (arquitetura, seção 8; D-34, D-42).

1. espera o banco (com novas tentativas até o limite);
2. obtém a trava de instância;
3. assume a época **antes de qualquer recuperação**;
4. confere a versão do schema;
5. confere a pasta de dados e o espaço em disco.

Os passos 6 (recuperação) e 7 (componentes) ficam com o runtime, atrás da
barreira de recuperação (D-43).
"""

import shutil
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from enum import IntEnum
from pathlib import Path

import psycopg
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, OperationalError

from assistente_pedagogico.banco.sessao import EpocaDaInstancia
from assistente_pedagogico.banco.trava import TravaIndisponivel, TravaInstancia, assumir_instancia
from assistente_pedagogico.banco.versao import comparar_versao
from assistente_pedagogico.operacao.logs import obter_logger
from assistente_pedagogico.operacao.registros import Gravidade, registrar_alerta

_log = obter_logger("inicializacao")


class CodigoSaida(IntEnum):
    """Códigos de saída do serviço (D-34, D-42)."""

    NORMAL = 0
    OUTRA_INSTANCIA = 10
    BANCO_INDISPONIVEL = 11
    SCHEMA_INCOMPATIVEL = 12
    FALHA_NA_RECUPERACAO = 13
    AMBIENTE_LOCAL_INVALIDO = 14
    TRAVAMENTO = 20
    PERDA_DA_TRAVA_OU_EPOCA = 21


class FalhaNaInicializacao(RuntimeError):
    def __init__(self, codigo: CodigoSaida, motivo: str) -> None:
        super().__init__(f"{codigo.name}: {motivo}")
        self.codigo = codigo
        self.motivo = motivo


def aguardar_banco(
    motor: Engine,
    espera_maxima_s: float,
    intervalo_s: float = 1.0,
    relogio: Callable[[], float] = time.monotonic,
    dormir: Callable[[float], None] = time.sleep,
) -> int:
    """Tenta conectar até conseguir ou estourar o limite. Devolve as tentativas."""
    limite = relogio() + espera_maxima_s
    tentativas = 0
    while True:
        tentativas += 1
        try:
            with motor.connect() as conexao:
                conexao.execute(text("SELECT 1"))
            if tentativas > 1:
                _log.info("banco_disponivel", tentativas=tentativas)
            return tentativas
        except (OperationalError, DBAPIError) as erro:
            if relogio() >= limite:
                raise FalhaNaInicializacao(
                    CodigoSaida.BANCO_INDISPONIVEL,
                    f"banco indisponível após {tentativas} tentativas",
                ) from erro
            _log.warning("banco_indisponivel_aguardando", tentativa=tentativas)
            dormir(intervalo_s)


def obter_instancia(trava: TravaInstancia, epoca: EpocaDaInstancia) -> int:
    """Passos 2 e 3: trava e, logo depois, a época (antes de qualquer recuperação)."""
    try:
        return assumir_instancia(trava, epoca)
    except TravaIndisponivel as erro:
        raise FalhaNaInicializacao(CodigoSaida.OUTRA_INSTANCIA, str(erro)) from erro
    except (
        psycopg.errors.UndefinedFunction,
        psycopg.errors.InvalidSchemaName,
        psycopg.errors.UndefinedTable,
    ) as erro:
        trava.liberar()
        raise FalhaNaInicializacao(
            CodigoSaida.SCHEMA_INCOMPATIVEL, "banco sem as funções de controle de instância"
        ) from erro
    except psycopg.OperationalError as erro:
        trava.liberar()
        raise FalhaNaInicializacao(CodigoSaida.BANCO_INDISPONIVEL, str(erro)) from erro


def verificar_schema(motor: Engine) -> None:
    with motor.connect() as conexao:
        comparacao = comparar_versao(conexao)
    if not comparacao.compativel:
        raise FalhaNaInicializacao(
            CodigoSaida.SCHEMA_INCOMPATIVEL,
            f"schema do banco {comparacao.no_banco!r}, esperado {comparacao.esperada!r}",
        )


@dataclass(frozen=True)
class EstadoDaPasta:
    espaco_livre_mb: int
    abaixo_do_minimo: bool


def verificar_pasta_de_dados(pasta: Path, espaco_minimo_mb: int) -> EstadoDaPasta:
    """Cria a pasta se preciso e prova que é possível escrever nela."""
    try:
        pasta.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=pasta, prefix=".teste_escrita_"):
            pass
        livre_mb = shutil.disk_usage(pasta).free // (1024 * 1024)
    except OSError as erro:
        raise FalhaNaInicializacao(
            CodigoSaida.AMBIENTE_LOCAL_INVALIDO, f"pasta de dados inutilizável: {pasta}"
        ) from erro
    return EstadoDaPasta(livre_mb, livre_mb < espaco_minimo_mb)


@dataclass
class ResultadoInicializacao:
    epoca: int
    pasta: EstadoDaPasta
    etapas: list[str] = field(default_factory=list)


def inicializar(
    motor: Engine,
    trava: TravaInstancia,
    epoca: EpocaDaInstancia,
    pasta_dados: Path,
    espera_banco_max_s: float,
    espaco_minimo_mb: int,
    janela_alerta: timedelta,
    intervalo_espera_s: float = 1.0,
) -> ResultadoInicializacao:
    """Executa os passos 1 a 5. Qualquer falha levanta ``FalhaNaInicializacao``."""
    etapas: list[str] = []
    aguardar_banco(motor, espera_banco_max_s, intervalo_espera_s)
    etapas.append("banco")
    token = obter_instancia(trava, epoca)
    etapas.append("trava_e_epoca")
    try:
        verificar_schema(motor)
        etapas.append("schema")
        estado = verificar_pasta_de_dados(pasta_dados, espaco_minimo_mb)
        etapas.append("pasta")
    except FalhaNaInicializacao:
        trava.liberar()
        raise
    if estado.abaixo_do_minimo:
        with motor.begin() as conexao:
            registrar_alerta(
                conexao,
                "disco_abaixo_do_minimo",
                Gravidade.CRITICO,
                f"Espaço livre em disco: {estado.espaco_livre_mb} MB",
                janela_alerta,
            )
        _log.warning("disco_abaixo_do_minimo", espaco_livre_mb=estado.espaco_livre_mb)
    _log.info("inicializacao_concluida", epoca=token, etapas=etapas)
    return ResultadoInicializacao(epoca=token, pasta=estado, etapas=etapas)
