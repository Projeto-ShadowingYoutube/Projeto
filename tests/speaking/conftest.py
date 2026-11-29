"""Fixtures do Speaking (Membro 2). As de tests/conftest.py (entrar_como, engine_teste, llm_falsa) continuam valendo."""
import subprocess
from pathlib import Path

import pytest
from limits.storage import MemoryStorage
from limits.strategies import FixedWindowRateLimiter
from sqlmodel import Session

from app.api import llm as rota_llm
from app.models_speaking import SpeakingQuestion
from app.services import alinhamento, speaking_arquivos

# Codec de cada formato que os navegadores gravam: Chrome → webm/Opus, Firefox → ogg/Opus.
CODECS = {"webm": "libopus", "ogg": "libopus"}


@pytest.fixture()
def gravacao_de_teste(tmp_path):
    """Fábrica de arquivos de áudio de verdade, gerados pelo FFmpeg (tom de 440 Hz, sem fala):
    gravacao_de_teste("webm", 3) → Path de um webm/Opus de 3 s. Testa a conversão real, sem microfone."""
    def fabricar(formato: str = "webm", segundos: float = 3) -> Path:
        destino = tmp_path / f"gravacao_{segundos}s.{formato}"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency=440:duration={segundos}",
             "-c:a", CODECS[formato], str(destino)],
            check=True,
        )
        return destino

    return fabricar


@pytest.fixture(autouse=True)
def cota_nova(monkeypatch):
    """A cota diária fica num limitador global ao processo (app/api/llm.py), e os ids de usuário recomeçam em cada
    teste: sem isto, a "ana" de um teste gastaria a cota da "ana" de outro."""
    monkeypatch.setattr(rota_llm, "limitador", FixedWindowRateLimiter(MemoryStorage()))


@pytest.fixture()
def perguntas(engine_teste) -> list[SpeakingQuestion]:
    """12 perguntas ativas (4 por categoria) e 1 inativa no banco de teste (o create_all não roda a migração 0202)."""
    with Session(engine_teste) as session:
        criadas = [
            SpeakingQuestion(categoria=categoria, texto=f"{categoria} question {i}?")
            for categoria in ("pessoal", "opiniao", "descricao") for i in range(1, 5)
        ]
        criadas.append(SpeakingQuestion(categoria="pessoal", texto="Retired question?", ativa=False))
        session.add_all(criadas)
        session.commit()
        for pergunta in criadas:
            session.refresh(pergunta)
        session.expunge_all()
        return criadas


@pytest.fixture(autouse=True)
def pasta_de_audios(tmp_path, monkeypatch):
    """Os áudios das respostas vão para um diretório temporário do teste, nunca para o dados/speaking real."""
    pasta = tmp_path / "speaking"
    monkeypatch.setattr(speaking_arquivos, "PASTA", pasta)
    return pasta


def pytest_configure(config):
    config.addinivalue_line("markers", "vosk_real: usa o modelo do Vosk de verdade (desliga o vosk_falso automático)")


class VoskFalso:
    """Substitui o Vosk da base (alinhamento.reconhecer e o carregamento do modelo) em todos os testes do Speaking:
    o processamento em segundo plano nunca roda o modelo real. O resto do caminho (speaking_transcricao, métricas)
    continua sendo o código de verdade.

        vosk_falso.responder([("hello", 0.3, 0.6)])  # palavras da próxima transcrição (fila, uma por chamada)
        vosk_falso.padrao = [...]                    # depois que a fila acaba (começa vazia: "sem fala")
        vosk_falso.indisponivel = True               # o modelo não carrega (TranscricaoIndisponivel)
        vosk_falso.chamadas                          # quantas transcrições foram feitas
    """

    def __init__(self):
        self.fila, self.padrao, self.chamadas, self.indisponivel = [], [], 0, False

    def responder(self, palavras):
        self.fila.append(palavras)
        return self

    def carregar_modelo(self):
        return None if self.indisponivel else object()

    def reconhecer(self, pcm, vocabulario=None):
        self.chamadas += 1
        proxima = self.fila.pop(0) if self.fila else self.padrao
        if isinstance(proxima, Exception):
            raise proxima
        return proxima


@pytest.fixture(autouse=True)
def vosk_falso(request, monkeypatch):
    if request.node.get_closest_marker("vosk_real"):
        return None
    falso = VoskFalso()
    monkeypatch.setattr(alinhamento, "_carregar_modelo", falso.carregar_modelo)
    monkeypatch.setattr(alinhamento, "reconhecer", falso.reconhecer)
    monkeypatch.setattr(alinhamento, "iniciar_download", lambda: None)  # nunca baixa o modelo de verdade
    return falso


def avaliacao_valida(ordens, notas=(7, 8, 6), resumo="Bom trabalho: fale com mais exemplos."):
    """Uma resposta válida da LLM para as respostas `ordens` (para llm_falsa.responder)."""
    fluencia, clareza, conteudo = notas
    return {
        "respostas": [
            {"ordem": ordem,
             "fluencia": {"nota": fluencia, "comentario": f"Fluência da resposta {ordem}."},
             "clareza": {"nota": clareza, "comentario": f"Clareza da resposta {ordem}."},
             "conteudo": {"nota": conteudo, "comentario": f"Conteúdo da resposta {ordem}."}}
            for ordem in ordens
        ],
        "resumo": resumo,
    }
