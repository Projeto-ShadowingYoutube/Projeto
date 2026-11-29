"""Processamento da bateria do Speaking depois da última resposta (Membro 2, S5).

    POST da última resposta ─► "processando" ─► agendar() ─► [depois da resposta HTTP] processar():
        para cada resposta ainda sem transcrição: <ordem>.pcm ─► Vosk (no máximo 2 ao mesmo tempo) ─► métricas
        ─► commit por resposta ─► apaga os áudios ─► avaliação pela LLM (S6) ─► "concluida"
    Falha na transcrição: "erro" + código (os áudios ficam). Falha da LLM: "erro" + código da LLM (transcrições
    ficam). Nunca fica preso em "processando". reprocessar() (S6) põe de volta em "processando" e retoma.

- Roda com o BackgroundTasks do FastAPI (DT1): depois da resposta HTTP, numa thread. Abre a PRÓPRIA sessão do banco,
  com o engine da requisição que agendou (nos testes, o banco de teste; em produção, o do app).
- "Em execução" fica em memória (como os downloads e a cota da base): exige um processo só (pendência do B16).
  Se o servidor reiniciar no meio, a bateria fica "processando" sem ninguém processando: recuperar_se_interrompida()
  a passa para "erro" quando alguém a consulta.
"""
import logging
import threading
import time
from datetime import timedelta

from fastapi import BackgroundTasks
from sqlalchemy import func, update
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app.models import agora
from app.models_speaking import CONCLUIDA, ERRO, PROCESSANDO, SpeakingAnswer, SpeakingSession
from app.services import llm, speaking_arquivos, speaking_llm, speaking_metricas, speaking_transcricao

logger = logging.getLogger("uvicorn.error")

TRANSCRICOES_SIMULTANEAS = 2  # a transcrição usa CPU: ~4,2 s por resposta de 60 s (medido na Fase 0)
CARENCIA_INTERRUPCAO = timedelta(seconds=30)  # tempo até uma bateria "processando" sem tarefa ser dada como presa

# Códigos de erro gravados em SpeakingSession.erro.
TRANSCRICAO_INDISPONIVEL = "transcricao_indisponivel"
AUDIO_INDISPONIVEL = "audio_indisponivel"
ERRO_INTERNO = "erro_interno"
PROCESSAMENTO_INTERROMPIDO = "processamento_interrompido"

_semaforo = threading.Semaphore(TRANSCRICOES_SIMULTANEAS)
_em_execucao: set[int] = set()
_cadeado = threading.Lock()

# Etapa de cada bateria em execução, para a tela mostrar o que está acontecendo (em memória, como _em_execucao).
NA_FILA = "na_fila"
PREPARANDO_RECONHECIMENTO = "preparando_reconhecimento"  # baixando o modelo do Vosk (primeiro uso no servidor)
TRANSCREVENDO = "transcrevendo"
AVALIANDO = "avaliando"
_andamento: dict[int, dict] = {}


def _marcar(sessao_id: int, etapa: str, **detalhes) -> None:
    """Registra a etapa da bateria. Só reinicia o relógio da etapa quando ela muda (o progresso não o reinicia)."""
    agora_ = time.monotonic()
    with _cadeado:
        anterior = _andamento.get(sessao_id)
        mudou = anterior is None or anterior["etapa"] != etapa or anterior.get("atual") != detalhes.get("atual")
        _andamento[sessao_id] = {
            "etapa": etapa,
            "inicio": anterior["inicio"] if anterior else agora_,
            "desde": agora_ if mudou else anterior["desde"],
            **detalhes,
        }


def andamento(sessao_id: int) -> dict | None:
    """{"etapa", "atual", "total", "percentual", "segundos_na_etapa", "segundos_total"} ou None (não está rodando)."""
    with _cadeado:
        dados = _andamento.get(sessao_id)
        if dados is None or sessao_id not in _em_execucao:
            return None
        dados = dict(dados)
    agora_ = time.monotonic()
    return {
        "etapa": dados["etapa"],
        "atual": dados.get("atual"),
        "total": dados.get("total"),
        "percentual": dados.get("percentual"),
        "segundos_na_etapa": int(agora_ - dados["desde"]),
        "segundos_total": int(agora_ - dados["inicio"]),
    }


class _FalhaNoProcessamento(Exception):
    def __init__(self, codigo: str):
        self.codigo = codigo
        super().__init__(codigo)


def em_execucao(sessao_id: int) -> bool:
    with _cadeado:
        return sessao_id in _em_execucao


def agendar(tarefas: BackgroundTasks, engine: Engine, sessao_id: int) -> None:
    """Marca a bateria como em execução JÁ (antes de a resposta sair) e agenda o processamento para depois dela."""
    with _cadeado:
        _em_execucao.add(sessao_id)
    _marcar(sessao_id, NA_FILA)
    tarefas.add_task(processar, engine, sessao_id)


def processar(engine: Engine, sessao_id: int) -> None:
    """Transcreve as respostas pendentes, calcula as métricas e conclui a bateria. Seguro para chamar de novo:
    respostas já transcritas são puladas (reprocessar retoma de onde parou)."""
    try:
        with Session(engine) as session:
            sessao = session.get(SpeakingSession, sessao_id)
            if sessao is None or sessao.estado != PROCESSANDO:
                return
            try:
                _transcrever_pendentes(session, sessao)
                # Tudo transcrito: o áudio não serve mais (reprocessar a avaliação usa a transcrição salva).
                speaking_arquivos.apagar_sessao(sessao_id)
                _marcar(sessao_id, AVALIANDO)
                speaking_llm.avaliar(session, sessao)  # S6: uma chamada à LLM para a bateria inteira
                _encerrar(session, sessao, CONCLUIDA, None)
            except _FalhaNoProcessamento as falha:
                session.rollback()
                _encerrar(session, sessao, ERRO, falha.codigo)
            except llm.ErroLLM as erro:  # transcrições e métricas já estão salvas: reprocessar refaz só a avaliação
                logger.warning("Speaking: avaliação da bateria %s falhou (%s)", sessao_id, erro.codigo)
                session.rollback()
                _encerrar(session, sessao, ERRO, erro.codigo)
            except Exception:
                logger.exception("Speaking: erro inesperado ao processar a bateria %s", sessao_id)
                session.rollback()
                _encerrar(session, sessao, ERRO, ERRO_INTERNO)
    finally:
        with _cadeado:
            _em_execucao.discard(sessao_id)
            _andamento.pop(sessao_id, None)


def _transcrever_pendentes(session: Session, sessao: SpeakingSession) -> None:
    pendentes = session.exec(
        select(SpeakingAnswer)
        .where(SpeakingAnswer.sessao_id == sessao.id, SpeakingAnswer.transcricao.is_(None))
        .order_by(SpeakingAnswer.ordem)
    ).all()
    if not pendentes:
        return
    # Primeiro uso no servidor: o modelo do Vosk pode ainda estar sendo baixado. Espera (com limite) mostrando o %.
    try:
        speaking_transcricao.esperar_modelo(
            lambda estado: _marcar(sessao.id, PREPARANDO_RECONHECIMENTO, percentual=estado["percentual"]),
        )
    except speaking_transcricao.TranscricaoIndisponivel:
        raise _FalhaNoProcessamento(TRANSCRICAO_INDISPONIVEL) from None
    total = sessao.quantidade_perguntas
    for resposta in pendentes:
        _marcar(sessao.id, TRANSCREVENDO, atual=resposta.ordem, total=total)
        caminho = speaking_arquivos.caminho_da_resposta(sessao.id, resposta.ordem)
        if not caminho.exists():
            raise _FalhaNoProcessamento(AUDIO_INDISPONIVEL)
        pcm = caminho.read_bytes()
        try:
            with _semaforo:
                palavras = speaking_transcricao.transcrever(pcm)
        except speaking_transcricao.TranscricaoIndisponivel:
            raise _FalhaNoProcessamento(TRANSCRICAO_INDISPONIVEL) from None
        resposta.palavras = [[palavra, round(inicio, 2), round(fim, 2)] for palavra, inicio, fim in palavras]
        resposta.transcricao = speaking_transcricao.texto(palavras)
        resposta.metricas = speaking_metricas.calcular(palavras)
        session.add(resposta)
        session.commit()  # por resposta: o que já foi transcrito não se perde se a próxima falhar


def _encerrar(session: Session, sessao: SpeakingSession, estado: str, erro: str | None) -> None:
    sessao.estado = estado
    sessao.erro = erro
    sessao.concluida_em = agora() if estado == CONCLUIDA else None
    session.add(sessao)
    session.commit()


def recuperar_se_interrompida(session: Session, sessao: SpeakingSession) -> None:
    """Bateria "processando" sem tarefa em execução há mais que a carência (ex.: o servidor reiniciou no meio):
    vai para "erro" (processamento_interrompido), para a tela oferecer o reprocessamento em vez de esperar para sempre.
    A carência cobre o instante entre o commit do envio e o agendamento da tarefa."""
    if sessao.estado != PROCESSANDO or em_execucao(sessao.id):
        return
    ultima = session.exec(
        select(func.max(SpeakingAnswer.enviada_em)).where(SpeakingAnswer.sessao_id == sessao.id)
    ).one()
    if ultima is not None and agora() - ultima <= CARENCIA_INTERRUPCAO:
        return
    _encerrar(session, sessao, ERRO, PROCESSAMENTO_INTERROMPIDO)


# --- Reprocessar (S6) ---

MAX_REPROCESSAMENTOS = 3  # DS7: cada reprocessamento pode chamar a LLM sem gastar a cota diária
NAO_REPROCESSAVEIS = {AUDIO_INDISPONIVEL}  # o áudio sumiu: tentar de novo daria o mesmo erro


class NaoReprocessavel(Exception):
    mensagem = "Esta bateria não pode ser processada de novo."


class LimiteDeReprocessamentos(Exception):
    mensagem = f"Esta bateria já foi processada de novo {MAX_REPROCESSAMENTOS} vezes. Comece uma nova bateria."


def reprocessar(session: Session, tarefas: BackgroundTasks, sessao: SpeakingSession) -> None:
    """Põe uma bateria com erro de volta em "processando" e agenda o processamento, que retoma de onde parou
    (transcreve só o que falta e refaz a avaliação). Não gasta a cota diária; limite de MAX_REPROCESSAMENTOS."""
    if sessao.estado != ERRO or sessao.erro in NAO_REPROCESSAVEIS:
        raise NaoReprocessavel()
    if sessao.reprocessamentos >= MAX_REPROCESSAMENTOS:
        raise LimiteDeReprocessamentos()
    # Marca "em execução" ANTES do commit: a última resposta foi enviada há tempo, e uma consulta entre o commit e o
    # agendamento daria a bateria como interrompida (recuperar_se_interrompida).
    with _cadeado:
        _em_execucao.add(sessao.id)
    try:
        # UPDATE condicional: dois cliques ao mesmo tempo não agendam dois processamentos nem contam duas vezes.
        mudou = session.exec(
            update(SpeakingSession)
            .where(SpeakingSession.id == sessao.id, SpeakingSession.estado == ERRO,
                   SpeakingSession.reprocessamentos < MAX_REPROCESSAMENTOS)
            .values(estado=PROCESSANDO, erro=None, reprocessamentos=SpeakingSession.reprocessamentos + 1)
        )
        session.commit()
        if mudou.rowcount != 1:
            raise NaoReprocessavel()
    except BaseException:
        with _cadeado:
            _em_execucao.discard(sessao.id)
        raise
    session.refresh(sessao)
    _marcar(sessao.id, NA_FILA)
    tarefas.add_task(processar, session.get_bind(), sessao.id)
