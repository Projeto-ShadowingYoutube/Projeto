"""Reading Challenge: contador de novas correções ("tentar corrigir de novo").

Revisão: 0008
Anterior: 0007
Criada em: 2026-11-29

Cada nova correção das respostas abertas chama a LLM sem gastar a cota diária. Para limitar isso (no máximo 3 por
desafio, como no Writing e no Speaking), o desafio guarda quantas vezes a correção foi pedida de novo.

Uma coluna nova com valor padrão no próprio banco (server_default 0): os desafios que já existem ficam com 0, sem
migração de dados (mesmo padrão da 0203).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("readingchallenge") as batch_op:
        batch_op.add_column(sa.Column("reavaliacoes", sa.Integer(), nullable=False, server_default=sa.text("0")))


def downgrade() -> None:
    with op.batch_alter_table("readingchallenge") as batch_op:
        batch_op.drop_column("reavaliacoes")
