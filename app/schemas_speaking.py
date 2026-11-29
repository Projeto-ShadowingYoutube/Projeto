"""Schemas (Pydantic) de entrada e saída da API do Speaking (Membro 2; ver README_MEMBRO2.md, seção "API")."""
from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime

QUANTIDADE_MINIMA = 1   # 1 = One Minute Talk
QUANTIDADE_MAXIMA = 10


class NovaSessao(BaseModel):
    """Corpo de POST /api/speaking/sessions. Campos além de "quantidade" → 422 (o resto é decidido pelo servidor).
    strict: "3", 2.5 e true não viram número."""
    model_config = ConfigDict(extra="forbid")

    quantidade: int = Field(ge=QUANTIDADE_MINIMA, le=QUANTIDADE_MAXIMA, strict=True)


class PerguntaSpeaking(BaseModel):
    id: int
    categoria: str
    texto: str


class RespostaSpeaking(BaseModel):
    ordem: int
    pergunta: PerguntaSpeaking
    enviada: bool
    duracao_gravacao: float | None
    transcricao: str | None
    metricas: dict | None
    avaliacao: dict | None
    nota_geral: float | None


class SessaoSpeaking(BaseModel):
    """Uma bateria completa (POST e GET /sessions/{id})."""
    id: int
    estado: str
    quantidade_perguntas: int
    one_minute_talk: bool
    criada_em: NaiveDatetime
    concluida_em: NaiveDatetime | None
    erro: str | None
    resumo: str | None
    proxima_ordem: int | None  # a próxima pergunta a responder (None: todas enviadas ou bateria encerrada)
    reprocessamentos_restantes: int  # quantas vezes ainda dá para pedir "tentar de novo" (DS7)
    pode_reprocessar: bool  # em "erro", com reprocessamentos restantes e um erro que reprocessar resolve
    respostas: list[RespostaSpeaking]


class ResumoSessao(BaseModel):
    """Uma linha do histórico (GET /sessions)."""
    id: int
    estado: str
    quantidade_perguntas: int
    one_minute_talk: bool
    criada_em: NaiveDatetime
    concluida_em: NaiveDatetime | None
    nota_geral: float | None  # média das notas das respostas avaliadas (None enquanto não há avaliação)
