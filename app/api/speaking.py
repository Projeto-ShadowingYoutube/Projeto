"""Rotas do Speaking Challenge / One Minute Talk.

Todas exigem login (dependência no router). Cada conta só enxerga as próprias baterias: uma de outra conta responde
404, igual a uma que não existe (conferido num lugar só, em _sessao). As regras ficam em services/speaking_*.py;
aqui só a tradução para HTTP.
"""
import tempfile
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import HTMLResponse
from sqlmodel import Session

from app.api.auth import usuario_atual, usuario_opcional
from app.api.llm import exigir_cota
from app.api.paginas import pagina_protegida
from app.db import get_session
from app.erros import ErroDaApi
from app.models import Usuario
from app.models_speaking import SpeakingSession
from app.schemas_speaking import NovaSessao, ResumoSessao, SessaoSpeaking
from app.services import llm, speaking_processamento, speaking_respostas, speaking_sessoes, speaking_transcricao
from app.services.speaking_processamento import LimiteDeReprocessamentos, NaoReprocessavel
from app.services.speaking_respostas import (
    BateriaEncerrada,
    ForaDeOrdem,
    GravacaoGrandeDemais,
    GravacaoIlegivel,
    GravacaoLongaDemais,
    RespostaInexistente,
    RespostaJaEnviada,
)
from app.services.speaking_sessoes import ErroSessao, SemPerguntas

router = APIRouter(prefix="/api/speaking", tags=["speaking"], dependencies=[Depends(usuario_atual)])
# Página HTML (navegação pelo HTMX). Sem login, pagina_protegida leva ao /login?proximo=/speaking.
paginas = APIRouter(default_response_class=HTMLResponse, include_in_schema=False)


@paginas.get("/speaking")
def pagina_speaking(request: Request, usuario: Usuario | None = Depends(usuario_opcional)):
    # Primeiro uso no servidor: o modelo de fala (~40 MB) começa a baixar já, em segundo plano, enquanto a pessoa
    # escolhe, se prepara e grava. Assim ele costuma estar pronto quando a última resposta chega.
    speaking_transcricao.preparar_modelo()
    return pagina_protegida(request, usuario, "speaking.html")

# Exceção do serviço → (status, codigo).
_ERROS = {
    SemPerguntas: (status.HTTP_503_SERVICE_UNAVAILABLE, "sem_perguntas"),
    RespostaInexistente: (status.HTTP_404_NOT_FOUND, "nao_encontrado"),
    BateriaEncerrada: (status.HTTP_409_CONFLICT, "bateria_encerrada"),
    RespostaJaEnviada: (status.HTTP_409_CONFLICT, "resposta_ja_enviada"),
    ForaDeOrdem: (status.HTTP_409_CONFLICT, "fora_de_ordem"),
    GravacaoGrandeDemais: (413, "gravacao_grande_demais"),
    GravacaoIlegivel: (status.HTTP_400_BAD_REQUEST, "gravacao_ilegivel"),
    GravacaoLongaDemais: (status.HTTP_400_BAD_REQUEST, "gravacao_longa_demais"),
    NaoReprocessavel: (status.HTTP_409_CONFLICT, "nao_reprocessavel"),
    LimiteDeReprocessamentos: (status.HTTP_409_CONFLICT, "limite_de_reprocessamentos"),
}


def _erro_da_api(erro: ErroSessao | NaoReprocessavel | LimiteDeReprocessamentos) -> ErroDaApi:
    status_http, codigo = _ERROS[type(erro)]
    return ErroDaApi(status_http, erro.mensagem, codigo=codigo)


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
    speaking_transcricao.preparar_modelo()
    try:
        sessao = speaking_sessoes.criar(session, usuario, dados.quantidade)
    except SemPerguntas as erro:
        raise _erro_da_api(erro) from None
    return speaking_sessoes.visao_completa(session, sessao)


@router.get("/sessions", response_model=list[ResumoSessao])
def listar_sessoes(usuario: Usuario = Depends(usuario_atual), session: Session = Depends(get_session)):
    return speaking_sessoes.historico(session, usuario)


@router.get("/sessions/{sessao_id}", response_model=SessaoSpeaking)
def obter_sessao(sessao: SpeakingSession = Depends(_sessao), session: Session = Depends(get_session)):
    # É esta rota que a tela consulta enquanto a bateria processa: se o processamento foi interrompido (servidor
    # reiniciado), a bateria vai para "erro" aqui, em vez de a tela esperar para sempre.
    speaking_processamento.recuperar_se_interrompida(session, sessao)
    return speaking_sessoes.visao_completa(session, sessao)


# Rota "def" (e não async): o FastAPI a roda numa thread, então ler o arquivo, chamar o FFmpeg e usar o banco não
# bloqueiam o servidor.
@router.post("/sessions/{sessao_id}/answers/{ordem}", response_model=SessaoSpeaking)
def enviar_resposta(
    ordem: int,
    tarefas: BackgroundTasks,
    gravacao: UploadFile = File(description="Áudio gravado pelo navegador (webm/ogg com Opus), até 60 s"),
    sessao: SpeakingSession = Depends(_sessao),
    session: Session = Depends(get_session),
):
    try:
        resposta = speaking_respostas.conferir_envio(session, sessao, ordem)
        # Lê no máximo o limite + 1 byte: dá para responder 413 sem carregar um arquivo enorme na memória.
        dados = gravacao.file.read(speaking_respostas.TAMANHO_MAXIMO + 1)
        if len(dados) > speaking_respostas.TAMANHO_MAXIMO:
            raise GravacaoGrandeDemais()
        # delete=False: no Windows, um NamedTemporaryFile aberto não pode ser aberto por outro processo (o FFmpeg).
        with tempfile.NamedTemporaryFile(suffix=".audio", delete=False) as arquivo:
            arquivo.write(dados)
        try:
            pcm = speaking_respostas.converter(Path(arquivo.name))
        finally:
            Path(arquivo.name).unlink(missing_ok=True)
        if speaking_respostas.registrar(session, sessao, resposta, pcm):
            # Última resposta: transcrição e métricas depois da resposta HTTP (S5), com o engine desta requisição.
            speaking_processamento.agendar(tarefas, session.get_bind(), sessao.id)
    except ErroSessao as erro:
        raise _erro_da_api(erro) from None
    return speaking_sessoes.visao_completa(session, sessao)


# Sem cota (a bateria já gastou a dela ao ser criada); limite de reprocessamentos por bateria (DS7). A IA precisa
# estar configurada: sem ela, reprocessar daria o mesmo erro.
@router.post(
    "/sessions/{sessao_id}/reprocessar", response_model=SessaoSpeaking, status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(exigir_llm_configurada)],
)
def reprocessar_sessao(
    tarefas: BackgroundTasks, sessao: SpeakingSession = Depends(_sessao), session: Session = Depends(get_session),
):
    try:
        speaking_processamento.reprocessar(session, tarefas, sessao)
    except (NaoReprocessavel, LimiteDeReprocessamentos) as erro:
        raise _erro_da_api(erro) from None
    return speaking_sessoes.visao_completa(session, sessao)
