"""Voz → texto do Speaking, com as peças que a base já tem.

- Conversão: midia.audio_pcm (FFmpeg) transforma o webm (Chrome) ou ogg (Firefox) do navegador em PCM 16 bits mono
  16 kHz, o formato que o Vosk espera.
- Transcrição: alinhamento.reconhecer (Vosk, reconhecimento livre) devolve cada palavra com início e fim.

O Vosk devolve [] tanto quando ninguém falou quanto quando o modelo não está disponível. Aqui os dois casos são
separados: sem modelo, transcrever() lança TranscricaoIndisponivel (a bateria vai para "erro" e pode ser
reprocessada); sem fala, devolve [] (a resposta recebe métricas zeradas).

Funções bloqueantes (FFmpeg e Vosk): chame em rota "def", em asyncio.to_thread ou numa tarefa em segundo plano.
"""
import subprocess
import time
from pathlib import Path

from app.services import alinhamento, midia

TAXA = alinhamento.TAXA_AMOSTRAGEM  # 16 kHz
BYTES_POR_SEGUNDO = TAXA * 2       # PCM de 16 bits, mono
# Teto da conversão: o FFmpeg nunca lê mais que isto, mesmo de um arquivo enorme (o limite de 60 s + tolerância
# é conferido por quem chama, com duracao()).
LEITURA_MAXIMA = 300  # segundos


class GravacaoIlegivel(Exception):
    """O arquivo enviado não é um áudio que o FFmpeg consiga ler."""


class TranscricaoIndisponivel(Exception):
    """O modelo do Vosk não pôde ser carregado (nem baixado): não dá para transcrever agora."""


def pcm_da_gravacao(caminho: Path) -> bytes:
    """O áudio do arquivo como PCM 16 bits mono 16 kHz. Lança GravacaoIlegivel se o FFmpeg não conseguir ler."""
    try:
        return midia.audio_pcm(caminho, 0, LEITURA_MAXIMA, TAXA)
    except subprocess.CalledProcessError as erro:
        raise GravacaoIlegivel() from erro


def duracao(pcm: bytes) -> float:
    """Duração do áudio, em segundos, medida pelo tamanho do PCM (não depende do que o navegador informou)."""
    return len(pcm) / BYTES_POR_SEGUNDO


ESPERA_MAXIMA_MODELO = 600  # segundos esperando o download do modelo antes de desistir (a bateria vai para "erro")


def preparar_modelo() -> None:
    """Se o modelo do Vosk não estiver no disco, começa a baixá-lo em segundo plano (não espera)."""
    alinhamento.iniciar_download()


def esperar_modelo(ao_progredir=None) -> None:
    """Garante o modelo do Vosk carregado. Se ele ainda estiver sendo baixado, espera até ESPERA_MAXIMA_MODELO,
    chamando ao_progredir(estado_do_modelo) a cada segundo. Lança TranscricaoIndisponivel se não ficar pronto."""
    if alinhamento._carregar_modelo() is not None:
        return
    limite = time.monotonic() + ESPERA_MAXIMA_MODELO
    while time.monotonic() < limite:
        estado = alinhamento.estado_do_modelo()
        if estado["estado"] != "baixando":
            break
        if ao_progredir:
            ao_progredir(estado)
        time.sleep(1)
    if alinhamento._carregar_modelo() is None:
        raise TranscricaoIndisponivel()


def transcrever(pcm: bytes) -> list[tuple[str, float, float]]:
    """[(palavra, inicio, fim)] da fala. [] se não houver fala. Lança TranscricaoIndisponivel sem o modelo."""
    if not pcm:
        return []
    # Função interna da base, só chamada (não alterada): carrega o modelo uma vez, com trava. None = indisponível.
    if alinhamento._carregar_modelo() is None:
        raise TranscricaoIndisponivel()
    return alinhamento.reconhecer(pcm)


def texto(palavras: list) -> str:
    """A transcrição como texto corrido (o Vosk não põe pontuação)."""
    return " ".join(palavra[0] for palavra in palavras)
