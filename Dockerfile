# Imagem do app Shadowing (B14). Uso: docker compose up -d --build (veja o README, "Rodar com Docker").
FROM python:3.12-slim

# FFmpeg: baixa os vídeos (yt-dlp) e corta/converte os áudios. O resto vem do pip (o Deno inclusive).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependências antes do código: mudar só o código não reinstala tudo no próximo build.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY alembic.ini .
COPY migrations ./migrations
COPY app ./app
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh

# Usuário sem privilégios. dados/ (banco SQLite, vídeos, modelo do Vosk) fica num volume do compose.
RUN useradd --create-home --uid 1000 shadowing \
    && mkdir -p /app/dados \
    && chown -R shadowing:shadowing /app/dados \
    && chmod 755 /usr/local/bin/entrypoint.sh
USER shadowing

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import sys, urllib.request; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status != 200)"

ENTRYPOINT ["entrypoint.sh"]
