"""Speaking Challenge (Membro 2, S1): perguntas iniciais (migração de DADOS; o esquema está na 0201).

Revisão: 0202
Anterior: 0201
Criada em: 2026-11-28

30 perguntas originais de conversação (10 por categoria), no estilo da parte oral do IELTS/TOEFL, escritas para o
projeto. Cada uma cabe numa resposta de até 1 minuto. Os textos ficam escritos AQUI, sem importar nada do serviço:
uma migração precisa dar sempre o mesmo resultado, mesmo que o código mude depois.

Downgrade: apaga só estas 30 perguntas (pelo texto exato). Se alguma bateria já usar uma delas, para sem alterar
nada: apagar a pergunta quebraria o histórico da pessoa (mesmo padrão da 0003).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.migrar import BancoIncompativel

revision: str = "0202"
down_revision: str | None = "0201"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Cópia mínima da tabela (só o que esta migração usa), independente de app/models_speaking.py.
_perguntas = sa.table(
    "speakingquestion",
    sa.column("id", sa.Integer),
    sa.column("categoria", sa.String),
    sa.column("texto", sa.String),
    sa.column("ativa", sa.Boolean),
)

PERGUNTAS = {
    "pessoal": [
        "Describe a typical weekend for you.",
        "Talk about a hobby you enjoy and how you started it.",
        "Describe your hometown and what you like about it.",
        "Talk about a person who has influenced your life.",
        "Describe your favorite meal and when you usually eat it.",
        "Talk about a skill you would like to learn and why.",
        "Describe a memorable trip you have taken.",
        "Talk about how you usually study or learn new things.",
        "Describe a book, movie or series you enjoyed recently.",
        "Talk about your daily routine on a working or school day.",
    ],
    "opiniao": [
        "Do you think people rely too much on their phones? Why?",
        "Is it better to live in a big city or in a small town? Explain your opinion.",
        "Should students be required to learn a foreign language at school? Why or why not?",
        "Do you prefer studying alone or in a group? Why?",
        "Is it important to have a university degree to be successful? Explain.",
        "Do you think working from home is better than working in an office? Why?",
        "Should people spend more money on experiences or on things? Explain your choice.",
        "Is social media more helpful or more harmful to young people? Why?",
        "Do you think it is a good idea to take a gap year before university? Explain.",
        "Should cities invest more in public transportation or in roads for cars? Why?",
    ],
    "descricao": [
        "Describe a place you would like to visit and explain why.",
        "Describe a festival or celebration that is important in your country.",
        "Describe a useful object you own and how you use it.",
        "Describe your ideal house.",
        "Describe a teacher you remember well and why.",
        "Describe a park or natural place you like to go to.",
        "Describe a difficult decision you made and what happened.",
        "Describe a piece of technology that changed the way you live.",
        "Describe a time when you helped someone.",
        "Describe a job you would like to have in the future and explain why.",
    ],
}


def _textos() -> list[str]:
    return [texto for textos in PERGUNTAS.values() for texto in textos]


def upgrade() -> None:
    op.bulk_insert(
        _perguntas,
        [{"categoria": categoria, "texto": texto, "ativa": True}
         for categoria, textos in PERGUNTAS.items() for texto in textos],
    )


def downgrade() -> None:
    conexao = op.get_bind()
    em_uso = conexao.execute(
        sa.text(
            "SELECT COUNT(*) FROM speakinganswer JOIN speakingquestion "
            "ON speakingquestion.id = speakinganswer.pergunta_id WHERE speakingquestion.texto IN :textos"
        ).bindparams(sa.bindparam("textos", expanding=True)),
        {"textos": _textos()},
    ).scalar()
    if em_uso:
        raise BancoIncompativel(
            f"Existem {em_uso} resposta(s) do Speaking usando as perguntas iniciais. Esta migração não apaga perguntas "
            "em uso: apague essas baterias antes (faça backup) ou não desça desta versão."
        )
    op.execute(_perguntas.delete().where(_perguntas.c.texto.in_(_textos())))
