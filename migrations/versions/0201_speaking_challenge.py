"""Speaking Challenge / One Minute Talk (Membro 2, S1): esquema das três tabelas.

Revisão: 0201
Anterior: 0006
Criada em: 2026-11-28

- speakingquestion: banco de perguntas, compartilhado (sem dono). Os textos iniciais vêm na migração de dados 0202.
- speakingsession: a bateria de um usuário (dono: usuario_id), com o estado do processamento.
- speakinganswer: uma linha por pergunta da bateria (UNIQUE sessao_id + ordem). O áudio não vai para o banco.

FKs e UNIQUEs com nome explícito: o autogenerate as cria sem nome, e o downgrade quebra (ver a 0003).
Faixa do Membro 2 (02xx), partindo da 0006: na integração, o Membro 4 junta as cabeças com "alembic merge".
"""
from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "0201"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "speakingquestion",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("categoria", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("texto", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("ativa", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("texto", name="uq_speakingquestion_texto"),
    )
    op.create_index("ix_speakingquestion_categoria", "speakingquestion", ["categoria"], unique=False)

    op.create_table(
        "speakingsession",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("usuario_id", sa.Integer(), nullable=False),
        sa.Column("quantidade_perguntas", sa.Integer(), nullable=False),
        sa.Column("estado", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("criada_em", sa.DateTime(), nullable=False),
        sa.Column("concluida_em", sa.DateTime(), nullable=True),
        sa.Column("erro", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("resumo", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("modelo_llm", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("versao_prompt", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["usuario_id"], ["usuario.id"], name="fk_speakingsession_usuario_id_usuario"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_speakingsession_usuario_id", "speakingsession", ["usuario_id"], unique=False)

    op.create_table(
        "speakinganswer",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sessao_id", sa.Integer(), nullable=False),
        sa.Column("pergunta_id", sa.Integer(), nullable=False),
        sa.Column("ordem", sa.Integer(), nullable=False),
        sa.Column("enviada_em", sa.DateTime(), nullable=True),
        sa.Column("duracao_gravacao", sa.Float(), nullable=True),
        sa.Column("transcricao", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("palavras", sa.JSON(), nullable=True),
        sa.Column("metricas", sa.JSON(), nullable=True),
        sa.Column("avaliacao", sa.JSON(), nullable=True),
        sa.Column("nota_geral", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(
            ["sessao_id"], ["speakingsession.id"], name="fk_speakinganswer_sessao_id_speakingsession",
        ),
        sa.ForeignKeyConstraint(
            ["pergunta_id"], ["speakingquestion.id"], name="fk_speakinganswer_pergunta_id_speakingquestion",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("sessao_id", "ordem", name="uq_speakinganswer_sessao_ordem"),
    )
    op.create_index("ix_speakinganswer_sessao_id", "speakinganswer", ["sessao_id"], unique=False)
    op.create_index("ix_speakinganswer_pergunta_id", "speakinganswer", ["pergunta_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_speakinganswer_pergunta_id", table_name="speakinganswer")
    op.drop_index("ix_speakinganswer_sessao_id", table_name="speakinganswer")
    op.drop_table("speakinganswer")
    op.drop_index("ix_speakingsession_usuario_id", table_name="speakingsession")
    op.drop_table("speakingsession")
    op.drop_index("ix_speakingquestion_categoria", table_name="speakingquestion")
    op.drop_table("speakingquestion")
