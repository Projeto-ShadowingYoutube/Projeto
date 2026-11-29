"""Áudios temporários do Speaking (Membro 2, S4): onde ficam e como são gravados e apagados.

O áudio nunca vai para o banco. Cada resposta enviada vira dados/speaking/<sessão>/<ordem>.pcm (PCM 16 bits mono
16 kHz, já convertido no envio) e fica ali só até ser transcrita (S5). A pasta da bateria é apagada depois da
transcrição e quando a bateria é abandonada (DS5). dados/ está fora do Git.
"""
import os
import shutil
import tempfile
from pathlib import Path

from app import config

PASTA = config.PASTA_DADOS / "speaking"


def pasta_da_sessao(sessao_id: int) -> Path:
    return PASTA / str(sessao_id)


def caminho_da_resposta(sessao_id: int, ordem: int) -> Path:
    return pasta_da_sessao(sessao_id) / f"{ordem}.pcm"


def gravar_temporario(sessao_id: int, pcm: bytes) -> Path:
    """Grava o PCM num arquivo temporário na pasta da bateria. Quem chama o renomeia (publicar) ou apaga (descartar):
    assim um envio que perdeu a corrida nunca sobrescreve o áudio de quem ganhou."""
    pasta = pasta_da_sessao(sessao_id)
    pasta.mkdir(parents=True, exist_ok=True)
    descritor, caminho = tempfile.mkstemp(suffix=".tmp", dir=pasta)
    with os.fdopen(descritor, "wb") as arquivo:
        arquivo.write(pcm)
    return Path(caminho)


def publicar(temporario: Path, sessao_id: int, ordem: int) -> Path:
    destino = caminho_da_resposta(sessao_id, ordem)
    os.replace(temporario, destino)
    return destino


def descartar(temporario: Path) -> None:
    temporario.unlink(missing_ok=True)


def apagar_sessao(sessao_id: int) -> None:
    """Apaga todos os áudios da bateria (não existe? nada a fazer)."""
    shutil.rmtree(pasta_da_sessao(sessao_id), ignore_errors=True)
