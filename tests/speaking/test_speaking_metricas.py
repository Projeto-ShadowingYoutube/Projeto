"""S2: métricas temporais (app/services/speaking_metricas.py). Funções puras: palavras inventadas, sem áudio."""
import pytest

from app.services.speaking_metricas import LIMIAR_PAUSA, calcular


def test_sem_fala_tudo_zerado():
    assert calcular([]) == {
        "palavras": 0, "inicio_fala": None, "duracao": 0.0, "palavras_por_minuto": 0.0,
        "pausas": 0, "tempo_em_pausas": 0.0, "maior_pausa": 0.0, "percentual_tempo": 0.0,
    }


def test_fala_tipica():
    # 6 palavras de 2,0 s a 5,0 s (3 s de fala), com uma pausa de 1,0 s entre "dog" e "and".
    palavras = [("i", 2.0, 2.2), ("have", 2.2, 2.5), ("a", 2.5, 2.6), ("dog", 2.6, 3.0),
                ("and", 4.0, 4.3), ("cat", 4.3, 5.0)]

    metricas = calcular(palavras)

    assert metricas == {
        "palavras": 6, "inicio_fala": 2.0, "duracao": 3.0, "palavras_por_minuto": 120.0,
        "pausas": 1, "tempo_em_pausas": 1.0, "maior_pausa": 1.0, "percentual_tempo": 5.0,
    }


def test_uma_palavra_so():
    metricas = calcular([("hello", 1.0, 1.5)])

    assert metricas["palavras"] == 1 and metricas["duracao"] == 0.5
    assert metricas["palavras_por_minuto"] == 120.0 and metricas["pausas"] == 0


def test_palavra_sem_duracao_nao_divide_por_zero():
    assert calcular([("uh", 1.0, 1.0)])["palavras_por_minuto"] == 0.0


@pytest.mark.parametrize("intervalo, conta", [(LIMIAR_PAUSA, False), (0.51, True), (0.2, False)])
def test_pausa_e_maior_que_o_limiar(intervalo, conta):
    metricas = calcular([("a", 0.0, 1.0), ("b", 1.0 + intervalo, 2.0 + intervalo)])

    assert metricas["pausas"] == (1 if conta else 0)


def test_varias_pausas_somadas_e_a_maior():
    palavras = [("a", 0, 1), ("b", 2, 3), ("c", 3.6, 4), ("d", 7, 8)]  # pausas de 1,0 / 0,6 / 3,0 s

    metricas = calcular(palavras)

    assert (metricas["pausas"], metricas["tempo_em_pausas"], metricas["maior_pausa"]) == (3, 4.6, 3.0)


def test_fala_alem_do_limite_fica_em_100_por_cento():
    assert calcular([("a", 0.0, 1.0), ("b", 70.0, 75.0)])["percentual_tempo"] == 100.0


def test_limite_diferente_muda_o_percentual():
    assert calcular([("a", 0.0, 15.0)], limite=30)["percentual_tempo"] == 50.0


def test_palavras_fora_de_ordem_sao_ordenadas():
    em_ordem = [("i", 1.0, 1.2), ("am", 1.3, 1.5), ("here", 2.5, 3.0)]

    assert calcular(list(reversed(em_ordem))) == calcular(em_ordem)


def test_aceita_listas_como_as_gravadas_no_banco():
    """A coluna SpeakingAnswer.palavras volta do JSON como listas, não tuplas."""
    assert calcular([["hi", 0.5, 1.0]]) == calcular([("hi", 0.5, 1.0)])
