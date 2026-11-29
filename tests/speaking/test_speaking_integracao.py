"""S9: integração áudio → transcrição → métricas → avaliação, pela API, numa bateria de 3 perguntas.

- Sempre: áudio de verdade (gerado pelo FFmpeg) convertido de verdade; Vosk falso (palavras com tempos diferentes em
  cada resposta) e LLM falsa. Confere que o dado de cada etapa chega à seguinte: as palavras do Vosk viram as métricas,
  métricas e transcrição vão na mensagem para a LLM, e a avaliação volta gravada em cada resposta.
- Opcional, com tudo de verdade (Vosk real + Gemini real), desligado por padrão porque gasta a cota do provedor e
  depende de rede. Serve também para o Membro 4 medir no servidor de produção:
      VOSK_REAL=<áudio com fala em inglês, até 60 s> LLM_REAL=1 \
          python -m pytest tests/speaking/test_speaking_integracao.py -s --no-cov
  É o ÚNICO lugar em que a proteção da base (llm_desligada, em tests/conftest.py) é contornada, e só com LLM_REAL=1.
"""
import os
import time
from pathlib import Path

import pytest

from app import config
from app.services import llm, speaking_llm, speaking_metricas

from .conftest import avaliacao_valida

URL = "/api/speaking/sessions"
FALAS = [
    [("i", 0.4, 0.6), ("love", 0.6, 1.0), ("reading", 1.0, 1.5), ("books", 1.5, 2.0)],
    [("cities", 1.0, 1.6), ("are", 1.6, 1.8), ("noisy", 2.5, 3.0), ("but", 3.0, 3.2), ("fun", 3.2, 3.6)],
    [("my", 0.2, 0.4), ("house", 0.4, 0.9), ("has", 0.9, 1.1), ("a", 1.1, 1.2), ("garden", 1.2, 1.8)],
]

# Guardados na importação, ANTES das fixtures automáticas que desligam a LLM em todos os testes.
CHAVE_DO_ENV = config.LLM_CHAVE
POST_DE_VERDADE = llm._sessao.post


def _enviar_bateria(cliente, arquivos):
    bateria = cliente.post(URL, json={"quantidade": len(arquivos)})
    assert bateria.status_code == 201, bateria.text
    sessao_id = bateria.json()["id"]
    for ordem, (nome, dados) in enumerate(arquivos, start=1):
        resposta = cliente.post(f"{URL}/{sessao_id}/answers/{ordem}", files={"gravacao": (nome, dados, "audio/webm")})
        assert resposta.status_code == 200, resposta.text
    return cliente.get(f"{URL}/{sessao_id}").json()


def test_bateria_de_3_passa_por_todas_as_etapas(entrar_como, perguntas, llm_falsa, vosk_falso, gravacao_de_teste,
                                                 pasta_de_audios):
    ana = entrar_como("ana@exemplo.com")
    for fala in FALAS:
        vosk_falso.responder(fala)
    llm_falsa.responder(avaliacao_valida([1, 2, 3], notas=(8, 7, 9), resumo="Boa bateria."))
    arquivos = [("r.webm", gravacao_de_teste("webm", 2).read_bytes()),
                ("r.ogg", gravacao_de_teste("ogg", 3).read_bytes()),  # um Firefox no meio do caminho
                ("r.webm", gravacao_de_teste("webm", 4).read_bytes())]

    corpo = _enviar_bateria(ana, arquivos)

    assert corpo["estado"] == "concluida" and corpo["resumo"] == "Boa bateria."
    mensagem = llm_falsa.chamadas[0][1]["content"]
    for resposta, fala, segundos in zip(corpo["respostas"], FALAS, (2, 3, 4)):
        # áudio → duração medida no servidor
        assert resposta["duracao_gravacao"] == pytest.approx(segundos, abs=0.1)
        # Vosk → transcrição e métricas (as mesmas que o serviço de métricas calcula)
        assert resposta["transcricao"] == " ".join(palavra for palavra, _, _ in fala)
        assert resposta["metricas"] == speaking_metricas.calcular(fala)
        # transcrição + métricas → mensagem para a LLM
        assert f"Pergunta: {resposta['pergunta']['texto']}" in mensagem
        assert f"Transcrição: {resposta['transcricao']}" in mensagem
        assert f"{resposta['metricas']['palavras_por_minuto']} palavras por minuto" in mensagem
        # LLM → avaliação gravada, com a média calculada pelo servidor
        assert resposta["avaliacao"]["conteudo"]["nota"] == 9 and resposta["nota_geral"] == 8.0
    assert "2 pausas" not in mensagem and "1 pausas acima de 0,5 s" in mensagem  # só a 2ª resposta tem pausa
    assert ana.get(URL).json()[0]["nota_geral"] == 8.0
    assert not (pasta_de_audios / str(corpo["id"])).exists()


# --- Opcional: tudo de verdade ---

AUDIO_REAL = os.environ.get("VOSK_REAL")
PERGUNTA_REAL = os.environ.get("PERGUNTA_REAL", "Describe a typical weekend for you.")
LLM_REAL = os.environ.get("LLM_REAL")


@pytest.fixture()
def llm_de_verdade(monkeypatch):
    if not CHAVE_DO_ENV:
        pytest.skip("LLM_CHAVE não está no .env")
    monkeypatch.setattr(config, "LLM_CHAVE", CHAVE_DO_ENV)
    monkeypatch.setattr(llm._sessao, "post", POST_DE_VERDADE)


@pytest.mark.vosk_real
@pytest.mark.skipif(not (AUDIO_REAL and LLM_REAL), reason="defina VOSK_REAL=<áudio com fala> e LLM_REAL=1")
def test_cadeia_completa_de_verdade(entrar_como, engine_teste, llm_de_verdade, pasta_de_audios):
    """Com uma pergunta real do banco (a IA compara a resposta com o tema; perguntas genéricas não serviriam)."""
    from sqlmodel import Session

    from app.models_speaking import SpeakingQuestion

    with Session(engine_teste) as session:
        session.add(SpeakingQuestion(categoria="pessoal", texto=PERGUNTA_REAL))
        session.commit()
    ana = entrar_como("ana@exemplo.com")
    inicio = time.monotonic()

    corpo = _enviar_bateria(ana, [(Path(AUDIO_REAL).name, Path(AUDIO_REAL).read_bytes())])

    total = time.monotonic() - inicio
    resposta = corpo["respostas"][0]
    print(f"\nModelo: {config.LLM_MODELO} | envio + transcrição (Vosk) + avaliação (LLM): {total:.1f} s")
    print(f"Transcrição: {resposta['transcricao'][:200]}")
    print(f"Métricas: {resposta['metricas']}")
    print(f"Pergunta: {resposta['pergunta']['texto']}")
    for criterio in speaking_llm.CRITERIOS:
        item = resposta["avaliacao"][criterio]
        print(f"{criterio}: {item['nota']} — {item['comentario']}")
    print(f"Nota geral: {resposta['nota_geral']}")
    print(f"Resumo: {corpo['resumo']}")
    assert corpo["estado"] == "concluida", corpo["erro"]
    assert resposta["metricas"]["palavras"] >= speaking_llm.MIN_PALAVRAS
    assert all(0 <= resposta["avaliacao"][c]["nota"] <= 10 for c in speaking_llm.CRITERIOS)
    assert corpo["resumo"]
