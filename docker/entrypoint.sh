#!/bin/sh
# Ao subir o container: aplica as migrações pendentes e só então inicia o servidor.
# Um worker só, de propósito: tokens, cota de IA, downloads e baterias do Speaking ficam na memória do processo.
set -e

python -m app.migrar

exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers
