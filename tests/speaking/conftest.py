"""Fixtures do Speaking (Membro 2). As de tests/conftest.py (entrar_como, engine_teste, llm_falsa) continuam valendo."""
import subprocess
from pathlib import Path

import pytest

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
