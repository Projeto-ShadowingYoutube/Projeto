"""Envio das respostas do Speaking (Membro 2, S4): regras de ordem e estado, duração medida no servidor e gravação.

Sem FastAPI: a rota (app/api/speaking.py) lê o arquivo, chama estas funções e traduz as exceções para HTTP.
Funções bloqueantes (FFmpeg, disco, banco): a rota é "def", e o FastAPI a roda numa thread.
"""
from pathlib import Path

from sqlalchemy import func, update
from sqlmodel import Session, select

from app.models import agora
from app.models_speaking import EM_ANDAMENTO, PROCESSANDO, SpeakingAnswer, SpeakingSession
from app.services import speaking_arquivos, speaking_transcricao
from app.services.speaking_metricas import LIMITE_RESPOSTA
from app.services.speaking_sessoes import ErroSessao

TAMANHO_MAXIMO = 5 * 1024 * 1024  # bytes (60 s de Opus ficam bem abaixo de 1 MB)
TOLERANCIA_DURACAO = 2  # segundos além dos 60: atraso entre o timer da tela parar e o gravador fechar
DURACAO_MAXIMA = LIMITE_RESPOSTA + TOLERANCIA_DURACAO


class RespostaInexistente(ErroSessao):
    mensagem = "Esta pergunta não existe nesta bateria."


class BateriaEncerrada(ErroSessao):
    mensagem = "Esta bateria não está mais recebendo respostas."


class RespostaJaEnviada(ErroSessao):
    mensagem = "A resposta a esta pergunta já foi enviada."


class ForaDeOrdem(ErroSessao):
    mensagem = "Responda as perguntas na ordem da bateria."


class GravacaoGrandeDemais(ErroSessao):
    mensagem = "A gravação é grande demais."


class GravacaoLongaDemais(ErroSessao):
    mensagem = f"A gravação passou do limite de {LIMITE_RESPOSTA} segundos."


class GravacaoIlegivel(ErroSessao):
    mensagem = "Não foi possível ler a gravação enviada."


def conferir_envio(session: Session, sessao: SpeakingSession, ordem: int) -> SpeakingAnswer:
    """A resposta `ordem` pode ser enviada agora? Devolve a linha dela ou lança o erro do motivo."""
    resposta = session.exec(
        select(SpeakingAnswer).where(SpeakingAnswer.sessao_id == sessao.id, SpeakingAnswer.ordem == ordem)
    ).first()
    if resposta is None:
        raise RespostaInexistente()
    if sessao.estado != EM_ANDAMENTO:
        raise BateriaEncerrada()
    if resposta.enviada_em is not None:
        raise RespostaJaEnviada()
    anterior_pendente = session.exec(
        select(SpeakingAnswer.id).where(
            SpeakingAnswer.sessao_id == sessao.id, SpeakingAnswer.ordem < ordem, SpeakingAnswer.enviada_em.is_(None),
        )
    ).first()
    if anterior_pendente is not None:
        raise ForaDeOrdem()
    return resposta


def converter(caminho: Path) -> bytes:
    """O arquivo enviado como PCM, dentro do limite de duração (medido no servidor, não pelo timer da tela)."""
    try:
        pcm = speaking_transcricao.pcm_da_gravacao(caminho)
    except speaking_transcricao.GravacaoIlegivel:
        raise GravacaoIlegivel() from None
    if speaking_transcricao.duracao(pcm) > DURACAO_MAXIMA:
        raise GravacaoLongaDemais()
    return pcm


def registrar(session: Session, sessao: SpeakingSession, resposta: SpeakingAnswer, pcm: bytes) -> bool:
    """Guarda o áudio e marca a resposta como enviada. Na última resposta, a bateria vai para "processando".
    Devolve True se foi ESTA chamada que passou a bateria para "processando" (só ela agenda o processamento, S5).

    UPDATEs condicionais: se duas requisições enviarem a mesma resposta ao mesmo tempo, só uma grava; a outra
    recebe RespostaJaEnviada e o arquivo temporário dela é descartado (o áudio de quem ganhou fica intacto).
    """
    temporario = speaking_arquivos.gravar_temporario(sessao.id, pcm)
    try:
        marcada = session.exec(
            update(SpeakingAnswer)
            .where(SpeakingAnswer.id == resposta.id, SpeakingAnswer.enviada_em.is_(None))
            .values(enviada_em=agora(), duracao_gravacao=round(speaking_transcricao.duracao(pcm), 2))
        )
        if marcada.rowcount != 1:
            raise RespostaJaEnviada()
        pendentes = session.exec(
            select(func.count()).select_from(SpeakingAnswer)
            .where(SpeakingAnswer.sessao_id == sessao.id, SpeakingAnswer.enviada_em.is_(None))
        ).one()
        iniciou_processamento = False
        if pendentes == 0:
            mudou = session.exec(
                update(SpeakingSession)
                .where(SpeakingSession.id == sessao.id, SpeakingSession.estado == EM_ANDAMENTO)
                .values(estado=PROCESSANDO)
            )
            iniciou_processamento = mudou.rowcount == 1
        speaking_arquivos.publicar(temporario, sessao.id, resposta.ordem)
        session.commit()
    except BaseException:
        session.rollback()
        speaking_arquivos.descartar(temporario)
        raise
    session.refresh(sessao)
    return iniciou_processamento
