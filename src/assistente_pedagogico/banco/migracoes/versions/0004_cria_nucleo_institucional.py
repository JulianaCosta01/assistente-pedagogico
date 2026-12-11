"""Cria o núcleo institucional com isolamento por chaves compostas (D-04).

Toda tabela filha carrega ``instituicao_id`` e referencia o pai por
``(pai_id, instituicao_id)``: o banco recusa qualquer referência entre
instituições diferentes. Todas as tabelas são de estado e recebem fencing e
bloqueio de TRUNCATE. O serviço tem SELECT, INSERT e UPDATE, sem DELETE
(registros são desativados, não apagados).

``atendimento`` é PROVISÓRIA (D-08): a cardinalidade com turmas será validada
com a grade real da Escola B.

Revisão: 0004
Anterior: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

TABELAS = (
    "instituicao",
    "periodo_letivo",
    "atribuicao",
    "turma",
    "disciplina",
    "atendimento",
)


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE principal.instituicao (
            id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            nome       text        NOT NULL CHECK (btrim(nome) <> ''),
            apelido    text        NOT NULL UNIQUE CHECK (btrim(apelido) <> ''),
            ativa      boolean     NOT NULL DEFAULT true,
            criada_em  timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE principal.periodo_letivo (
            id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            instituicao_id bigint   NOT NULL REFERENCES principal.instituicao (id),
            ano            smallint NOT NULL CHECK (ano BETWEEN 2000 AND 2100),
            inicio         date     NOT NULL,
            fim            date     NOT NULL,
            CHECK (fim > inicio),
            UNIQUE (instituicao_id, ano),
            UNIQUE (id, instituicao_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE principal.atribuicao (
            id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            instituicao_id    bigint NOT NULL,
            periodo_letivo_id bigint NOT NULL,
            funcao            text   NOT NULL CHECK (funcao IN ('regente', 'planejamento')),
            vigencia_inicio   date   NOT NULL,
            vigencia_fim      date,
            CHECK (vigencia_fim IS NULL OR vigencia_fim >= vigencia_inicio),
            FOREIGN KEY (periodo_letivo_id, instituicao_id)
                REFERENCES principal.periodo_letivo (id, instituicao_id),
            UNIQUE (id, instituicao_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE principal.turma (
            id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            instituicao_id    bigint NOT NULL,
            periodo_letivo_id bigint NOT NULL,
            nome              text   NOT NULL CHECK (btrim(nome) <> ''),
            ano_serie         text   NOT NULL CHECK (btrim(ano_serie) <> ''),
            turno             text   CHECK (turno IN ('manha', 'tarde', 'noite', 'integral')),
            ativa             boolean NOT NULL DEFAULT true,
            FOREIGN KEY (periodo_letivo_id, instituicao_id)
                REFERENCES principal.periodo_letivo (id, instituicao_id),
            UNIQUE (instituicao_id, periodo_letivo_id, nome),
            UNIQUE (id, instituicao_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE principal.disciplina (
            id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            instituicao_id  bigint NOT NULL REFERENCES principal.instituicao (id),
            nome            text   NOT NULL CHECK (btrim(nome) <> ''),
            componente_bncc text,
            ativa           boolean NOT NULL DEFAULT true,
            UNIQUE (instituicao_id, nome),
            UNIQUE (id, instituicao_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE principal.atendimento (
            id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            instituicao_id  bigint   NOT NULL,
            atribuicao_id   bigint   NOT NULL,
            turma_id        bigint   NOT NULL,
            disciplina_id   bigint   NOT NULL,
            dia_semana      smallint NOT NULL CHECK (dia_semana BETWEEN 1 AND 7),
            inicio          time     NOT NULL,
            fim             time     NOT NULL,
            vigencia_inicio date     NOT NULL,
            vigencia_fim    date,
            CHECK (fim > inicio),
            CHECK (vigencia_fim IS NULL OR vigencia_fim >= vigencia_inicio),
            FOREIGN KEY (atribuicao_id, instituicao_id)
                REFERENCES principal.atribuicao (id, instituicao_id),
            FOREIGN KEY (turma_id, instituicao_id)
                REFERENCES principal.turma (id, instituicao_id),
            FOREIGN KEY (disciplina_id, instituicao_id)
                REFERENCES principal.disciplina (id, instituicao_id)
        )
        """
    )
    op.execute(
        "COMMENT ON TABLE principal.atendimento IS "
        "'PROVISÓRIA (D-08): cardinalidade com turmas a validar com a grade real da Escola B. "
        "dia_semana segue ISO 8601 (1 = segunda-feira).'"
    )

    for tabela in TABELAS:
        op.execute(f"REVOKE ALL ON principal.{tabela} FROM PUBLIC")
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON principal.{tabela} TO app_assistente")
        op.execute(f"SELECT principal.proteger_tabela_estado('principal.{tabela}')")


def downgrade() -> None:
    for tabela in reversed(TABELAS):
        op.execute(f"DROP TABLE principal.{tabela}")
