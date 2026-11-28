"""S7: página /speaking (login, telas, encaixes na base, arquivos estáticos) e regras do front que dá para conferir
sem navegador (nada de innerHTML). O fluxo na tela (microfone, timers) é testado no navegador no S9."""
import re
from urllib.parse import urlencode

import pytest

from app import config

HTMX = {"HX-Request": "true"}
TELAS = ("inicio", "bateria", "retomar", "processando", "resultado")
JS_DO_SPEAKING = [
    config.PASTA_STATIC / "js" / "paginas" / "speaking.js",
    config.PASTA_STATIC / "js" / "componentes" / "speaking-gravador.js",
    config.PASTA_STATIC / "js" / "nucleo" / "api-speaking.js",
    config.PASTA_STATIC / "js" / "componentes" / "speaking-resultado.js",
]


def test_sem_login_abrir_a_pagina_leva_ao_login(client):
    resposta = client.get("/speaking?bateria=3", follow_redirects=False)

    assert resposta.status_code == 303
    assert resposta.headers["location"] == f"/login?{urlencode({'proximo': '/speaking?bateria=3'})}"


def test_sem_login_navegacao_htmx_recebe_hx_redirect(client):
    resposta = client.get("/speaking", headers=HTMX, follow_redirects=False)

    assert resposta.headers["hx-redirect"].startswith("/login?proximo=")


def test_logado_recebe_a_pagina_com_as_telas(entrar_como):
    miolo = entrar_como("ana@exemplo.com").get("/speaking", headers=HTMX)

    assert miolo.status_code == 200
    assert miolo.headers["cache-control"] == "no-store"
    assert 'data-pagina="speaking"' in miolo.text
    telas = re.findall(r'<section[^>]*data-tela="(\w+)"[^>]*>(.*?)</section>', miolo.text, re.DOTALL)
    assert [nome for nome, _ in telas] == list(TELAS)
    for nome, conteudo in telas:
        assert "data-erro" in conteudo, f"a tela {nome} precisa do seu espaço de erro"


def test_opcoes_de_quantidade_um_tres_e_cinco(entrar_como):
    miolo = entrar_como("ana@exemplo.com").get("/speaking", headers=HTMX).text

    assert re.findall(r'name="quantidade" value="(\d+)"', miolo) == ["1", "3", "5"]
    assert "One Minute Talk" in miolo


def test_carga_completa_usa_o_base_com_o_css_e_o_js_do_speaking(entrar_como):
    pagina = entrar_como("ana@exemplo.com").get("/speaking").text

    assert '<link rel="stylesheet" href="/static/css/speaking.css">' in pagina
    assert 'src="/static/js/main.js"' in pagina


def test_main_js_importa_a_pagina_do_speaking():
    main_js = (config.PASTA_STATIC / "js" / "main.js").read_text(encoding="utf-8")

    assert re.search(r'^import "\./paginas/speaking\.js";$', main_js, re.MULTILINE)


@pytest.mark.parametrize("caminho", [
    "/static/css/speaking.css", "/static/js/paginas/speaking.js",
    "/static/js/componentes/speaking-gravador.js", "/static/js/nucleo/api-speaking.js",
    "/static/js/componentes/speaking-resultado.js",
])
def test_arquivos_estaticos_sao_servidos(client, caminho):
    assert client.get(caminho).status_code == 200


@pytest.mark.parametrize("arquivo", JS_DO_SPEAKING, ids=lambda caminho: caminho.name)
def test_js_do_speaking_nunca_usa_innerhtml(arquivo):
    """Perguntas e mensagens vêm do servidor: entram só com textContent (proteção contra XSS)."""
    codigo = re.sub(r"//.*", "", arquivo.read_text(encoding="utf-8"))  # só o código, sem os comentários

    assert "innerHTML" not in codigo and "outerHTML" not in codigo and "insertAdjacentHTML" not in codigo


def test_imports_dos_js_apontam_para_arquivos_que_existem():
    """Um import com caminho errado quebra a página inteira (e o main.js), sem erro em nenhum teste Python."""
    for arquivo in JS_DO_SPEAKING:
        for caminho in re.findall(r'from "(\.[^"]+)"', arquivo.read_text(encoding="utf-8")):
            assert (arquivo.parent / caminho).resolve().is_file(), f"{arquivo.name}: import {caminho} não existe"


def test_tempos_da_tela_batem_com_os_do_servidor():
    """15 s de preparo e 60 s de resposta na tela; o servidor aceita até 60 + tolerância (S4)."""
    from app.services import speaking_respostas
    from app.services.speaking_metricas import LIMITE_RESPOSTA

    codigo = JS_DO_SPEAKING[0].read_text(encoding="utf-8")

    assert "const PREPARO_SEGUNDOS = 15;" in codigo
    assert f"const RESPOSTA_SEGUNDOS = {LIMITE_RESPOSTA};" in codigo
    assert speaking_respostas.DURACAO_MAXIMA > LIMITE_RESPOSTA


def test_imports_nomeados_existem_nos_modulos():
    """Cada nome importado (ex.: { abrirMicrofone }) precisa ser exportado pelo módulo de origem."""
    for arquivo in JS_DO_SPEAKING:
        codigo = arquivo.read_text(encoding="utf-8")
        for nomes, caminho in re.findall(r'import \{([^}]+)\} from "(\.[^"]+)"', codigo):
            origem = (arquivo.parent / caminho).resolve().read_text(encoding="utf-8")
            for nome in (n.strip() for n in nomes.split(",") if n.strip()):
                assert re.search(rf"export (?:async )?(?:function|const|class|let) {nome}\b", origem), (
                    f"{arquivo.name}: {nome} não é exportado por {caminho}"
                )


def test_resultado_tem_falha_com_tentar_de_novo_e_inicio_tem_historico(entrar_como):
    miolo = entrar_como("ana@exemplo.com").get("/speaking", headers=HTMX).text

    resultado = re.search(r'data-tela="resultado".*?</section>', miolo, re.DOTALL).group(0)
    assert "data-falha" in resultado and "data-tentar-de-novo" in resultado and "data-cartoes" in resultado
    inicio = re.search(r'data-tela="inicio".*?</section>', miolo, re.DOTALL).group(0)
    assert "data-historico" in inicio


def test_navbar_tem_o_botao_do_speaking(entrar_como):
    pagina = entrar_como("ana@exemplo.com").get("/speaking").text

    assert re.search(r'<button class="nav-btn" hx-get="/speaking" hx-target="main" hx-push-url="true">', pagina)
