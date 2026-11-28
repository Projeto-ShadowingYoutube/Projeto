"""Métricas temporais de uma resposta do Speaking (Membro 2, S2), a partir dos tempos de cada palavra.

Funções puras: recebem [(palavra, inicio, fim)] (o que o Vosk devolve, ou a coluna SpeakingAnswer.palavras) e não
dependem de áudio. Assim são testadas em milissegundos e podem ser recalculadas depois que o áudio foi apagado.

- duracao: da primeira à última palavra (o trecho falado). A espera até começar fica à parte, em inicio_fala.
- palavras_por_minuto: palavras ÷ duração × 60 (velocidade da fala, com as pausas).
- pausas: intervalos entre palavras MAIORES que LIMIAR_PAUSA.
- percentual_tempo: duração ÷ limite × 100, no máximo 100.
"""
from collections.abc import Sequence

LIMITE_RESPOSTA = 60  # segundos de cada resposta
LIMIAR_PAUSA = 0.5    # segundos: silêncio entre palavras acima disto é uma pausa


def calcular(palavras: Sequence[Sequence], limite: float = LIMITE_RESPOSTA) -> dict:
    """Métricas de uma resposta. `palavras`: [(palavra, inicio, fim)], em segundos desde o início da gravação."""
    ordenadas = sorted(palavras, key=lambda palavra: palavra[1])
    if not ordenadas:
        return {
            "palavras": 0, "inicio_fala": None, "duracao": 0.0, "palavras_por_minuto": 0.0,
            "pausas": 0, "tempo_em_pausas": 0.0, "maior_pausa": 0.0, "percentual_tempo": 0.0,
        }

    inicio, fim = ordenadas[0][1], max(palavra[2] for palavra in ordenadas)
    duracao = max(0.0, fim - inicio)
    intervalos = [depois[1] - antes[2] for antes, depois in zip(ordenadas, ordenadas[1:])]
    pausas = [intervalo for intervalo in intervalos if intervalo > LIMIAR_PAUSA]

    return {
        "palavras": len(ordenadas),
        "inicio_fala": round(inicio, 2),
        "duracao": round(duracao, 2),
        "palavras_por_minuto": round(len(ordenadas) / duracao * 60, 1) if duracao > 0 else 0.0,
        "pausas": len(pausas),
        "tempo_em_pausas": round(sum(pausas), 2),
        "maior_pausa": round(max(pausas, default=0.0), 2),
        "percentual_tempo": round(min(100.0, duracao / limite * 100), 1),
    }
