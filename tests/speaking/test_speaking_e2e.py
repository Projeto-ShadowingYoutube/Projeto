"""S9: o Speaking num navegador de verdade (Playwright), no Chromium E no Firefox (DS8).

Opcionais, como os da base (são lentos e exigem os navegadores do Playwright). Para rodar:
    pip install -r requirements-dev.txt && python -m playwright install chromium firefox
    E2E=1 pytest tests/speaking/test_speaking_e2e.py        (PowerShell: $env:E2E="1"; pytest ...)

- Servidor uvicorn real, numa thread, com um banco SQLite temporário criado pelas MIGRAÇÕES (as 30 perguntas da 0202
  são as de verdade). A LLM é a llm_falsa e o Vosk é o vosk_falso (fixtures do projeto): nada sai para a rede.
- Microfone falso: o Chromium e o Firefox geram um áudio sintético, sem pedir permissão. O MediaRecorder grava de
  verdade e o servidor converte com o FFmpeg de verdade.
- Relógio controlado (page.clock): os 15 s de preparo e os 60 s de resposta são adiantados, sem esperar de verdade.
- Um script injetado na página guarda as faixas do microfone (window.__faixas), para conferir que ele é desligado.
"""
import os
import re
import threading
import time

import pytest

if not os.environ.get("E2E"):
    pytest.skip("testes de navegador desligados (defina E2E=1)", allow_module_level=True)

pytest.importorskip("playwright.sync_api")
import uvicorn  # noqa: E402
from playwright.sync_api import expect, sync_playwright  # noqa: E402
from sqlmodel import Session, create_engine  # noqa: E402

from app import config, db, migrar  # noqa: E402
from app.main import app  # noqa: E402
from app.services import alinhamento, llm  # noqa: E402

from .conftest import avaliacao_valida  # noqa: E402

SENHA = "senha-forte-123"
FALA = [("i", 0.5, 0.7), ("really", 0.7, 1.1), ("like", 1.1, 1.4), ("my", 1.4, 1.6), ("city", 1.6, 2.1)]

# Antes de qualquer script da página: guarda as faixas de cada getUserMedia (para conferir que foram encerradas) e,
# se window.__negarMicrofone estiver ligado, simula a pessoa negando a permissão.
SCRIPT_MICROFONE = """
window.__faixas = [];
const original = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
navigator.mediaDevices.getUserMedia = async (restricoes) => {
    if (localStorage.getItem("negarMicrofone")) throw new DOMException("negado", "NotAllowedError");
    const stream = await original(restricoes);
    window.__faixas.push(...stream.getTracks());
    return stream;
};
"""


def _porta_livre() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def servidor(tmp_path, monkeypatch, llm_falsa, vosk_falso):
    """URL de um servidor real do app, com banco próprio (migrado), LLM falsa e Vosk falso."""
    url_banco = f"sqlite:///{tmp_path / 'e2e.db'}"
    migrar.migrar(url_banco)
    engine = create_engine(url_banco, connect_args=db.opcoes_de_conexao(url_banco))

    def sessao():
        with Session(engine) as session:
            yield session

    monkeypatch.setattr(migrar, "verificar_banco", lambda: None)
    app.dependency_overrides[db.get_session] = sessao
    vosk_falso.padrao = FALA

    porta = _porta_livre()
    servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=porta, log_level="warning"))
    thread = threading.Thread(target=servidor.run, daemon=True)
    thread.start()
    while not servidor.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{porta}"
    servidor.should_exit = True
    thread.join(5)
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture(params=["chromium", "firefox"])
def navegador(request):
    with sync_playwright() as p:
        if request.param == "chromium":
            instancia = p.chromium.launch(
                args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                      "--autoplay-policy=no-user-gesture-required"],
            )
        else:
            instancia = p.firefox.launch(firefox_user_prefs={
                "media.navigator.streams.fake": True,
                "media.navigator.permission.disabled": True,
            })
        yield instancia
        instancia.close()


@pytest.fixture()
def aba(navegador, servidor):
    contexto = navegador.new_context()
    pagina = contexto.new_page()
    pagina.add_init_script(SCRIPT_MICROFONE)
    pagina.clock.install()  # setTimeout/setInterval/Date controlados pelo teste
    _cadastrar(pagina, servidor, "ana@exemplo.com")
    yield pagina
    contexto.close()


def _cadastrar(pagina, base, email):
    pagina.goto(f"{base}/cadastro")
    expect(pagina.locator("button[type=submit]")).to_be_enabled()
    pagina.fill("#email", email)
    pagina.fill("#senha", SENHA)
    pagina.fill("#confirmacao", SENHA)
    pagina.click("button[type=submit]")
    expect(pagina.locator(".nav-usuario")).to_have_text(email)


def _abrir_speaking(pagina):
    pagina.click("button.nav-btn[hx-get='/speaking']")  # o botão da navbar (S8)
    expect(pagina.locator('[data-tela="inicio"]')).to_be_visible()
    expect(pagina.locator("[data-comecar]")).to_be_enabled()


def _comecar(pagina, quantidade):
    # Clica no cartão (label), como a pessoa faz: o rádio é invisível, e check(force=True) não espera o fade-in da
    # tela (translateY de 0,25 s) terminar; no Firefox o clique caía fora do cartão e a opção não mudava.
    radio = pagina.locator(f'input[name="quantidade"][value="{quantidade}"]')
    pagina.locator("label.speaking-opcao", has=radio).click()
    expect(radio).to_be_checked()
    pagina.click("[data-comecar]")


def _tela(pagina, nome):
    return pagina.locator(f'[data-tela="{nome}"]')


def _esperar_gravando(pagina):
    """Preparo de 15 s (adiantado pelo relógio) e o começo automático da gravação."""
    expect(_tela(pagina, "bateria").locator("[data-fase]")).to_have_text("Prepare-se")
    expect(_tela(pagina, "bateria").locator("[data-timer]")).to_have_text("0:15")
    pagina.clock.run_for(15_000)
    expect(_tela(pagina, "bateria").locator("[data-fase]")).to_have_text("● Gravando")
    expect(_tela(pagina, "bateria").locator("[data-timer]")).to_have_text("1:00")
    expect(_tela(pagina, "bateria").locator("[data-terminar]")).to_be_visible()
    pagina.wait_for_timeout(1200)  # tempo REAL: o MediaRecorder precisa gravar algum áudio


def _esperar_resultado(pagina):
    """A tela consulta o andamento a cada 2 s (relógio controlado) até o resultado aparecer sozinho."""
    for _ in range(30):
        if _tela(pagina, "resultado").is_visible():
            return
        pagina.clock.run_for(2_000)
        pagina.wait_for_timeout(200)
    expect(_tela(pagina, "resultado")).to_be_visible()


def _cota_speaking(pagina, base):
    return pagina.request.get(f"{base}/api/llm/situacao").json()["cotas"]["speaking"]["restantes"]


# --- Cenários ---


def test_one_minute_talk_grava_sozinho_para_sozinho_e_mostra_o_resultado(aba, servidor, llm_falsa, monkeypatch):
    llm_falsa.responder(avaliacao_valida([1], notas=(7, 8, 6), resumo="Muito bem: desenvolva mais as ideias."))
    # Transcrição lenta (3 s reais): a 1ª consulta da tela (2 s) ainda acha "processando" e ela precisa consultar de
    # novo até o resultado aparecer (sem isto, o processamento falso termina antes da 1ª consulta).
    reconhecer = alinhamento.reconhecer

    def reconhecer_devagar(pcm, vocabulario=None):
        time.sleep(3)
        return reconhecer(pcm, vocabulario)

    monkeypatch.setattr(alinhamento, "reconhecer", reconhecer_devagar)
    _abrir_speaking(aba)
    expect(aba.locator(".aviso-ia")).to_contain_text("provedor externo de inteligência artificial")

    _comecar(aba, 1)
    expect(_tela(aba, "bateria").locator("[data-progresso]")).to_have_text("One Minute Talk")
    _esperar_gravando(aba)
    aba.clock.run_for(60_000)  # fim dos 60 s: a gravação para e é enviada SEM clique
    expect(_tela(aba, "processando")).to_be_visible()
    _esperar_resultado(aba)

    resultado = _tela(aba, "resultado")
    expect(resultado.locator("[data-resumo]")).to_have_text("Muito bem: desenvolva mais as ideias.")
    expect(resultado.locator("[data-nota-media]")).to_contain_text("7")
    cartao = resultado.locator(".speaking-cartao")
    expect(cartao).to_have_count(1)
    expect(cartao.locator(".speaking-criterio-nome")).to_have_text(["Fluência", "Clareza", "Conteúdo"])
    expect(cartao.locator(".speaking-transcricao-texto")).to_have_text("i really like my city")
    expect(cartao.locator(".speaking-metrica").first).to_have_text("1,6 s de fala")
    expect(resultado.locator("[data-falha]")).to_be_hidden()
    assert aba.evaluate("window.__faixas.length > 0 && window.__faixas.every((f) => f.readyState === 'ended')")
    assert re.search(r"/speaking\?bateria=\d+$", aba.url)


def test_bateria_de_3_terminar_antes_recarregar_no_meio_e_historico(aba, servidor, llm_falsa):
    llm_falsa.responder(avaliacao_valida([1, 2, 3], notas=(6, 6, 6)))
    _abrir_speaking(aba)
    _comecar(aba, 3)

    _esperar_gravando(aba)
    aba.click("[data-terminar]")  # para antes dos 60 s
    expect(_tela(aba, "bateria").locator("[data-progresso]")).to_have_text("Pergunta 2 de 3")
    expect(_tela(aba, "bateria").locator("[data-fase]")).to_have_text("Prepare-se")

    aba.reload()  # no meio da bateria: o microfone precisa de um novo clique
    expect(_tela(aba, "retomar")).to_be_visible()
    expect(_tela(aba, "retomar").locator("[data-retomar-texto]")).to_contain_text("pergunta 2 de 3")
    aba.click("[data-retomar]")
    expect(_tela(aba, "bateria").locator("[data-progresso]")).to_have_text("Pergunta 2 de 3")
    for proxima in ("Pergunta 3 de 3", None):
        _esperar_gravando(aba)
        aba.click("[data-terminar]")
        if proxima:
            expect(_tela(aba, "bateria").locator("[data-progresso]")).to_have_text(proxima)
    _esperar_resultado(aba)

    expect(_tela(aba, "resultado").locator(".speaking-cartao")).to_have_count(3)
    expect(_tela(aba, "resultado").locator("[data-resultado-tipo]")).to_have_text("3 perguntas")
    aba.click("[data-tela='resultado'] [data-voltar]")  # "Nova bateria" → início, com o histórico
    item = _tela(aba, "inicio").locator(".speaking-item")
    expect(item).to_have_count(1)
    expect(item.locator(".speaking-item-estado")).to_have_text("concluída")
    expect(item.locator(".speaking-item-nota")).to_have_text("6/10")


def test_microfone_negado_mostra_o_erro_e_nao_gasta_a_cota(aba, servidor):
    _abrir_speaking(aba)
    cota = _cota_speaking(aba, servidor)
    aba.evaluate("localStorage.setItem('negarMicrofone', '1')")

    _comecar(aba, 1)

    erro = _tela(aba, "inicio").locator("[data-erro]")
    expect(erro).to_be_visible()
    expect(erro).to_contain_text("Permita o uso do microfone")
    expect(aba.locator("[data-comecar]")).to_be_enabled()
    assert _cota_speaking(aba, servidor) == cota
    assert aba.request.get(f"{servidor}/api/speaking/sessions").json() == []


def test_sair_durante_a_gravacao_desliga_o_microfone(aba, servidor):
    _abrir_speaking(aba)
    _comecar(aba, 1)
    _esperar_gravando(aba)
    assert aba.evaluate("window.__faixas.some((f) => f.readyState === 'live')")

    aba.click("button.nav-btn[hx-get='/decks']")  # outra página, pela navbar (HTMX: a limpeza da página roda)

    expect(aba).to_have_url(re.compile(r"/decks$"))
    assert aba.evaluate("window.__faixas.every((f) => f.readyState === 'ended')")


def test_erro_da_llm_mostra_a_faixa_e_tentar_de_novo_resolve(aba, servidor, llm_falsa):
    llm_falsa.falhar(llm.LLMTempoEsgotado())
    _abrir_speaking(aba)
    _comecar(aba, 1)
    _esperar_gravando(aba)
    aba.click("[data-terminar]")
    _esperar_resultado(aba)

    falha = _tela(aba, "resultado").locator("[data-falha]")
    expect(falha).to_be_visible()
    expect(falha).to_contain_text("A avaliação demorou demais")
    expect(_tela(aba, "resultado").locator(".speaking-transcricao-texto")).to_have_text("i really like my city")
    llm_falsa.responder(avaliacao_valida([1], notas=(9, 9, 9)))

    falha.locator("[data-tentar-de-novo]").click()
    expect(_tela(aba, "processando")).to_be_visible()
    _esperar_resultado(aba)

    expect(_tela(aba, "resultado").locator("[data-falha]")).to_be_hidden()
    expect(_tela(aba, "resultado").locator("[data-nota-media]")).to_contain_text("9")


def test_sem_ia_configurada_o_botao_fica_desligado_com_explicacao(aba, servidor, monkeypatch):
    monkeypatch.setattr(config, "LLM_CHAVE", "")
    aba.click("button.nav-btn[hx-get='/speaking']")

    expect(_tela(aba, "inicio").locator("[data-erro]")).to_contain_text("não estão configuradas")
    expect(aba.locator("[data-comecar]")).to_be_disabled()
