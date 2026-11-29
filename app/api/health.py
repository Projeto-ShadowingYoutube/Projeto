"""GET /health: o app está de pé? Usado pelo Docker (healthcheck), pela plataforma de deploy e por monitores.

Público (sem login) e fora de /api. Responde 200 quando o banco atende e 503 quando não atende. Nunca expõe a
mensagem do erro, endereços ou chaves: só o que ajuda a diagnosticar (versão do banco, IA configurada, FFmpeg).
"""
import logging
import shutil

from alembic.runtime.migration import MigrationContext
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlmodel import Session

from app.db import get_session
from app.services import llm

logger = logging.getLogger("uvicorn.error")

router = APIRouter(tags=["saúde"])


@router.get("/health")
def saude(session: Session = Depends(get_session)) -> JSONResponse:
    try:
        conexao = session.connection()
        conexao.execute(text("SELECT 1"))
        versao = MigrationContext.configure(conexao).get_current_revision()
    except Exception as erro:  # qualquer falha do banco vira 503, sem detalhes na resposta
        logger.warning("Health: banco indisponível (%s)", type(erro).__name__)
        return JSONResponse({"status": "indisponivel", "banco": "erro"}, status_code=503)
    return JSONResponse({
        "status": "ok",
        "banco": "ok",
        "versao_banco": versao,
        "ia_configurada": llm.configurada(),
        "ffmpeg": shutil.which("ffmpeg") is not None,
    })
