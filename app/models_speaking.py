"""Modelos do Speaking Challenge / One Minute Talk (Membro 2; ver README_MEMBRO2.md).

    Usuario ──1:N──► SpeakingSession ──1:N──► SpeakingAnswer ──N:1──► SpeakingQuestion
                     (a bateria)               (uma por pergunta)      (banco compartilhado, sem dono)

- O dono de tudo é o dono da sessão (usuario_id): as respostas pertencem a ela, como o Card pertence ao Deck.
  Sessão de outra conta responde 404 nas rotas.
- As respostas são criadas junto com a sessão, uma por pergunta sorteada: recarregar a página não sorteia de novo.
  O envio de cada gravação só preenche a linha dela.
- O áudio nunca vai para o banco: fica em dados/speaking/ até ser transcrito. Guardamos a transcrição, os tempos de
  cada palavra (para recalcular as métricas sem o áudio), as métricas e a avaliação, em JSON (como Waveform.peaks).
"""
from pydantic import NaiveDatetime
from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.models import agora

# Estados da sessão (validados no código; o banco não tem CHECK, como no resto do projeto).
EM_ANDAMENTO = "em_andamento"  # gravando as respostas
PROCESSANDO = "processando"    # a última resposta chegou: transcrição, métricas e avaliação em andamento
CONCLUIDA = "concluida"
ERRO = "erro"                  # transcrição ou avaliação falhou; o que já foi feito fica salvo e dá para reprocessar
ABANDONADA = "abandonada"      # a pessoa começou outra bateria sem terminar esta
ESTADOS = (EM_ANDAMENTO, PROCESSANDO, CONCLUIDA, ERRO, ABANDONADA)

# Categorias do banco de perguntas (os textos iniciais estão na migração 0202).
CATEGORIAS = ("pessoal", "opiniao", "descricao")


class SpeakingQuestion(SQLModel, table=True):
    """Pergunta do banco, compartilhada por todos (sem dono). "ativa" aposenta uma pergunta sem apagá-la:
    baterias antigas continuam apontando para ela."""
    __table_args__ = (UniqueConstraint("texto", name="uq_speakingquestion_texto"),)

    id: int | None = Field(default=None, primary_key=True)
    categoria: str = Field(index=True)
    texto: str
    ativa: bool = Field(default=True)


class SpeakingSession(SQLModel, table=True):
    """Uma bateria de perguntas de um usuário. Com 1 pergunta, é o One Minute Talk."""
    id: int | None = Field(default=None, primary_key=True)
    usuario_id: int = Field(foreign_key="usuario.id", index=True)
    quantidade_perguntas: int
    estado: str = Field(default=EM_ANDAMENTO)
    criada_em: NaiveDatetime = Field(default_factory=agora)
    concluida_em: NaiveDatetime | None = None
    erro: str | None = None  # código da falha (ex.: "transcricao_indisponivel", "llm_indisponivel")
    reprocessamentos: int = Field(default=0)  # quantas vezes a pessoa pediu "tentar de novo" (limite: DS7, S6)

    # Avaliação da bateria pela IA (preenchidos no S6).
    resumo: str | None = None
    # Quem gerou a avaliação: permite comparar avaliações depois que o prompt ou o modelo mudarem.
    modelo_llm: str | None = None
    versao_prompt: int | None = None


class SpeakingAnswer(SQLModel, table=True):
    """A resposta a uma pergunta da bateria. Criada vazia junto com a sessão; preenchida no envio e no processamento."""
    __table_args__ = (UniqueConstraint("sessao_id", "ordem", name="uq_speakinganswer_sessao_ordem"),)

    id: int | None = Field(default=None, primary_key=True)
    sessao_id: int = Field(foreign_key="speakingsession.id", index=True)
    pergunta_id: int = Field(foreign_key="speakingquestion.id", index=True)
    ordem: int  # 1, 2, ... (posição na bateria)

    enviada_em: NaiveDatetime | None = None
    duracao_gravacao: float | None = None  # segundos, medidos no servidor

    transcricao: str | None = None
    # [[palavra, inicio, fim], ...] do Vosk: as métricas podem ser recalculadas sem o áudio.
    palavras: list | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    # {"duracao": ..., "palavras_por_minuto": ..., "pausas": ..., ...} (S2)
    metricas: dict | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    # {"fluencia": {"nota", "comentario"}, "clareza": {...}, "conteudo": {...}} (S6)
    avaliacao: dict | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    nota_geral: float | None = None  # média das três notas, calculada pelo servidor
