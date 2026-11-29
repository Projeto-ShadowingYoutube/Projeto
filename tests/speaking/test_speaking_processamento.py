"""S5: processamento da bateria depois da última resposta (app/services/speaking_processamento.py).

O BackgroundTasks roda depois da resposta HTTP, e o TestClient espera ele terminar: depois do POST da última resposta,
o processamento já aconteceu. O Vosk é o falso automático (vosk_falso, em tests/speaking/conftest.py); a conversão e
as métricas são o código de verdade.
"""
import logging
import threading
import time
from datetime import timedelta

import pytest
from sqlmodel import Session

from app.models import agora
from app.models_speaking import CONCLUIDA, ERRO, PROCESSANDO, SpeakingAnswer, SpeakingSession
from app.services import speaking_arquivos, speaking_processamento

from .conftest import avaliacao_valida

URL = "/api/speaking/sessions"
PROCESSAR = speaking_processamento.processar  # o original, para religar depois de desligar num teste
FALA_1 = [("i", 1.0, 1.2), ("like", 1.2, 1.5), ("music", 1.5, 2.0), ("a", 3.0, 3.1), ("lot", 3.1, 3.5)]
FALA_2 = [("my", 0.5, 0.7), ("city", 0.7, 1.2), ("is", 1.2, 1.4), ("big", 1.4, 1.9)]


@pytest.fixture()
def ana(entrar_como, perguntas, llm_falsa):
    return entrar_como("ana@exemplo.com")


@pytest.fixture()
def bruno(entrar_como, perguntas, llm_falsa):
    return entrar_como("bruno@exemplo.com")


@pytest.fixture()
def audio(gravacao_de_teste):
    return gravacao_de_teste("webm", 3).read_bytes()


def criar(cliente, quantidade=2):
    resposta = cliente.post(URL, json={"quantidade": quantidade})
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


def enviar(cliente, sessao_id, ordem, dados):
    resposta = cliente.post(f"{URL}/{sessao_id}/answers/{ordem}", files={"gravacao": ("r.webm", dados, "audio/webm")})
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def responder_tudo(cliente, audio, quantidade=2):
    bateria = criar(cliente, quantidade)
    for ordem in range(1, quantidade + 1):
        enviar(cliente, bateria["id"], ordem, audio)
    return cliente.get(f"{URL}/{bateria['id']}").json()


def mudar_sessao(engine, sessao_id, **campos):
    with Session(engine) as session:
        sessao = session.get(SpeakingSession, sessao_id)
        for campo, valor in campos.items():
            setattr(sessao, campo, valor)
        session.add(sessao)
        session.commit()


# --- Caminho feliz ---


def test_bateria_completa_e_transcrita_medida_e_concluida(ana, audio, vosk_falso, pasta_de_audios, llm_falsa):
    vosk_falso.responder(FALA_1).responder(FALA_2)
    llm_falsa.responder(avaliacao_valida([1, 2]))  # S6: as duas respostas têm fala

    corpo = responder_tudo(ana, audio)

    assert corpo["estado"] == CONCLUIDA and corpo["erro"] is None and corpo["concluida_em"] is not None
    primeira, segunda = corpo["respostas"]
    assert primeira["transcricao"] == "i like music a lot"
    assert segunda["transcricao"] == "my city is big"
    assert primeira["metricas"]["palavras"] == 5 and primeira["metricas"]["pausas"] == 1  # 2,0 → 3,0 s
    assert primeira["metricas"]["inicio_fala"] == 1.0 and primeira["metricas"]["duracao"] == 2.5
    assert segunda["metricas"]["palavras_por_minuto"] == pytest.approx(4 / 1.4 * 60, abs=0.1)
    assert vosk_falso.chamadas == 2
    assert not (pasta_de_audios / str(corpo["id"])).exists()  # os áudios são apagados depois de transcritos


def test_palavras_ficam_gravadas_para_recalcular_sem_o_audio(ana, audio, vosk_falso, engine_teste):
    vosk_falso.responder(FALA_1)

    corpo = responder_tudo(ana, audio, 1)

    with Session(engine_teste) as session:
        resposta = session.get(SpeakingAnswer, 1)
        assert resposta.sessao_id == corpo["id"]
        assert resposta.palavras == [list(palavra) for palavra in FALA_1]


def test_resposta_sem_fala_conclui_com_metricas_zeradas(ana, audio):
    corpo = responder_tudo(ana, audio, 1)  # o vosk_falso devolve [] por padrão

    assert corpo["estado"] == CONCLUIDA
    resposta = corpo["respostas"][0]
    assert resposta["transcricao"] == "" and resposta["metricas"]["palavras"] == 0


# --- Falhas: "erro" com código, nunca preso em "processando" ---


def test_vosk_indisponivel_e_erro_e_mantem_os_audios(ana, audio, vosk_falso, pasta_de_audios):
    vosk_falso.indisponivel = True

    corpo = responder_tudo(ana, audio)

    assert corpo["estado"] == ERRO and corpo["erro"] == "transcricao_indisponivel"
    assert all(r["transcricao"] is None for r in corpo["respostas"])
    assert sorted(p.name for p in (pasta_de_audios / str(corpo["id"])).iterdir()) == ["1.pcm", "2.pcm"]


def test_erro_inesperado_e_erro_interno_com_log(ana, audio, vosk_falso, caplog, pasta_de_audios):
    caplog.set_level(logging.ERROR, logger="uvicorn.error")
    vosk_falso.responder(FALA_1).responder(RuntimeError("falha qualquer"))

    corpo = responder_tudo(ana, audio)

    assert corpo["estado"] == ERRO and corpo["erro"] == "erro_interno"
    assert corpo["respostas"][0]["transcricao"] == "i like music a lot"  # a 1ª, já gravada, não se perde
    assert corpo["respostas"][1]["transcricao"] is None
    assert "erro inesperado ao processar a bateria" in caplog.text
    assert (pasta_de_audios / str(corpo["id"]) / "2.pcm").exists()


def test_audio_sumido_e_audio_indisponivel(ana, audio, monkeypatch):
    bateria = criar(ana, 1)
    original = speaking_arquivos.publicar
    monkeypatch.setattr(speaking_arquivos, "publicar",
                        lambda tmp, sid, ordem: original(tmp, sid, ordem).unlink())  # publica e some

    enviar(ana, bateria["id"], 1, audio)

    corpo = ana.get(f"{URL}/{bateria['id']}").json()
    assert corpo["estado"] == ERRO and corpo["erro"] == "audio_indisponivel"


# --- Retomada e disparo ---


def test_retoma_sem_transcrever_de_novo_o_que_ja_foi_feito(ana, audio, vosk_falso, engine_teste, monkeypatch,
                                                           llm_falsa):
    monkeypatch.setattr(speaking_processamento, "processar", lambda engine, sessao_id: None)  # só o envio
    bateria = criar(ana, 2)
    enviar(ana, bateria["id"], 1, audio)
    enviar(ana, bateria["id"], 2, audio)
    with Session(engine_teste) as session:  # a 1ª já tinha sido transcrita antes da interrupção
        resposta = session.get(SpeakingAnswer, 1)
        resposta.transcricao, resposta.palavras, resposta.metricas = "ja feita", [], {"palavras": 0}
        session.add(resposta)
        session.commit()
    vosk_falso.responder(FALA_2)
    llm_falsa.responder(avaliacao_valida([2]))  # S6: só a 2ª tem fala (a 1ª foi marcada com 0 palavras)

    PROCESSAR(engine_teste, bateria["id"])  # retomada (como fará o reprocessar do S6)

    corpo = ana.get(f"{URL}/{bateria['id']}").json()
    assert vosk_falso.chamadas == 1
    assert [r["transcricao"] for r in corpo["respostas"]] == ["ja feita", "my city is big"]
    assert corpo["estado"] == CONCLUIDA


def test_bateria_fora_de_processando_nao_e_processada(ana, engine_teste, vosk_falso):
    bateria = criar(ana, 1)  # em andamento

    speaking_processamento.processar(engine_teste, bateria["id"])
    speaking_processamento.processar(engine_teste, 999_999)  # nem existe

    assert vosk_falso.chamadas == 0
    assert ana.get(f"{URL}/{bateria['id']}").json()["estado"] == "em_andamento"


def test_so_a_ultima_resposta_agenda_o_processamento(ana, audio, monkeypatch):
    agendadas = []
    monkeypatch.setattr(speaking_processamento, "agendar", lambda tarefas, engine, sid: agendadas.append(sid))
    bateria = criar(ana, 3)

    for ordem in (1, 2, 3):
        enviar(ana, bateria["id"], ordem, audio)

    assert agendadas == [bateria["id"]]


def test_processar_tira_a_bateria_da_lista_em_execucao(ana, audio):
    corpo = responder_tudo(ana, audio, 1)

    assert not speaking_processamento.em_execucao(corpo["id"])


# --- Recuperação de bateria presa (servidor reiniciado no meio) ---


@pytest.fixture()
def presa(ana, audio, engine_teste, monkeypatch):
    """Bateria em "processando" sem tarefa em execução (o processamento é desligado e a lista, esvaziada)."""
    monkeypatch.setattr(speaking_processamento, "processar", lambda engine, sessao_id: None)
    bateria = criar(ana, 1)
    enviar(ana, bateria["id"], 1, audio)
    speaking_processamento._em_execucao.discard(bateria["id"])
    return bateria["id"]


def _envio_ha(engine, sessao_id, segundos):
    with Session(engine) as session:
        resposta = session.get(SpeakingAnswer, 1)
        assert resposta.sessao_id == sessao_id
        resposta.enviada_em = agora() - timedelta(seconds=segundos)
        session.add(resposta)
        session.commit()


def test_presa_alem_da_carencia_vira_erro_ao_consultar(ana, presa, engine_teste):
    _envio_ha(engine_teste, presa, 31)

    corpo = ana.get(f"{URL}/{presa}").json()

    assert corpo["estado"] == ERRO and corpo["erro"] == "processamento_interrompido"


def test_dentro_da_carencia_continua_processando(ana, presa, engine_teste):
    _envio_ha(engine_teste, presa, 5)

    assert ana.get(f"{URL}/{presa}").json()["estado"] == PROCESSANDO


def test_em_execucao_nunca_e_dada_como_presa(ana, presa, engine_teste):
    _envio_ha(engine_teste, presa, 600)
    speaking_processamento._em_execucao.add(presa)
    try:
        assert ana.get(f"{URL}/{presa}").json()["estado"] == PROCESSANDO
    finally:
        speaking_processamento._em_execucao.discard(presa)


def test_bateria_presa_de_outra_conta_e_404_e_nao_muda(ana, bruno, presa, engine_teste):
    _envio_ha(engine_teste, presa, 31)

    assert bruno.get(f"{URL}/{presa}").status_code == 404
    with Session(engine_teste) as session:
        assert session.get(SpeakingSession, presa).estado == PROCESSANDO


# --- Concorrência: no máximo 2 transcrições ao mesmo tempo ---


def test_no_maximo_duas_transcricoes_simultaneas(engine_teste, monkeypatch, entrar_como, perguntas, llm_falsa,
                                                  gravacao_de_teste, vosk_falso):
    monkeypatch.setattr(speaking_processamento, "processar", lambda engine, sessao_id: None)
    audio = gravacao_de_teste("webm", 1).read_bytes()
    ids = []
    for nome in ("a", "b", "c"):
        cliente = entrar_como(f"{nome}@exemplo.com")
        bateria = criar(cliente, 1)
        enviar(cliente, bateria["id"], 1, audio)
        ids.append(bateria["id"])

    simultaneas, maximo, trava = 0, 0, threading.Lock()

    def reconhecer_devagar(pcm, vocabulario=None):
        nonlocal simultaneas, maximo
        with trava:
            simultaneas += 1
            maximo = max(maximo, simultaneas)
        time.sleep(0.3)
        with trava:
            simultaneas -= 1
        return []

    from app.services import alinhamento
    monkeypatch.setattr(alinhamento, "_carregar_modelo", lambda: object())
    monkeypatch.setattr(alinhamento, "reconhecer", reconhecer_devagar)
    threads = [threading.Thread(target=PROCESSAR, args=(engine_teste, sid)) for sid in ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert maximo == 2
    with Session(engine_teste) as session:
        assert all(session.get(SpeakingSession, sid).estado == CONCLUIDA for sid in ids)


def test_agendar_marca_em_execucao_antes_de_a_tarefa_rodar(engine_teste):
    """A marca vem ANTES da resposta HTTP: uma consulta logo depois do envio nunca vê a bateria como presa."""
    from fastapi import BackgroundTasks

    tarefas = BackgroundTasks()
    try:
        speaking_processamento.agendar(tarefas, engine_teste, 4242)

        assert speaking_processamento.em_execucao(4242)
        assert [(t.func, t.args) for t in tarefas.tasks] == [(PROCESSAR, (engine_teste, 4242))]
    finally:
        speaking_processamento._em_execucao.discard(4242)


def test_registrar_nao_agenda_se_a_bateria_mudou_de_estado_no_meio(ana, audio, engine_teste):
    """Corrida: a bateria foi abandonada entre a conferência e o registro da última resposta. O UPDATE condicional
    do estado não acha "em_andamento": registrar devolve False (ninguém agenda) e a bateria continua abandonada."""
    from app.services import speaking_respostas

    bateria = criar(ana, 1)
    with Session(engine_teste) as session:
        sessao = session.get(SpeakingSession, bateria["id"])
        resposta = speaking_respostas.conferir_envio(session, sessao, 1)  # conferiu com a bateria em andamento
        mudar_sessao(engine_teste, bateria["id"], estado="abandonada")  # outra requisição abandonou

        assert speaking_respostas.registrar(session, sessao, resposta, b"\x00" * 3200) is False

    with Session(engine_teste) as session:
        assert session.get(SpeakingSession, bateria["id"]).estado == "abandonada"
