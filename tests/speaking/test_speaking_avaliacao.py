"""S6: avaliação pela LLM (app/services/speaking_llm.py) e reprocessar (POST /sessions/{id}/reprocessar).

A LLM é sempre a llm_falsa da base (passa pela validação real do llm.gerar_json); o Vosk é o falso automático.
"""
import pytest
from sqlmodel import Session

from app.models_speaking import CONCLUIDA, ERRO, PROCESSANDO, SpeakingSession
from app.services import llm, speaking_llm, speaking_processamento

from .conftest import avaliacao_valida

URL = "/api/speaking/sessions"
FALA_1 = [("i", 1.0, 1.2), ("like", 1.2, 1.5), ("music", 1.5, 2.0), ("a", 3.0, 3.1), ("lot", 3.1, 3.5)]
FALA_2 = [("my", 0.5, 0.7), ("city", 0.7, 1.2), ("is", 1.2, 1.4), ("big", 1.4, 1.9)]
POUCA_FALA = [("uh", 0.5, 0.7), ("yes", 1.0, 1.3)]  # 2 palavras: abaixo do mínimo para avaliar


@pytest.fixture()
def ana(entrar_como, perguntas, llm_falsa):
    return entrar_como("ana@exemplo.com")


@pytest.fixture()
def bruno(entrar_como, perguntas, llm_falsa):
    return entrar_como("bruno@exemplo.com")


@pytest.fixture()
def audio(gravacao_de_teste):
    return gravacao_de_teste("webm", 2).read_bytes()


def responder_tudo(cliente, audio, quantidade=2):
    bateria = cliente.post(URL, json={"quantidade": quantidade}).json()
    for ordem in range(1, quantidade + 1):
        resposta = cliente.post(f"{URL}/{bateria['id']}/answers/{ordem}",
                                files={"gravacao": ("r.webm", audio, "audio/webm")})
        assert resposta.status_code == 200, resposta.text
    return cliente.get(f"{URL}/{bateria['id']}").json()


# --- Avaliação ---


def test_bateria_avaliada_com_notas_media_resumo_e_modelo(ana, audio, vosk_falso, llm_falsa, engine_teste):
    vosk_falso.responder(FALA_1).responder(FALA_2)
    llm_falsa.responder(avaliacao_valida([1, 2], notas=(7, 8, 6), resumo="Resumo da bateria."))

    corpo = responder_tudo(ana, audio)

    assert corpo["estado"] == CONCLUIDA and corpo["erro"] is None
    assert corpo["resumo"] == "Resumo da bateria."
    for resposta in corpo["respostas"]:
        assert set(resposta["avaliacao"]) == {"fluencia", "clareza", "conteudo"}
        esperado = {"nota": 7, "comentario": f"Fluência da resposta {resposta['ordem']}."}
        assert resposta["avaliacao"]["fluencia"] == esperado
        assert resposta["nota_geral"] == 7.0  # (7 + 8 + 6) / 3, calculada pelo servidor
    with Session(engine_teste) as session:
        sessao = session.get(SpeakingSession, corpo["id"])
        assert sessao.modelo_llm == llm.modelo_em_uso() and sessao.versao_prompt == speaking_llm.VERSAO_PROMPT
    assert ana.get(URL).json()[0]["nota_geral"] == 7.0  # histórico
    assert len(llm_falsa.chamadas) == 1  # uma chamada para a bateria inteira


def test_mensagem_leva_perguntas_transcricoes_e_metricas(ana, audio, vosk_falso, llm_falsa):
    vosk_falso.responder(FALA_1).responder(FALA_2)
    llm_falsa.responder(avaliacao_valida([1, 2]))

    corpo = responder_tudo(ana, audio)

    sistema, usuario = llm_falsa.chamadas[0][0]["content"], llm_falsa.chamadas[0][1]["content"]
    assert "TRANSCRIÇÃO AUTOMÁTICA" in sistema and "NÃO penalize pontuação" in sistema
    assert "EM PORTUGUÊS" in sistema
    for resposta in corpo["respostas"]:
        assert f"Pergunta: {resposta['pergunta']['texto']}" in usuario
        assert f"Transcrição: {resposta['transcricao']}" in usuario
    assert "palavras por minuto" in usuario and "pausas acima de 0,5 s" in usuario
    assert "Resposta 1" in usuario and "Resposta 2" in usuario


def test_quantidade_errada_de_avaliacoes_tem_nova_tentativa(ana, audio, vosk_falso, llm_falsa):
    vosk_falso.responder(FALA_1).responder(FALA_2)
    llm_falsa.responder(avaliacao_valida([1])).responder(avaliacao_valida([1, 2]))  # faltou a 2, depois certo

    corpo = responder_tudo(ana, audio)

    assert corpo["estado"] == CONCLUIDA
    assert len(llm_falsa.chamadas) == 2
    assert "avalie exatamente as respostas de ordem [1, 2]" in llm_falsa.chamadas[1][-1]["content"]


@pytest.mark.parametrize("errada", [
    avaliacao_valida([1, 3]),  # inventou uma ordem
    avaliacao_valida([1, 2, 2]),  # repetiu
    avaliacao_valida([1, 2], notas=(11, 5, 5)),  # nota fora de 0–10
    {"respostas": avaliacao_valida([1, 2])["respostas"]},  # sem resumo
    "isto não é JSON",
])
def test_duas_respostas_invalidas_viram_erro_com_transcricoes_salvas(ana, audio, vosk_falso, llm_falsa,
                                                                      pasta_de_audios, errada):
    vosk_falso.responder(FALA_1).responder(FALA_2)
    llm_falsa.responder(errada).responder(errada)

    corpo = responder_tudo(ana, audio)

    assert corpo["estado"] == ERRO and corpo["erro"] == "llm_resposta_invalida"
    assert [r["transcricao"] for r in corpo["respostas"]] == ["i like music a lot", "my city is big"]
    assert all(r["avaliacao"] is None and r["nota_geral"] is None for r in corpo["respostas"])
    assert corpo["resumo"] is None
    assert not (pasta_de_audios / str(corpo["id"])).exists()  # transcrição salva: o áudio já não é necessário


@pytest.mark.parametrize("falha, codigo", [
    (llm.LLMTempoEsgotado(), "llm_tempo_esgotado"),
    (llm.LLMIndisponivel(), "llm_indisponivel"),
    (llm.LLMNaoConfigurada(), "llm_nao_configurada"),
])
def test_falha_da_llm_vira_erro_com_o_codigo_dela(ana, audio, vosk_falso, llm_falsa, falha, codigo):
    vosk_falso.responder(FALA_1)
    llm_falsa.falhar(falha)

    corpo = responder_tudo(ana, audio, 1)

    assert corpo["estado"] == ERRO and corpo["erro"] == codigo
    assert corpo["respostas"][0]["transcricao"] == "i like music a lot"


def test_bateria_sem_fala_nao_chama_a_llm_e_da_nota_zero(ana, audio, vosk_falso, llm_falsa, engine_teste):
    vosk_falso.responder(POUCA_FALA)  # a 2ª resposta: silêncio (padrão do vosk_falso)

    corpo = responder_tudo(ana, audio)

    assert llm_falsa.chamadas == []
    assert corpo["estado"] == CONCLUIDA and corpo["resumo"] == speaking_llm.RESUMO_SEM_FALA
    for resposta in corpo["respostas"]:
        assert resposta["nota_geral"] == 0.0
        assert resposta["avaliacao"]["conteudo"] == {"nota": 0, "comentario": speaking_llm.COMENTARIO_SEM_FALA}
    with Session(engine_teste) as session:
        assert session.get(SpeakingSession, corpo["id"]).modelo_llm is None  # nenhum modelo avaliou


def test_bateria_mista_so_manda_para_a_llm_as_respostas_com_fala(ana, audio, vosk_falso, llm_falsa):
    vosk_falso.responder(POUCA_FALA).responder(FALA_2)
    llm_falsa.responder(avaliacao_valida([2], notas=(9, 9, 9)))

    corpo = responder_tudo(ana, audio)

    usuario = llm_falsa.chamadas[0][1]["content"]
    assert "Resposta 2" in usuario and "Resposta 1" not in usuario
    assert [r["nota_geral"] for r in corpo["respostas"]] == [0.0, 9.0]


def test_minimo_de_palavras_para_avaliar():
    class Resposta:
        def __init__(self, palavras):
            self.metricas = {"palavras": palavras} if palavras is not None else None

    assert [speaking_llm.tem_fala(Resposta(n)) for n in (None, 0, 2, 3, 50)] == [False, False, False, True, True]


# --- Reprocessar ---


@pytest.fixture()
def com_erro_da_llm(ana, audio, vosk_falso, llm_falsa):
    """Bateria de 2 respostas transcritas, em "erro" porque a LLM esgotou o tempo."""
    vosk_falso.responder(FALA_1).responder(FALA_2)
    llm_falsa.falhar(llm.LLMTempoEsgotado())
    corpo = responder_tudo(ana, audio)
    assert corpo["erro"] == "llm_tempo_esgotado"
    return corpo


def test_reprocessar_refaz_so_a_avaliacao_sem_cota_e_sem_vosk(ana, com_erro_da_llm, vosk_falso, llm_falsa):
    cota_antes = ana.get("/api/llm/situacao").json()["cotas"]["speaking"]["restantes"]
    chamadas_vosk = vosk_falso.chamadas
    llm_falsa.responder(avaliacao_valida([1, 2]))

    resposta = ana.post(f"{URL}/{com_erro_da_llm['id']}/reprocessar")

    assert resposta.status_code == 202
    assert resposta.json()["estado"] == PROCESSANDO and resposta.json()["erro"] is None
    corpo = ana.get(f"{URL}/{com_erro_da_llm['id']}").json()
    assert corpo["estado"] == CONCLUIDA and corpo["respostas"][1]["nota_geral"] == 7.0
    assert vosk_falso.chamadas == chamadas_vosk  # a transcrição salva foi reaproveitada
    assert ana.get("/api/llm/situacao").json()["cotas"]["speaking"]["restantes"] == cota_antes


def test_reprocessar_retoma_a_transcricao_que_faltou(ana, audio, vosk_falso, llm_falsa):
    vosk_falso.indisponivel = True
    corpo = responder_tudo(ana, audio, 1)
    assert corpo["erro"] == "transcricao_indisponivel"
    vosk_falso.indisponivel = False
    vosk_falso.responder(FALA_1)
    llm_falsa.responder(avaliacao_valida([1]))

    ana.post(f"{URL}/{corpo['id']}/reprocessar")

    corpo = ana.get(f"{URL}/{corpo['id']}").json()
    assert corpo["estado"] == CONCLUIDA and corpo["respostas"][0]["transcricao"] == "i like music a lot"


def test_limite_de_3_reprocessamentos(ana, com_erro_da_llm, llm_falsa, engine_teste):
    for _ in range(speaking_processamento.MAX_REPROCESSAMENTOS):
        llm_falsa.falhar(llm.LLMTempoEsgotado())
        assert ana.post(f"{URL}/{com_erro_da_llm['id']}/reprocessar").status_code == 202

    resposta = ana.post(f"{URL}/{com_erro_da_llm['id']}/reprocessar")

    assert resposta.status_code == 409 and resposta.json()["codigo"] == "limite_de_reprocessamentos"
    with Session(engine_teste) as session:
        sessao = session.get(SpeakingSession, com_erro_da_llm["id"])
        assert sessao.reprocessamentos == 3 and sessao.estado == ERRO


def test_reprocessar_bateria_concluida_e_409(ana, audio, vosk_falso):
    corpo = responder_tudo(ana, audio, 1)  # silêncio: conclui sem LLM

    resposta = ana.post(f"{URL}/{corpo['id']}/reprocessar")

    assert resposta.status_code == 409 and resposta.json()["codigo"] == "nao_reprocessavel"


def test_reprocessar_com_audio_sumido_e_409(ana, com_erro_da_llm, engine_teste):
    with Session(engine_teste) as session:
        sessao = session.get(SpeakingSession, com_erro_da_llm["id"])
        sessao.erro = "audio_indisponivel"
        session.add(sessao)
        session.commit()

    resposta = ana.post(f"{URL}/{com_erro_da_llm['id']}/reprocessar")

    assert resposta.status_code == 409 and resposta.json()["codigo"] == "nao_reprocessavel"


def test_reprocessar_bateria_de_outra_conta_e_404(bruno, com_erro_da_llm):
    assert bruno.post(f"{URL}/{com_erro_da_llm['id']}/reprocessar").status_code == 404


def test_reprocessar_sem_ia_configurada_e_503(ana, com_erro_da_llm, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "LLM_CHAVE", "")

    resposta = ana.post(f"{URL}/{com_erro_da_llm['id']}/reprocessar")

    assert resposta.status_code == 503 and resposta.json()["codigo"] == "llm_nao_configurada"


def test_reprocessar_marca_em_execucao_antes_do_commit(ana, com_erro_da_llm, engine_teste, monkeypatch):
    """Entre o commit e o agendamento, uma consulta não pode dar a bateria como interrompida."""
    vistos = []
    commit_original = Session.commit

    def commit_espiando(self):
        commit_original(self)
        vistos.append(speaking_processamento.em_execucao(com_erro_da_llm["id"]))

    monkeypatch.setattr(speaking_processamento, "processar", lambda engine, sid: None)
    monkeypatch.setattr(Session, "commit", commit_espiando)
    try:
        ana.post(f"{URL}/{com_erro_da_llm['id']}/reprocessar")
    finally:
        speaking_processamento._em_execucao.discard(com_erro_da_llm["id"])

    assert vistos and all(vistos)


def test_reprocessar_que_perde_a_corrida_nao_fica_em_execucao(ana, com_erro_da_llm, engine_teste):
    """Dois cliques: o 2º passou da conferência, mas o 1º já mudou o estado. 409 e nada fica marcado."""
    from fastapi import BackgroundTasks

    with Session(engine_teste) as session:
        sessao = session.get(SpeakingSession, com_erro_da_llm["id"])
        with Session(engine_teste) as outra:  # o 1º clique muda o estado por fora
            primeira = outra.get(SpeakingSession, com_erro_da_llm["id"])
            primeira.estado = PROCESSANDO
            outra.add(primeira)
            outra.commit()
        tarefas = BackgroundTasks()

        with pytest.raises(speaking_processamento.NaoReprocessavel):
            speaking_processamento.reprocessar(session, tarefas, sessao)

    assert tarefas.tasks == []
    assert not speaking_processamento.em_execucao(com_erro_da_llm["id"])


def test_reprocessar_durante_o_processamento_nao_atrapalha_a_tarefa_em_execucao(ana, com_erro_da_llm, engine_teste):
    """Clique em "tentar de novo" enquanto a bateria já processa: 409, e a marca "em execução" da tarefa verdadeira
    continua lá (sem ela, uma consulta daria a bateria como interrompida no meio do processamento)."""
    with Session(engine_teste) as session:
        sessao = session.get(SpeakingSession, com_erro_da_llm["id"])
        sessao.estado, sessao.erro = PROCESSANDO, None
        session.add(sessao)
        session.commit()
    speaking_processamento._em_execucao.add(com_erro_da_llm["id"])  # a tarefa verdadeira, rodando
    try:
        resposta = ana.post(f"{URL}/{com_erro_da_llm['id']}/reprocessar")

        assert resposta.status_code == 409 and resposta.json()["codigo"] == "nao_reprocessavel"
        assert speaking_processamento.em_execucao(com_erro_da_llm["id"])
    finally:
        speaking_processamento._em_execucao.discard(com_erro_da_llm["id"])


def test_bateria_informa_se_da_para_reprocessar(ana, com_erro_da_llm, llm_falsa, engine_teste):
    """A tela só mostra "Tentar de novo" quando o servidor aceitaria (pode_reprocessar)."""
    assert com_erro_da_llm["reprocessamentos_restantes"] == 3 and com_erro_da_llm["pode_reprocessar"] is True

    llm_falsa.falhar(llm.LLMTempoEsgotado())
    ana.post(f"{URL}/{com_erro_da_llm['id']}/reprocessar")
    corpo = ana.get(f"{URL}/{com_erro_da_llm['id']}").json()
    assert corpo["reprocessamentos_restantes"] == 2 and corpo["pode_reprocessar"] is True

    with Session(engine_teste) as session:  # sem restantes, ou com um erro que reprocessar não resolve
        sessao = session.get(SpeakingSession, com_erro_da_llm["id"])
        sessao.reprocessamentos = 3
        session.add(sessao)
        session.commit()
    corpo = ana.get(f"{URL}/{com_erro_da_llm['id']}").json()
    assert corpo["reprocessamentos_restantes"] == 0 and corpo["pode_reprocessar"] is False
    with Session(engine_teste) as session:
        sessao = session.get(SpeakingSession, com_erro_da_llm["id"])
        sessao.reprocessamentos, sessao.erro = 0, "audio_indisponivel"
        session.add(sessao)
        session.commit()
    assert ana.get(f"{URL}/{com_erro_da_llm['id']}").json()["pode_reprocessar"] is False


def test_bateria_concluida_nao_pode_reprocessar(ana, audio):
    corpo = responder_tudo(ana, audio, 1)

    assert corpo["estado"] == CONCLUIDA and corpo["pode_reprocessar"] is False
