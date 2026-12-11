"""Cluster PostgreSQL 16 temporário para testes de integração (D-25).

Compatível com Windows e Linux, sem Docker. Cria o cluster com ``initdb`` numa
pasta temporária, sobe o servidor numa porta livre escutando só em 127.0.0.1,
verifica a conexão, e no encerramento para o servidor, remove a pasta e
confirma que a pasta sumiu e a porta foi liberada.

Variáveis de ambiente:
    AP_PG_BIN            pasta com initdb e pg_ctl (opcional)
    AP_PG_EXECUTAR_COMO  usuário do SO que executa o servidor quando os testes
                         rodam como root no Linux (o PostgreSQL recusa root)
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg

VERSAO_EXIGIDA = 16
SUPERUSUARIO = "superusuario_teste"
TIMEOUT_COMANDO_S = 60
TIMEOUT_CONEXAO_S = 15.0

CAMINHOS_PADRAO = (
    Path("/usr/lib/postgresql/16/bin"),
    Path("/usr/pgsql-16/bin"),
    Path("/opt/homebrew/opt/postgresql@16/bin"),
    Path("/usr/local/opt/postgresql@16/bin"),
    Path(r"C:\Program Files\PostgreSQL\16\bin"),
)


class ErroClusterPostgres(RuntimeError):
    """Falha ao localizar, iniciar ou encerrar o cluster de teste."""


def _executavel(pasta: Path, nome: str) -> Path:
    return pasta / (f"{nome}.exe" if os.name == "nt" else nome)


def _pasta_valida(pasta: Path) -> bool:
    return all(_executavel(pasta, n).is_file() for n in ("initdb", "pg_ctl"))


def localizar_binarios() -> Path:
    """Procura initdb e pg_ctl: AP_PG_BIN, depois PATH, depois caminhos padrão."""
    informado = os.environ.get("AP_PG_BIN")
    if informado:
        pasta = Path(informado)
        if not _pasta_valida(pasta):
            raise ErroClusterPostgres(f"AP_PG_BIN={pasta} não contém initdb e pg_ctl.")
        return pasta

    no_path = shutil.which("initdb")
    if no_path and _pasta_valida(Path(no_path).parent):
        return Path(no_path).parent

    for pasta in CAMINHOS_PADRAO:
        if _pasta_valida(pasta):
            return pasta

    raise ErroClusterPostgres(
        "PostgreSQL 16 não encontrado. Instale o PostgreSQL 16 ou informe a pasta "
        "dos binários em AP_PG_BIN (veja docs/desenvolvimento-banco.md)."
    )


def extrair_versao_principal(saida_versao: str) -> int:
    """Extrai a versão principal de uma saída como 'initdb (PostgreSQL) 16.15'."""
    achado = re.search(r"\(PostgreSQL\)\s+(\d+)", saida_versao)
    if not achado:
        raise ErroClusterPostgres(f"Versão do PostgreSQL não reconhecida: {saida_versao!r}")
    return int(achado.group(1))


def porta_livre() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        porta: int = s.getsockname()[1]
        return porta


def porta_em_uso(porta: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", porta)) == 0


def _remover_somente_leitura(funcao: Callable[..., Any], caminho: str, _erro: object) -> None:
    os.chmod(caminho, stat.S_IWRITE)
    funcao(caminho)


def remover_pasta(pasta: Path, tentativas: int = 10, espera_s: float = 0.5) -> None:
    """Remove a pasta com novas tentativas (no Windows, arquivos podem seguir travados)."""
    for _ in range(tentativas):
        if not pasta.exists():
            return
        try:
            shutil.rmtree(pasta, onexc=_remover_somente_leitura)
        except OSError:
            time.sleep(espera_s)
    if pasta.exists():
        raise ErroClusterPostgres(f"Não foi possível remover a pasta temporária {pasta}.")


@dataclass
class ClusterPostgres:
    """Cluster em execução. Use ``cluster_temporario()`` para criar."""

    binarios: Path
    raiz: Path
    porta: int
    executar_como: str | None

    @property
    def dados(self) -> Path:
        return self.raiz / "dados"

    @property
    def log(self) -> Path:
        return self.raiz / "servidor.log"

    def dsn(self, usuario: str = SUPERUSUARIO, banco: str = "postgres", **extras: str) -> str:
        partes = [f"host=127.0.0.1 port={self.porta} user={usuario} dbname={banco}"]
        partes += [f"{chave}={valor}" for chave, valor in extras.items()]
        return " ".join(partes)

    def conectar(self, usuario: str = SUPERUSUARIO, banco: str = "postgres") -> psycopg.Connection:
        return psycopg.connect(self.dsn(usuario, banco), autocommit=True)

    # --- execução de comandos -------------------------------------------

    def _comando(self, argumentos: Sequence[str]) -> list[str]:
        if self.executar_como and os.name == "posix":
            return ["runuser", "-u", self.executar_como, "--", *argumentos]
        return list(argumentos)

    def _rodar(self, *argumentos: str, verificar: bool = True) -> subprocess.CompletedProcess[str]:
        comando = self._comando(argumentos)
        try:
            resultado = subprocess.run(  # noqa: S603 (comando montado internamente)
                comando, capture_output=True, text=True, timeout=TIMEOUT_COMANDO_S, check=False
            )
        except subprocess.TimeoutExpired as erro:
            raise ErroClusterPostgres(f"Comando excedeu {TIMEOUT_COMANDO_S}s: {comando}") from erro
        if verificar and resultado.returncode != 0:
            raise ErroClusterPostgres(
                f"Comando falhou ({resultado.returncode}): {comando}\n"
                f"{resultado.stderr.strip()}\n{self.final_do_log()}"
            )
        return resultado

    def final_do_log(self, linhas: int = 30) -> str:
        if not self.log.exists():
            return "(sem log do servidor)"
        conteudo = self.log.read_text(encoding="utf-8", errors="replace").splitlines()
        return "--- final do log do servidor ---\n" + "\n".join(conteudo[-linhas:])

    # --- ciclo de vida --------------------------------------------------

    def iniciar(self) -> None:
        self._rodar(
            str(_executavel(self.binarios, "initdb")),
            "-D", str(self.dados),
            "-U", SUPERUSUARIO,
            "--auth=trust",
            "--encoding=UTF8",
            "--locale=C",
            "--no-instructions",
        )  # fmt: skip
        configuracao = (
            "\n# --- cluster temporário de testes ---\n"
            f"port = {self.porta}\n"
            "listen_addresses = '127.0.0.1'\n"
            "unix_socket_directories = ''\n"
            "max_connections = 60\n"
            "fsync = off\n"
            "synchronous_commit = off\n"
            "full_page_writes = off\n"
        )
        with (self.dados / "postgresql.conf").open("a", encoding="utf-8") as arquivo:
            arquivo.write(configuracao)

        self._rodar(
            str(_executavel(self.binarios, "pg_ctl")),
            "-D", str(self.dados),
            "-l", str(self.log),
            "-w", "-t", "30",
            "start",
        )  # fmt: skip
        self._aguardar_conexao()

    def _aguardar_conexao(self) -> None:
        limite = time.monotonic() + TIMEOUT_CONEXAO_S
        ultimo_erro: Exception | None = None
        while time.monotonic() < limite:
            try:
                with self.conectar() as conexao:
                    conexao.execute("SELECT 1")
                return
            except psycopg.OperationalError as erro:
                ultimo_erro = erro
                time.sleep(0.2)
        raise ErroClusterPostgres(
            f"Servidor não aceitou conexão em {TIMEOUT_CONEXAO_S}s: {ultimo_erro}\n"
            f"{self.final_do_log()}"
        )

    def parar(self) -> None:
        """Para o servidor mantendo os dados (para simular o banco fora do ar)."""
        self._rodar(
            str(_executavel(self.binarios, "pg_ctl")),
            "-D", str(self.dados), "-m", "fast", "-w", "-t", "30", "stop",
        )  # fmt: skip

    def religar(self) -> None:
        """Sobe de novo um servidor parado por ``parar``."""
        self._rodar(
            str(_executavel(self.binarios, "pg_ctl")),
            "-D", str(self.dados), "-l", str(self.log), "-w", "-t", "30", "start",
        )  # fmt: skip
        self._aguardar_conexao()

    def encerrar(self) -> None:
        pg_ctl = str(_executavel(self.binarios, "pg_ctl"))
        if self.dados.exists():
            parada = self._rodar(
                pg_ctl, "-D", str(self.dados), "-m", "fast", "-w", "-t", "30", "stop",
                verificar=False,
            )  # fmt: skip
            if parada.returncode != 0 and porta_em_uso(self.porta):
                self._rodar(
                    pg_ctl, "-D", str(self.dados), "-m", "immediate", "-w", "-t", "30", "stop",
                    verificar=False,
                )  # fmt: skip
        remover_pasta(self.raiz)
        if porta_em_uso(self.porta):
            raise ErroClusterPostgres(f"A porta {self.porta} continua em uso após o encerramento.")


def _preparar_raiz(executar_como: str | None) -> Path:
    raiz = Path(tempfile.mkdtemp(prefix="ap_pg_"))
    if executar_como and os.name == "posix":
        shutil.chown(raiz, user=executar_como)
    return raiz


@contextmanager
def cluster_temporario() -> Iterator[ClusterPostgres]:
    """Cria, inicia e ao final encerra e limpa um cluster PostgreSQL 16."""
    binarios = localizar_binarios()
    executar_como = os.environ.get("AP_PG_EXECUTAR_COMO") or None
    if os.name == "posix" and os.geteuid() == 0 and not executar_como:
        raise ErroClusterPostgres(
            "O PostgreSQL não roda como root. Rode os testes com outro usuário "
            "ou defina AP_PG_EXECUTAR_COMO com um usuário do sistema."
        )

    versao = subprocess.run(  # noqa: S603 (caminho localizado internamente)
        [str(_executavel(binarios, "initdb")), "--version"],
        capture_output=True, text=True, timeout=TIMEOUT_COMANDO_S, check=True,
    ).stdout  # fmt: skip
    principal = extrair_versao_principal(versao)
    if principal != VERSAO_EXIGIDA:
        raise ErroClusterPostgres(
            f"PostgreSQL {VERSAO_EXIGIDA} exigido (D-26); encontrado {principal} em {binarios}."
        )

    cluster = ClusterPostgres(
        binarios=binarios,
        raiz=_preparar_raiz(executar_como),
        porta=porta_livre(),
        executar_como=executar_como,
    )
    try:
        cluster.iniciar()
        yield cluster
    finally:
        cluster.encerrar()
