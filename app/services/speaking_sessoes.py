"""Regras da bateria do Speaking (Membro 2, S3/S4): criar com sorteio, listar e montar a visão completa.

Sem FastAPI: as rotas (app/api/speaking.py) só traduzem as exceções daqui para HTTP.
"""
from sqlalchemy import func
from sqlmodel import Session, select

from app.models import Usuario
from app.models_speaking import (
    ABANDONADA,
    EM_ANDAMENTO,
    ERRO,
    PROCESSANDO,
    SpeakingAnswer,
    SpeakingQuestion,
    SpeakingSession,
)
from app.services import speaking_arquivos, speaking_processamento


class ErroSessao(Exception):
    mensagem = "Não foi possível concluir a operação."

    def __init__(self, mensagem: str | None = None):
        self.mensagem = mensagem or self.mensagem
        super().__init__(self.mensagem)


class SemPerguntas(ErroSessao):
    mensagem = "Não há perguntas suficientes cadastradas para esta bateria. Tente com menos perguntas."


def abandonar_em_andamento(session: Session, usuario: Usuario) -> list[SpeakingSession]:
    """Marca como "abandonada" as baterias em andamento da conta (DS5). Não faz commit. Devolve as afetadas."""
    abertas = session.exec(
        select(SpeakingSession).where(SpeakingSession.usuario_id == usuario.id,
                                      SpeakingSession.estado == EM_ANDAMENTO)
    ).all()
    for sessao in abertas:
        sessao.estado = ABANDONADA
        session.add(sessao)
    return list(abertas)


def sortear_perguntas(session: Session, quantidade: int) -> list[SpeakingQuestion]:
    """`quantidade` perguntas ativas e distintas, em ordem aleatória (func.random funciona no SQLite e no Postgres)."""
    perguntas = session.exec(
        select(SpeakingQuestion).where(SpeakingQuestion.ativa).order_by(func.random()).limit(quantidade)
    ).all()
    if len(perguntas) < quantidade:
        raise SemPerguntas()
    return list(perguntas)


def criar(session: Session, usuario: Usuario, quantidade: int) -> SpeakingSession:
    """Nova bateria com `quantidade` perguntas sorteadas (1 = One Minute Talk). Cria a sessão e uma resposta vazia
    por pergunta, numa transação só: as perguntas ficam fixas mesmo que a página seja recarregada."""
    perguntas = sortear_perguntas(session, quantidade)
    abandonadas = [antiga.id for antiga in abandonar_em_andamento(session, usuario)]
    sessao = SpeakingSession(usuario_id=usuario.id, quantidade_perguntas=quantidade)
    session.add(sessao)
    session.flush()  # gera o id da sessão para as respostas
    session.add_all([
        SpeakingAnswer(sessao_id=sessao.id, pergunta_id=pergunta.id, ordem=ordem)
        for ordem, pergunta in enumerate(perguntas, start=1)
    ])
    session.commit()
    for sessao_id in abandonadas:  # só depois do commit: se algo falhar antes, os áudios continuam lá
        speaking_arquivos.apagar_sessao(sessao_id)
    session.refresh(sessao)
    return sessao


def respostas_da_sessao(session: Session, sessao: SpeakingSession) -> list[tuple[SpeakingAnswer, SpeakingQuestion]]:
    return list(session.exec(
        select(SpeakingAnswer, SpeakingQuestion)
        .join(SpeakingQuestion, SpeakingQuestion.id == SpeakingAnswer.pergunta_id)
        .where(SpeakingAnswer.sessao_id == sessao.id)
        .order_by(SpeakingAnswer.ordem)
    ).all())


def _media(notas: list[float | None]) -> float | None:
    avaliadas = [nota for nota in notas if nota is not None]
    return round(sum(avaliadas) / len(avaliadas), 1) if avaliadas else None


def visao_completa(session: Session, sessao: SpeakingSession) -> dict:
    """A bateria com perguntas e respostas, no formato de schemas_speaking.SessaoSpeaking."""
    pares = respostas_da_sessao(session, sessao)
    pendentes = [resposta.ordem for resposta, _ in pares if resposta.enviada_em is None]
    restantes = max(0, speaking_processamento.MAX_REPROCESSAMENTOS - sessao.reprocessamentos)
    return {
        "id": sessao.id,
        "estado": sessao.estado,
        "quantidade_perguntas": sessao.quantidade_perguntas,
        "one_minute_talk": sessao.quantidade_perguntas == 1,
        "criada_em": sessao.criada_em,
        "concluida_em": sessao.concluida_em,
        "erro": sessao.erro,
        "resumo": sessao.resumo,
        "proxima_ordem": pendentes[0] if pendentes and sessao.estado == EM_ANDAMENTO else None,
        "reprocessamentos_restantes": restantes,
        "pode_reprocessar": (sessao.estado == ERRO and sessao.erro not in speaking_processamento.NAO_REPROCESSAVEIS
                             and restantes > 0),
        "andamento": speaking_processamento.andamento(sessao.id) if sessao.estado == PROCESSANDO else None,
        "respostas": [
            {
                "ordem": resposta.ordem,
                "pergunta": {"id": pergunta.id, "categoria": pergunta.categoria, "texto": pergunta.texto},
                "enviada": resposta.enviada_em is not None,
                "duracao_gravacao": resposta.duracao_gravacao,
                "transcricao": resposta.transcricao,
                "metricas": resposta.metricas,
                "avaliacao": resposta.avaliacao,
                "nota_geral": resposta.nota_geral,
            }
            for resposta, pergunta in pares
        ],
    }


def historico(session: Session, usuario: Usuario) -> list[dict]:
    """As baterias da conta, da mais recente para a mais antiga, no formato de schemas_speaking.ResumoSessao."""
    sessoes = session.exec(
        select(SpeakingSession).where(SpeakingSession.usuario_id == usuario.id)
        .order_by(SpeakingSession.criada_em.desc(), SpeakingSession.id.desc())
    ).all()
    notas: dict[int, list] = {}
    if sessoes:
        for sessao_id, nota in session.exec(
            select(SpeakingAnswer.sessao_id, SpeakingAnswer.nota_geral)
            .where(SpeakingAnswer.sessao_id.in_([s.id for s in sessoes]))
        ).all():
            notas.setdefault(sessao_id, []).append(nota)
    return [
        {
            "id": sessao.id,
            "estado": sessao.estado,
            "quantidade_perguntas": sessao.quantidade_perguntas,
            "one_minute_talk": sessao.quantidade_perguntas == 1,
            "criada_em": sessao.criada_em,
            "concluida_em": sessao.concluida_em,
            "nota_geral": _media(notas.get(sessao.id, [])),
        }
        for sessao in sessoes
    ]
