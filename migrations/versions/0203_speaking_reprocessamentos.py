"""Speaking Challenge (Membro 2, S6): contador de reprocessamentos da bateria.

Revisão: 0203
Anterior: 0202
Criada em: 2026-11-28

Reprocessar uma bateria com erro pode chamar a LLM sem gastar a cota diária. Para limitar isso (no máximo 3 por
bateria, decisão DS7 do README_MEMBRO2.md), a bateria guarda quantas vezes foi reprocessada.

Uma coluna nova com valor padrão no próprio banco (server_default 0): as baterias que já existem ficam com 0, sem
migração de dados (mesmo padrão da 0006).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0203"
down_revision: str | None = "0202"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("speakingsession") as batch_op:
        batch_op.add_column(sa.Column("reprocessamentos", sa.Integer(), nullable=False, server_default=sa.text("0")))


def downgrade() -> None:
    with op.batch_alter_table("speakingsession") as batch_op:
        batch_op.drop_column("reprocessamentos")
