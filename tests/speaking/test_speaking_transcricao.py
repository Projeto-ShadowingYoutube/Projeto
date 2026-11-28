"""S2: conversão e transcrição (app/services/speaking_transcricao.py).

A conversão usa o FFmpeg de verdade, com arquivos gerados pela fixture gravacao_de_teste. O Vosk é substituído por
um falso; o teste com o modelo real só roda com VOSK_REAL=<caminho de um áudio com fala em inglês>.
"""
import os
from pathlib import Path

import pytest

from app.services import alinhamento
from app.services import speaking_transcricao as transcricao

# --- Conversão (FFmpeg real) ---


@pytest.mark.parametrize("formato", ["webm", "ogg"])  # Chrome grava webm, Firefox grava ogg
def test_converte_os_formatos_dos_navegadores_e_mede_a_duracao(gravacao_de_teste, formato):
    pcm = transcricao.pcm_da_gravacao(gravacao_de_teste(formato, 3))

    assert transcricao.duracao(pcm) == pytest.approx(3.0, abs=0.1)


def test_arquivo_que_nao_e_audio_e_ilegivel(tmp_path):
    falso = tmp_path / "gravacao.webm"
    falso.write_bytes(b"isto nao e um audio")

    with pytest.raises(transcricao.GravacaoIlegivel):
        transcricao.pcm_da_gravacao(falso)


def test_duracao_pelo_tamanho_do_pcm():
    # 16 kHz × 2 bytes (16 bits) = 32.000 bytes por segundo. Número fixo: não reaproveita a constante do código.
    assert transcricao.duracao(b"\x00" * 64_000) == 2.0
    assert transcricao.duracao(b"") == 0.0


# --- Transcrição (Vosk falso) ---


@pytest.fixture()
def vosk(monkeypatch):
    """Vosk falso: modelo "carregado" e reconhecer() devolvendo vosk.palavras. vosk.chamadas registra o PCM recebido."""
    class Falso:
        palavras = [("hello", 0.3, 0.6), ("world", 0.7, 1.1)]
        chamadas = []

    def reconhecer(pcm, vocabulario=None):
        Falso.chamadas.append((pcm, vocabulario))
        return Falso.palavras

    monkeypatch.setattr(alinhamento, "_carregar_modelo", lambda: object())
    monkeypatch.setattr(alinhamento, "reconhecer", reconhecer)
    return Falso


def test_transcreve_em_reconhecimento_livre(vosk):
    assert transcricao.transcrever(b"\x01\x02") == vosk.palavras
    assert vosk.chamadas == [(b"\x01\x02", None)]  # sem vocabulário: reconhecimento livre, não alinhamento


def test_pcm_vazio_nao_chama_o_vosk(vosk):
    assert transcricao.transcrever(b"") == []
    assert vosk.chamadas == []


def test_sem_modelo_e_transcricao_indisponivel_e_nao_lista_vazia(vosk, monkeypatch):
    monkeypatch.setattr(alinhamento, "_carregar_modelo", lambda: None)

    with pytest.raises(transcricao.TranscricaoIndisponivel):
        transcricao.transcrever(b"\x01\x02")
    assert vosk.chamadas == []


def test_texto_corrido():
    assert transcricao.texto([("hello", 0, 1), ["world", 1, 2]]) == "hello world"
    assert transcricao.texto([]) == ""


# --- Opcional: Vosk de verdade ---


@pytest.mark.vosk_real
@pytest.mark.skipif(not os.environ.get("VOSK_REAL"), reason="defina VOSK_REAL=<áudio com fala em inglês>")
def test_vosk_real_transcreve_com_tempos_crescentes():
    pcm = transcricao.pcm_da_gravacao(Path(os.environ["VOSK_REAL"]))

    palavras = transcricao.transcrever(pcm)

    assert palavras, "o Vosk não reconheceu nenhuma palavra"
    inicios = [inicio for _, inicio, _ in palavras]
    assert inicios == sorted(inicios)
    assert all(inicio <= fim for _, inicio, fim in palavras)
