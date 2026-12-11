"""Agendamentos recorrentes e o agendador (arquitetura, seção 8; D-12, D-39).

Horários são calculados com ``ZoneInfo`` (base IANA), nunca com deslocamento
fixo. Cada ocorrência vira uma tarefa com chave idempotente
``agendamento:<nome>:<ocorrência em UTC>``: materializar duas vezes não
duplica nada.

Ocorrências perdidas enquanto o computador estava desligado são todas
materializadas (até ``LIMITE_ATRASO``), e a validade de cada tipo decide se
ainda podem ser executadas (D-12).
"""

import json
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Connection, Engine, text

from assistente_pedagogico.banco.epoca import eh_epoca_vencida
from assistente_pedagogico.operacao.batimentos import Batimentos
from assistente_pedagogico.operacao.logs import obter_logger
from assistente_pedagogico.operacao.relogio import DetectorDeSalto
from assistente_pedagogico.tarefas.tipos import RegistroDeTipos, criar_tarefa
from assistente_pedagogico.tarefas.validade import ResultadoValidade, aplicar_validade

_log = obter_logger("agendamento")

FUSO_PADRAO = "America/Sao_Paulo"
LIMITE_ATRASO = timedelta(days=35)
COMPONENTE = "agendador"


def ocorrencias_entre(
    dias_semana: Iterable[int],
    hora: time,
    fuso: str,
    depois_de: datetime,
    ate: datetime,
) -> list[datetime]:
    """Ocorrências em ``(depois_de, ate]``, em UTC, para os dias ISO (1 = segunda)."""
    if depois_de.tzinfo is None or ate.tzinfo is None:
        raise ValueError("os instantes precisam ter fuso horário")
    dias = set(dias_semana)
    if not dias or not dias <= set(range(1, 8)):
        raise ValueError("dias da semana precisam estar entre 1 (segunda) e 7 (domingo)")
    zona = ZoneInfo(fuso)
    dia = depois_de.astimezone(zona).date()
    ultimo_dia = ate.astimezone(zona).date()
    resultado: list[datetime] = []
    while dia <= ultimo_dia:
        if dia.isoweekday() in dias:
            ocorrencia = datetime.combine(dia, hora, tzinfo=zona)
            if depois_de < ocorrencia <= ate:
                resultado.append(ocorrencia.astimezone(UTC))
        dia += timedelta(days=1)
    return resultado


def cadastrar_agendamento(
    conexao: Connection,
    nome: str,
    tipo: str,
    dias_semana: Iterable[int],
    hora: time,
    fuso: str = FUSO_PADRAO,
    parametros: dict[str, Any] | None = None,
    referencia: datetime | None = None,
) -> int:
    dias = sorted(set(dias_semana))
    ZoneInfo(fuso)  # recusa fuso inexistente antes de gravar
    linha = conexao.execute(
        text(
            "INSERT INTO principal.agendamento_recorrente "
            "       (nome, tipo, dias_semana, hora, fuso, parametros, referencia) "
            "VALUES (:nome, :tipo, CAST(:dias AS smallint[]), :hora, :fuso, "
            "        CAST(:parametros AS jsonb), COALESCE(:referencia, now())) "
            "RETURNING id"
        ),
        {
            "nome": nome,
            "tipo": tipo,
            "dias": dias,
            "hora": hora,
            "fuso": fuso,
            "parametros": json.dumps(parametros or {}),
            "referencia": referencia,
        },
    ).one()
    return int(linha.id)


def materializar(
    conexao: Connection,
    registro: RegistroDeTipos,
    agora: datetime | None = None,
    limite_atraso: timedelta = LIMITE_ATRASO,
) -> list[int]:
    """Cria as tarefas das ocorrências devidas. Devolve os ids das tarefas criadas."""
    if agora is None:
        agora = conexao.execute(text("SELECT now()")).scalar_one()
    agendamentos = conexao.execute(
        text(
            "SELECT id, nome, tipo, dias_semana, hora, fuso, parametros, "
            "       referencia, ultima_materializada "
            "  FROM principal.agendamento_recorrente "
            " WHERE ativo ORDER BY id FOR UPDATE"
        )
    ).all()
    criadas: list[int] = []
    for ag in agendamentos:
        if ag.tipo not in registro:
            _log.error("agendamento_com_tipo_desconhecido", agendamento=ag.nome, tipo=ag.tipo)
            continue
        base = max(ag.ultima_materializada or ag.referencia, agora - limite_atraso)
        try:
            ocorrencias = ocorrencias_entre(ag.dias_semana, ag.hora, ag.fuso, base, agora)
        except (ZoneInfoNotFoundError, ValueError) as erro:
            _log.error("agendamento_invalido", agendamento=ag.nome, erro=type(erro).__name__)
            continue
        for ocorrencia in ocorrencias:
            tarefa_id = criar_tarefa(
                conexao,
                registro,
                ag.tipo,
                f"agendamento:{ag.nome}:{ocorrencia.isoformat()}",
                dict(ag.parametros),
                agendada_para=ocorrencia,
            )
            if tarefa_id is not None:
                criadas.append(tarefa_id)
        if ocorrencias:
            conexao.execute(
                text(
                    "UPDATE principal.agendamento_recorrente "
                    "SET ultima_materializada = :ultima WHERE id = :id"
                ),
                {"ultima": ocorrencias[-1], "id": ag.id},
            )
            _log.info(
                "agendamento_materializado",
                agendamento=ag.nome,
                ocorrencias=len(ocorrencias),
            )
    return criadas


@dataclass(frozen=True)
class ResultadoCiclo:
    criadas: list[int]
    validade: ResultadoValidade


class Agendador:
    """Componente que materializa agendamentos e aplica a validade a cada ciclo."""

    def __init__(
        self,
        registro: RegistroDeTipos,
        motor: Engine,
        batimentos: Batimentos,
        parar: threading.Event,
        ao_erro_fatal: Callable[[str, BaseException], None],
        intervalo_s: float,
        detector: DetectorDeSalto | None = None,
        ao_saltar: Callable[[float], None] | None = None,
    ) -> None:
        """``ao_saltar`` recebe o tamanho do salto; a etapa 2B o usa para a
        recuperação completa. O ciclo (materialização e validade) roda sempre."""
        self._registro = registro
        self._motor = motor
        self._batimentos = batimentos
        self._parar = parar
        self._ao_erro_fatal = ao_erro_fatal
        self._intervalo = intervalo_s
        self._detector = detector
        self._ao_saltar = ao_saltar
        self._thread = threading.Thread(target=self._laco, name=COMPONENTE, daemon=True)

    def ciclo(self) -> ResultadoCiclo:
        with self._motor.begin() as conexao:
            criadas = materializar(conexao, self._registro)
        with self._motor.begin() as conexao:
            validade = aplicar_validade(conexao, self._registro)
        return ResultadoCiclo(criadas=criadas, validade=validade)

    def iniciar(self) -> None:
        self._thread.start()

    def aguardar(self, timeout_s: float) -> bool:
        self._thread.join(timeout_s)
        return not self._thread.is_alive()

    def _laco(self) -> None:
        while not self._parar.is_set():
            self._batimentos.registrar(COMPONENTE)
            salto = self._detector.verificar() if self._detector is not None else None
            if salto is not None:
                _log.warning("salto_de_relogio_detectado", salto_s=round(salto, 1))
                if self._ao_saltar is not None:
                    self._ao_saltar(salto)
            try:
                self.ciclo()
            except Exception as erro:
                if eh_epoca_vencida(erro):
                    _log.error("agendador_erro_fatal", erro=type(erro).__name__)
                    self._ao_erro_fatal(COMPONENTE, erro)
                    return
                _log.warning("agendador_falha_no_ciclo", erro=type(erro).__name__)
            self._parar.wait(self._intervalo)
