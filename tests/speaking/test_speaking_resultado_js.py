"""S8: funções puras do resultado (static/js/componentes/speaking-resultado.js), executadas de verdade com o Deno.

O Deno roda JavaScript fora do navegador. Ele fica em venv/bin/deno nesta máquina; sem ele, estes testes são pulados
(o fluxo da tela é testado no navegador no S9).
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app import config

MODULO = config.PASTA_STATIC / "js" / "componentes" / "speaking-resultado.js"
DENO = shutil.which("deno") or shutil.which("deno", path=str(Path(sys.executable).parent))

pytestmark = pytest.mark.skipif(DENO is None, reason="Deno não instalado: funções do resultado não executadas")

# Lê os casos (JSON) da entrada, chama a função pedida em cada um e escreve os resultados (JSON) na saída.
SCRIPT = """
const modulo = await import(Deno.args[0]);
const casos = JSON.parse(new TextDecoder().decode(await new Response(Deno.stdin.readable).arrayBuffer()));
console.log(JSON.stringify(casos.map(([funcao, ...args]) => modulo[funcao](...args) ?? null)));
"""


def executar(*casos):
    resultado = subprocess.run(
        [DENO, "eval", "--quiet", SCRIPT, MODULO.as_uri()],
        input=json.dumps(casos), capture_output=True, text=True, timeout=60,
    )
    assert resultado.returncode == 0, resultado.stderr
    return json.loads(resultado.stdout)


METRICAS = {"palavras": 32, "inicio_fala": 1.2, "duracao": 14.25, "palavras_por_minuto": 134.7, "pausas": 2,
            "tempo_em_pausas": 1.6, "maior_pausa": 1.0, "percentual_tempo": 23.75}


def test_etiquetas_das_metricas_em_portugues():
    [etiquetas] = executar(["etiquetasDasMetricas", METRICAS])

    assert etiquetas == [
        "14,3 s de fala", "135 palavras/min", "2 pausas longas (maior: 1 s)", "Começou após 1,2 s",
        "Usou 24% do minuto",
    ]


def test_etiquetas_no_singular_sem_pausas_e_sem_fala():
    uma, nenhuma, sem_fala, sem_metricas = executar(
        ["etiquetasDasMetricas", {**METRICAS, "pausas": 1, "maior_pausa": 0.75}],
        ["etiquetasDasMetricas", {**METRICAS, "pausas": 0, "maior_pausa": 0}],
        ["etiquetasDasMetricas", {**METRICAS, "palavras": 0}],
        ["etiquetasDasMetricas", None],
    )

    assert uma[2] == "1 pausa longa (maior: 0,8 s)"
    assert nenhuma[2] == "Nenhuma pausa longa"
    assert sem_fala == ["Nenhuma fala detectada"]
    assert sem_metricas == []


def test_media_ignora_respostas_sem_nota():
    resultados = executar(
        ["mediaDasNotas", [{"nota_geral": 6}, {"nota_geral": 7.5}, {"nota_geral": None}]],
        ["mediaDasNotas", [{"nota_geral": None}]],
        ["mediaDasNotas", [{"nota_geral": 0}, {"nota_geral": 10}, {"nota_geral": 3.3}]],
    )

    assert resultados == [6.8, None, 4.4]


@pytest.mark.parametrize("codigo", [
    "transcricao_indisponivel", "audio_indisponivel", "erro_interno", "processamento_interrompido",
    "llm_indisponivel", "llm_tempo_esgotado", "llm_resposta_invalida", "llm_nao_configurada",
])
def test_cada_codigo_de_erro_do_servidor_tem_mensagem_propria(codigo):
    [mensagem, generica] = executar(["mensagemDoErro", codigo], ["mensagemDoErro", "codigo_que_nao_existe"])

    assert mensagem != generica and len(mensagem) > 20


def test_codigos_de_erro_do_js_sao_os_do_servidor():
    """Os códigos que o processamento grava (speaking_processamento + os da LLM) são os que a tela conhece."""
    from app.services import llm, speaking_processamento

    do_servidor = {speaking_processamento.TRANSCRICAO_INDISPONIVEL, speaking_processamento.AUDIO_INDISPONIVEL,
                   speaking_processamento.ERRO_INTERNO, speaking_processamento.PROCESSAMENTO_INTERROMPIDO}
    do_servidor |= {erro.codigo for erro in (llm.LLMIndisponivel, llm.LLMTempoEsgotado, llm.LLMRespostaInvalida,
                                             llm.LLMNaoConfigurada)}
    mensagens = executar(*(["mensagemDoErro", codigo] for codigo in sorted(do_servidor)))
    [generica] = executar(["mensagemDoErro", "x"])

    assert generica not in mensagens


def test_tipo_da_bateria_e_data_curta():
    assert executar(
        ["tipoDaBateria", {"one_minute_talk": True, "quantidade_perguntas": 1}],
        ["tipoDaBateria", {"one_minute_talk": False, "quantidade_perguntas": 3}],
        ["dataCurta", "2026-11-28T18:17:40.421024"],
        ["formatarNumero", 1234.56],
        ["formatarNumero", 7],
    ) == ["One Minute Talk", "3 perguntas", "28/11 18:17", "1.234,6", "7"]


def test_nomes_dos_estados_cobrem_todos_os_do_servidor():
    from app.models_speaking import ESTADOS

    resultado = subprocess.run(
        [DENO, "eval", "--quiet",
         "const m = await import(Deno.args[0]); console.log(JSON.stringify(Object.keys(m.NOMES_DOS_ESTADOS)))",
         MODULO.as_uri()],
        capture_output=True, text=True, timeout=60,
    )
    assert sorted(json.loads(resultado.stdout)) == sorted(ESTADOS)
