"""Rotas do Speaking Challenge / One Minute Talk (Membro 2; ver README_MEMBRO2.md, seção "API").

Todas exigem login (dependência no router). Cada conta só enxerga as próprias baterias: uma de outra conta responde
404, igual a uma que não existe (conferido num lugar só, em _sessao). As regras ficam em services/speaking_*.py;
aqui só a tradução para HTTP.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session

from app.api.auth import usuario_atual
from app.api.llm import exigir_cota
from app.db import get_session
from app.erros import ErroDaApi
from app.models import Usuario
from app.models_speaking import SpeakingSession
from app.schemas_speaking import NovaSessao, ResumoSessao, SessaoSpeaking
from app.services import llm, speaking_sessoes
from app.services.speaking_sessoes import SemPerguntas

router = APIRouter(prefix="/api/speaking", tags=["speaking"], dependencies=[Depends(usuario_atual)])


def exigir_llm_configurada() -> None:
    """Sem a IA configurada, a bateria terminaria sem avaliação: recusa ANTES de gastar a cota (503 padrão da base)."""
    if not llm.configurada():
        raise llm.LLMNaoConfigurada()


def _sessao(
    sessao_id: int, usuario: Usuario = Depends(usuario_atual), session: Session = Depends(get_session),
) -> SpeakingSession:
    sessao = session.get(SpeakingSession, sessao_id)
    if not sessao or sessao.usuario_id != usuario.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bateria não encontrada.")
    return sessao


# A ordem importa: o FastAPI resolve as dependências na ordem da lista. Primeiro a IA configurada, depois a cota:
# um servidor sem chave responde 503 sem gastar o desafio da pessoa.
@router.post(
    "/sessions", response_model=SessaoSpeaking, status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(exigir_llm_configurada), Depends(exigir_cota("speaking"))],
)
def criar_sessao(
    dados: NovaSessao, usuario: Usuario = Depends(usuario_atual), session: Session = Depends(get_session),
):
    try:
        sessao = speaking_sessoes.criar(session, usuario, dados.quantidade)
    except SemPerguntas as erro:
        raise ErroDaApi(status.HTTP_503_SERVICE_UNAVAILABLE, erro.mensagem, codigo="sem_perguntas") from None
    return speaking_sessoes.visao_completa(session, sessao)


@router.get("/sessions", response_model=list[ResumoSessao])
def listar_sessoes(usuario: Usuario = Depends(usuario_atual), session: Session = Depends(get_session)):
    return speaking_sessoes.historico(session, usuario)


@router.get("/sessions/{sessao_id}", response_model=SessaoSpeaking)
def obter_sessao(sessao: SpeakingSession = Depends(_sessao), session: Session = Depends(get_session)):
    return speaking_sessoes.visao_completa(session, sessao)
