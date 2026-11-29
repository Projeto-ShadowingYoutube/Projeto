"""Junção das migrações das features Reading, Speaking e Writing (integração do Membro 4).

Revisão: 0007
Anterior: 0102 (Reading), 0203 (Speaking), 0302 (Writing)
Criada em: 2026-11-28

As três features partem da 0006 e cada uma tem a sua cadeia (0101→0102, 0201→0203, 0301→0302). Depois do merge
ficam três cabeças, e o Alembic não sabe para qual subir. Esta migração só junta as três numa cabeça única: não
muda o esquema (upgrade e downgrade vazios).
"""
from collections.abc import Sequence

revision: str = "0007"
down_revision: str | Sequence[str] | None = ("0102", "0203", "0302")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
