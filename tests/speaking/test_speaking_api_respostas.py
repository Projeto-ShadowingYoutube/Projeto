"""S4: envio das respostas (POST /api/speaking/sessions/{id}/answers/{ordem}; services/speaking_respostas.py).

Os áudios são arquivos de verdade, gerados pelo FFmpeg (fixture gravacao_de_teste): a conversão e a duração medida no
servidor são testadas de fato. Os arquivos gravados vão para a pasta temporária do teste (fixture pasta_de_audios).
"""
import pytest
from sqlmodel import Session, select

from app.models_speaking import ABANDONADA, PROCESSANDO, SpeakingAnswer, SpeakingSession
from app.services import speaking_arquivos, speaking_processamento, speaking_respostas
from app.services.speaking_respostas import RespostaJaEnviada

URL = "/api/speaking/sessions"


@pytest.fixture()
def ana(entrar_como, perguntas, llm_falsa):
    return entrar_como("ana@exemplo.com")


@pytest.fixture()
def bruno(entrar_como, perguntas, llm_falsa):
    return entrar_como("bruno@exemplo.com")


@pytest.fixture()
def audio(gravacao_de_teste):
    """Bytes de uma gravação de 3 s (webm, como o Chrome grava)."""
    return gravacao_de_teste("webm", 3).read_bytes()


def criar(cliente, quantidade=2):
    resposta = cliente.post(URL, json={"quantidade": quantidade})
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


def enviar(cliente, sessao_id, ordem, dados, nome="resposta.webm"):
    return cliente.post(f"{URL}/{sessao_id}/answers/{ordem}", files={"gravacao": (nome, dados, "audio/webm")})


def arquivos_da_sessao(pasta_de_audios, sessao_id):
    pasta = pasta_de_audios / str(sessao_id)
    return sorted(p.name for p in pasta.iterdir()) if pasta.exists() else []


# --- Caminho feliz ---


@pytest.mark.parametrize("formato", ["webm", "ogg"])  # Chrome e Firefox
def test_envia_a_resposta_e_avanca_para_a_proxima(ana, gravacao_de_teste, pasta_de_audios, formato):
    bateria = criar(ana, 2)

    resposta = enviar(ana, bateria["id"], 1, gravacao_de_teste(formato, 3).read_bytes(), f"r.{formato}")

    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    assert corpo["estado"] == "em_andamento" and corpo["proxima_ordem"] == 2
    primeira = corpo["respostas"][0]
    assert primeira["enviada"] is True
    assert primeira["duracao_gravacao"] == pytest.approx(3.0, abs=0.1)  # medida no servidor
    assert corpo["respostas"][1]["enviada"] is False
    assert arquivos_da_sessao(pasta_de_audios, bateria["id"]) == ["1.pcm"]  # sem temporários sobrando
    # O arquivo guardado é o PCM 16 kHz/16 bits já convertido: 3 s ≈ 96.000 bytes.
    assert (pasta_de_audios / str(bateria["id"]) / "1.pcm").stat().st_size == pytest.approx(96_000, rel=0.05)


def test_a_ultima_resposta_coloca_a_bateria_em_processamento(ana, audio, pasta_de_audios, monkeypatch):
    """Só o envio (S4): o processamento em segundo plano (S5) é desligado aqui para os áudios continuarem no disco."""
    monkeypatch.setattr(speaking_processamento, "processar", lambda engine, sessao_id: None)
    bateria = criar(ana, 2)
    enviar(ana, bateria["id"], 1, audio)

    corpo = enviar(ana, bateria["id"], 2, audio).json()

    assert corpo["estado"] == PROCESSANDO
    assert corpo["proxima_ordem"] is None
    assert all(r["enviada"] for r in corpo["respostas"])
    assert arquivos_da_sessao(pasta_de_audios, bateria["id"]) == ["1.pcm", "2.pcm"]


def test_one_minute_talk_vai_direto_para_processamento(ana, audio):
    bateria = criar(ana, 1)

    assert enviar(ana, bateria["id"], 1, audio).json()["estado"] == PROCESSANDO


def test_resposta_sem_fala_e_aceita(ana, gravacao_de_teste):
    """Silêncio (áudio legível, sem fala) não trava a bateria: vira métricas zeradas no processamento."""
    bateria = criar(ana, 1)

    assert enviar(ana, bateria["id"], 1, gravacao_de_teste("ogg", 0.5).read_bytes()).status_code == 200


# --- Arquivo recusado: nada é gravado ---


def _nada_gravado(cliente, bateria, pasta_de_audios):
    corpo = cliente.get(f"{URL}/{bateria['id']}").json()
    assert corpo["respostas"][0]["enviada"] is False and corpo["proxima_ordem"] == 1
    assert arquivos_da_sessao(pasta_de_audios, bateria["id"]) == []


def test_arquivo_grande_demais_e_413(ana, pasta_de_audios):
    bateria = criar(ana)

    resposta = enviar(ana, bateria["id"], 1, b"\x00" * (speaking_respostas.TAMANHO_MAXIMO + 1))

    assert resposta.status_code == 413
    assert resposta.json()["codigo"] == "gravacao_grande_demais"
    _nada_gravado(ana, bateria, pasta_de_audios)


def test_arquivo_que_nao_e_audio_e_400(ana, pasta_de_audios):
    bateria = criar(ana)

    resposta = enviar(ana, bateria["id"], 1, b"isto nao e audio")

    assert resposta.status_code == 400
    assert resposta.json()["codigo"] == "gravacao_ilegivel"
    _nada_gravado(ana, bateria, pasta_de_audios)


def test_mais_de_62_segundos_e_400(ana, gravacao_de_teste, pasta_de_audios):
    bateria = criar(ana)

    resposta = enviar(ana, bateria["id"], 1, gravacao_de_teste("webm", 63).read_bytes())

    assert resposta.status_code == 400
    assert resposta.json()["codigo"] == "gravacao_longa_demais"
    _nada_gravado(ana, bateria, pasta_de_audios)


def test_um_pouco_alem_de_60_segundos_e_aceito(ana, gravacao_de_teste):
    """A tolerância de 2 s cobre o atraso entre o timer da tela zerar e o gravador fechar."""
    bateria = criar(ana)

    assert enviar(ana, bateria["id"], 1, gravacao_de_teste("webm", 61.5).read_bytes()).status_code == 200


def test_sem_o_arquivo_e_422(ana):
    bateria = criar(ana)

    assert ana.post(f"{URL}/{bateria['id']}/answers/1").status_code == 422


# --- Ordem e estado ---


def test_resposta_repetida_e_409(ana, audio):
    bateria = criar(ana)
    enviar(ana, bateria["id"], 1, audio)

    resposta = enviar(ana, bateria["id"], 1, audio)

    assert resposta.status_code == 409 and resposta.json()["codigo"] == "resposta_ja_enviada"


def test_pular_uma_pergunta_e_409(ana, audio, pasta_de_audios):
    bateria = criar(ana, 3)

    resposta = enviar(ana, bateria["id"], 2, audio)

    assert resposta.status_code == 409 and resposta.json()["codigo"] == "fora_de_ordem"
    assert arquivos_da_sessao(pasta_de_audios, bateria["id"]) == []


@pytest.mark.parametrize("ordem", [0, 3, 99])
def test_ordem_que_nao_existe_na_bateria_e_404(ana, audio, ordem):
    bateria = criar(ana, 2)

    assert enviar(ana, bateria["id"], ordem, audio).status_code == 404


def test_bateria_abandonada_nao_recebe_resposta(ana, audio):
    antiga = criar(ana)
    criar(ana)  # abandona a anterior

    resposta = enviar(ana, antiga["id"], 1, audio)

    assert resposta.status_code == 409 and resposta.json()["codigo"] == "bateria_encerrada"


def test_bateria_em_processamento_nao_recebe_resposta(ana, audio, engine_teste):
    bateria = criar(ana, 2)
    with Session(engine_teste) as session:
        sessao = session.get(SpeakingSession, bateria["id"])
        sessao.estado = PROCESSANDO
        session.add(sessao)
        session.commit()

    resposta = enviar(ana, bateria["id"], 1, audio)

    assert resposta.status_code == 409 and resposta.json()["codigo"] == "bateria_encerrada"


# --- Isolamento ---


def test_bateria_de_outra_conta_e_404_e_nada_e_gravado(ana, bruno, audio, pasta_de_audios):
    da_ana = criar(ana)

    resposta = enviar(bruno, da_ana["id"], 1, audio)

    assert resposta.status_code == 404
    _nada_gravado(ana, da_ana, pasta_de_audios)


# --- Abandono apaga os áudios (DS5) ---


def test_nova_bateria_apaga_os_audios_da_abandonada(ana, bruno, audio, pasta_de_audios):
    antiga = criar(ana, 2)
    enviar(ana, antiga["id"], 1, audio)
    do_bruno = criar(bruno, 2)
    enviar(bruno, do_bruno["id"], 1, audio)

    criar(ana)

    assert ana.get(f"{URL}/{antiga['id']}").json()["estado"] == ABANDONADA
    assert not (pasta_de_audios / str(antiga["id"])).exists()
    assert arquivos_da_sessao(pasta_de_audios, do_bruno["id"]) == ["1.pcm"]  # os do Bruno ficam


# --- Concorrência ---


def test_envio_simultaneo_da_mesma_resposta_nao_sobrescreve_o_primeiro(ana, audio, engine_teste, pasta_de_audios):
    """Simula a corrida: a 2ª requisição passou da conferência (ainda via a resposta pendente), mas a 1ª gravou antes.
    O UPDATE condicional não acha a linha pendente: 409, e o áudio da 1ª continua intacto."""
    bateria = criar(ana, 2)
    with Session(engine_teste) as session:
        sessao = session.get(SpeakingSession, bateria["id"])
        atrasada = speaking_respostas.conferir_envio(session, sessao, 1)  # conferiu antes de a 1ª gravar
        session.expunge(atrasada)

    enviar(ana, bateria["id"], 1, audio)  # a 1ª requisição grava
    original = speaking_arquivos.caminho_da_resposta(bateria["id"], 1).read_bytes()

    with Session(engine_teste) as session:
        sessao = session.get(SpeakingSession, bateria["id"])
        with pytest.raises(RespostaJaEnviada):
            speaking_respostas.registrar(session, sessao, atrasada, b"\x01" * 3200)

    assert speaking_arquivos.caminho_da_resposta(bateria["id"], 1).read_bytes() == original
    assert arquivos_da_sessao(pasta_de_audios, bateria["id"]) == ["1.pcm"]  # o temporário foi descartado
    with Session(engine_teste) as session:
        respostas = session.exec(select(SpeakingAnswer).where(SpeakingAnswer.sessao_id == bateria["id"])).all()
        assert sum(r.enviada_em is not None for r in respostas) == 1


@pytest.mark.parametrize("motivo", ["repetida", "fora_de_ordem", "outra_conta"])
def test_envio_recusado_pela_conferencia_nao_converte_o_arquivo(ana, bruno, audio, monkeypatch, motivo):
    """Bateria, dono, ordem e repetição são conferidos ANTES de ler e converter: um envio que seria recusado não
    gasta FFmpeg (o processamento mais caro do envio)."""
    bateria = criar(ana, 3)
    enviar(ana, bateria["id"], 1, audio)
    conversoes = []
    monkeypatch.setattr(speaking_respostas, "converter", lambda caminho: conversoes.append(caminho))
    cliente, ordem = {"repetida": (ana, 1), "fora_de_ordem": (ana, 3), "outra_conta": (bruno, 2)}[motivo]

    assert enviar(cliente, bateria["id"], ordem, audio).status_code in (404, 409)
    assert conversoes == []


def test_cada_envio_ganha_um_temporario_proprio(pasta_de_audios):
    """Dois envios simultâneos da mesma bateria nunca escrevem no mesmo arquivo temporário."""
    primeiro = speaking_arquivos.gravar_temporario(7, b"\x01" * 10)
    segundo = speaking_arquivos.gravar_temporario(7, b"\x02" * 10)

    assert primeiro != segundo
    assert primeiro.read_bytes() == b"\x01" * 10 and segundo.read_bytes() == b"\x02" * 10
    assert primeiro.parent == segundo.parent == pasta_de_audios / "7"
