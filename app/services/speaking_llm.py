"""Avaliação da bateria do Speaking pela LLM (Membro 2, S6). O prompt fica AQUI; o app/services/llm.py só é usado.

Uma chamada por bateria: perguntas + transcrições + métricas de todas as respostas com fala vão juntas, e a LLM
devolve fluência, clareza e conteúdo (nota 0–10 + comentário em português) para cada uma, mais um resumo.

- O schema é montado para cada bateria e exige exatamente as ordens enviadas: se a LLM avaliar respostas a menos (ou
  inventar uma), a validação falha e o llm.gerar_json tenta de novo uma vez, sozinho.
- Respostas com menos de MIN_PALAVRAS palavras não vão para a LLM: recebem nota 0 automática (sem gastar IA). Se
  nenhuma resposta tiver fala, não há chamada nenhuma.
- A nota geral de cada resposta é a média dos três critérios, calculada aqui (previsível e testável).
- Chamada bloqueante: roda dentro do processamento em segundo plano (speaking_processamento.py).
"""
from pydantic import BaseModel, Field, model_validator
from sqlmodel import Session, select

from app.models_speaking import SpeakingAnswer, SpeakingQuestion, SpeakingSession
from app.services import llm
from app.services.speaking_metricas import LIMITE_RESPOSTA

VERSAO_PROMPT = 1  # mude quando o prompt mudar: fica gravada com a avaliação (SpeakingSession.versao_prompt)
MIN_PALAVRAS = 3   # menos que isto não dá para avaliar fluência, clareza nem conteúdo
CRITERIOS = ("fluencia", "clareza", "conteudo")
COMENTARIO_SEM_FALA = "Não detectamos fala suficiente nesta resposta."
RESUMO_SEM_FALA = (
    "Não detectamos fala suficiente nas respostas desta bateria. Confira se o microfone certo está selecionado e "
    "tente de novo, falando por mais tempo."
)

INSTRUCOES = f"""Você avalia a fala em inglês de estudantes brasileiros que respondem perguntas de conversação \
(estilo da parte oral do IELTS/TOEFL), com até {LIMITE_RESPOSTA} segundos por resposta.

Você recebe, para cada resposta: a pergunta, a TRANSCRIÇÃO AUTOMÁTICA da fala e métricas medidas no áudio.
A transcrição foi feita por um reconhecedor de voz: não tem pontuação nem maiúsculas e pode ter palavras
reconhecidas errado. NÃO penalize pontuação, maiúsculas ou palavras que pareçam erro de reconhecimento.

Avalie cada resposta em três critérios, com nota inteira de 0 a 10:
- fluencia: ritmo, continuidade e hesitação. Use as métricas (palavras por minuto, pausas, demora para começar,
  parte do minuto usada). Referência: 100 a 160 palavras por minuto, poucas pausas longas, fala ocupando boa parte
  do minuto.
- clareza: se as ideias são compreensíveis e organizadas, com vocabulário e gramática que não atrapalham o
  entendimento.
- conteudo: se a resposta responde ao que foi perguntado e desenvolve a ideia (exemplos, razões, detalhes).

Escreva cada comentário EM PORTUGUÊS, curto (1 a 3 frases), concreto e encorajador, com uma sugestão de melhora.
Ao citar algo que o estudante disse, cite em inglês, entre aspas.
No "resumo", em português, dê uma visão geral da bateria: pontos fortes e as 2 ou 3 prioridades para melhorar.
Use exatamente as ordens das respostas recebidas."""


class Criterio(BaseModel):
    nota: int = Field(ge=0, le=10)
    comentario: str = Field(min_length=1, max_length=600)


class AvaliacaoResposta(BaseModel):
    ordem: int
    fluencia: Criterio
    clareza: Criterio
    conteudo: Criterio


class AvaliacaoBateria(BaseModel):
    respostas: list[AvaliacaoResposta]
    resumo: str = Field(min_length=1, max_length=1000)


def modelo_para(ordens: list[int]) -> type[AvaliacaoBateria]:
    """O schema desta bateria: exige uma avaliação para cada ordem enviada, nem a mais nem a menos."""
    esperadas = sorted(ordens)

    class AvaliacaoDestaBateria(AvaliacaoBateria):
        @model_validator(mode="after")
        def todas_as_respostas(self):
            recebidas = sorted(resposta.ordem for resposta in self.respostas)
            if recebidas != esperadas:
                raise ValueError(f"avalie exatamente as respostas de ordem {esperadas} (recebidas: {recebidas})")
            return self

    return AvaliacaoDestaBateria


def tem_fala(resposta: SpeakingAnswer) -> bool:
    return bool(resposta.metricas) and resposta.metricas.get("palavras", 0) >= MIN_PALAVRAS


def montar_mensagem(pares: list[tuple[SpeakingAnswer, SpeakingQuestion]]) -> str:
    blocos = []
    for resposta, pergunta in pares:
        m = resposta.metricas
        blocos.append(
            f"Resposta {resposta.ordem}\n"
            f"Pergunta: {pergunta.texto}\n"
            f"Transcrição: {resposta.transcricao}\n"
            f"Métricas: {m['palavras']} palavras; {m['duracao']} s de fala; {m['palavras_por_minuto']} palavras por "
            f"minuto; {m['pausas']} pausas acima de 0,5 s (total {m['tempo_em_pausas']} s, maior "
            f"{m['maior_pausa']} s); começou a falar após {m['inicio_fala']} s; "
            f"usou {m['percentual_tempo']}% do minuto."
        )
    return "\n\n".join(blocos)


def _criterio_sem_fala() -> dict:
    return {"nota": 0, "comentario": COMENTARIO_SEM_FALA}


def avaliar(session: Session, sessao: SpeakingSession) -> None:
    """Avalia as respostas transcritas da bateria e grava o resultado (sem commit: quem chama decide).
    Falhas da LLM (llm.ErroLLM) sobem para quem chama, sem gravar nada pela metade."""
    pares = list(session.exec(
        select(SpeakingAnswer, SpeakingQuestion)
        .join(SpeakingQuestion, SpeakingQuestion.id == SpeakingAnswer.pergunta_id)
        .where(SpeakingAnswer.sessao_id == sessao.id)
        .order_by(SpeakingAnswer.ordem)
    ).all())
    com_fala = [(resposta, pergunta) for resposta, pergunta in pares if tem_fala(resposta)]

    avaliacoes: dict[int, dict] = {}
    resumo = RESUMO_SEM_FALA
    if com_fala:
        resultado = llm.gerar_json(
            sistema=INSTRUCOES,
            usuario=montar_mensagem(com_fala),
            modelo=modelo_para([resposta.ordem for resposta, _ in com_fala]),
        )
        avaliacoes = {item.ordem: item.model_dump(include=set(CRITERIOS)) for item in resultado.respostas}
        resumo = resultado.resumo

    for resposta, _ in pares:
        avaliacao = avaliacoes.get(resposta.ordem) or {criterio: _criterio_sem_fala() for criterio in CRITERIOS}
        resposta.avaliacao = avaliacao
        resposta.nota_geral = round(sum(avaliacao[c]["nota"] for c in CRITERIOS) / len(CRITERIOS), 1)
        session.add(resposta)
    sessao.resumo = resumo
    sessao.modelo_llm = llm.modelo_em_uso() if com_fala else None
    sessao.versao_prompt = VERSAO_PROMPT if com_fala else None
    session.add(sessao)
