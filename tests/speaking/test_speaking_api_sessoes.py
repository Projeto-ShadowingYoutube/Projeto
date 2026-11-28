"""S3: API da bateria (app/api/speaking.py + app/services/speaking_sessoes.py).

A LLM fica "configurada" pela fixture llm_falsa (nenhuma chamada é feita neste bloco). A cota é zerada a cada teste
(fixture automática cota_nova, em tests/speaking/conftest.py).
"""
import pytest
from sqlmodel import Session, select

from app.models_speaking import ABANDONADA, EM_ANDAMENTO, SpeakingAnswer, SpeakingQuestion, SpeakingSession

URL = "/api/speaking/sessions"


@pytest.fixture()
def ana(entrar_como, perguntas, llm_falsa):
    return entrar_como("ana@exemplo.com")


@pytest.fixture()
def bruno(entrar_como, perguntas, llm_falsa):
    return entrar_como("bruno@exemplo.com")


def criar(cliente, quantidade=3):
    resposta = cliente.post(URL, json={"quantidade": quantidade})
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


# --- Criar ---


@pytest.mark.parametrize("quantidade", [1, 3, 10])
def test_cria_bateria_com_perguntas_distintas_na_ordem(ana, perguntas, quantidade):
    corpo = criar(ana, quantidade)

    assert corpo["estado"] == EM_ANDAMENTO
    assert corpo["quantidade_perguntas"] == quantidade
    assert corpo["one_minute_talk"] is (quantidade == 1)
    assert corpo["proxima_ordem"] == 1
    assert [r["ordem"] for r in corpo["respostas"]] == list(range(1, quantidade + 1))
    ids = [r["pergunta"]["id"] for r in corpo["respostas"]]
    assert len(set(ids)) == quantidade  # sem repetir na mesma bateria
    ativas = {p.id for p in perguntas if p.ativa}
    assert set(ids) <= ativas
    for resposta in corpo["respostas"]:
        assert resposta["enviada"] is False and resposta["transcricao"] is None and resposta["avaliacao"] is None


def test_grava_sessao_e_respostas_no_banco(ana, engine_teste):
    corpo = criar(ana, 3)

    with Session(engine_teste) as session:
        sessao = session.get(SpeakingSession, corpo["id"])
        respostas = session.exec(select(SpeakingAnswer).where(SpeakingAnswer.sessao_id == sessao.id)).all()
    assert sessao.estado == EM_ANDAMENTO and sessao.quantidade_perguntas == 3
    assert sorted(r.ordem for r in respostas) == [1, 2, 3]


def test_pergunta_inativa_nunca_e_sorteada(ana, perguntas):
    inativa = next(p for p in perguntas if not p.ativa)
    sorteadas = set()
    for _ in range(4):  # 4 × 10 = 40 sorteios entre 12 ativas: a inativa apareceria se fosse elegível
        sorteadas |= {r["pergunta"]["id"] for r in criar(ana, 10)["respostas"]}

    assert inativa.id not in sorteadas


@pytest.mark.parametrize("corpo", [
    {"quantidade": 0}, {"quantidade": 11}, {"quantidade": "3"}, {"quantidade": 2.5}, {"quantidade": True},
    {}, {"quantidade": 3, "estado": "concluida"},
])
def test_corpo_invalido_e_422(ana, corpo):
    resposta = ana.post(URL, json=corpo)

    assert resposta.status_code == 422
    assert resposta.json()["codigo"] == "dados_invalidos"


def test_menos_perguntas_ativas_que_o_pedido_e_503(ana, engine_teste):
    with Session(engine_teste) as session:  # deixa só 2 perguntas ativas
        for pergunta in session.exec(select(SpeakingQuestion)).all()[2:]:
            pergunta.ativa = False
            session.add(pergunta)
        session.commit()

    resposta = ana.post(URL, json={"quantidade": 3})

    assert resposta.status_code == 503
    assert resposta.json()["codigo"] == "sem_perguntas"
    assert ana.get(URL).json() == []  # nada foi criado


# --- Cota e LLM ---


def test_a_11a_bateria_do_dia_e_429(ana):
    for _ in range(10):
        criar(ana, 1)

    resposta = ana.post(URL, json={"quantidade": 1})

    assert resposta.status_code == 429
    assert resposta.json()["codigo"] == "limite_de_desafios"


def test_sem_llm_configurada_e_503_sem_gastar_a_cota(entrar_como, perguntas):
    carla = entrar_como("carla@exemplo.com")  # sem llm_falsa: a LLM fica desligada (fixture automática da base)

    resposta = carla.post(URL, json={"quantidade": 3})

    assert resposta.status_code == 503
    assert resposta.json()["codigo"] == "llm_nao_configurada"
    assert carla.get("/api/llm/situacao").json()["cotas"]["speaking"]["restantes"] == 10


# --- Bateria abandonada (DS5) ---


def test_nova_bateria_abandona_a_anterior_em_andamento(ana, bruno, engine_teste):
    primeira = criar(ana)
    do_bruno = criar(bruno)

    segunda = criar(ana)

    assert ana.get(f"{URL}/{primeira['id']}").json()["estado"] == ABANDONADA
    assert ana.get(f"{URL}/{primeira['id']}").json()["proxima_ordem"] is None
    assert ana.get(f"{URL}/{segunda['id']}").json()["estado"] == EM_ANDAMENTO
    assert bruno.get(f"{URL}/{do_bruno['id']}").json()["estado"] == EM_ANDAMENTO  # a do Bruno não foi mexida


def test_bateria_ja_encerrada_nao_e_abandonada(ana, engine_teste):
    primeira = criar(ana)
    with Session(engine_teste) as session:
        sessao = session.get(SpeakingSession, primeira["id"])
        sessao.estado = "concluida"
        session.add(sessao)
        session.commit()

    criar(ana)

    assert ana.get(f"{URL}/{primeira['id']}").json()["estado"] == "concluida"


# --- Listar e ver ---


def test_lista_so_as_da_conta_da_mais_recente_para_a_mais_antiga(ana, bruno):
    ids_da_ana = [criar(ana, q)["id"] for q in (1, 3, 5)]
    criar(bruno)

    lista = ana.get(URL).json()

    assert [s["id"] for s in lista] == list(reversed(ids_da_ana))
    assert [s["quantidade_perguntas"] for s in lista] == [5, 3, 1]
    assert [s["one_minute_talk"] for s in lista] == [False, False, True]
    assert all(s["nota_geral"] is None for s in lista)


def test_historico_vazio(ana):
    assert ana.get(URL).json() == []


def test_historico_mostra_a_media_das_notas(ana, engine_teste):
    corpo = criar(ana, 3)
    with Session(engine_teste) as session:
        respostas = session.exec(select(SpeakingAnswer).where(SpeakingAnswer.sessao_id == corpo["id"])).all()
        for resposta, nota in zip(respostas, (6.0, 8.0, None)):
            resposta.nota_geral = nota
            session.add(resposta)
        session.commit()

    assert ana.get(URL).json()[0]["nota_geral"] == 7.0  # só as avaliadas entram na média


def test_ver_devolve_a_mesma_bateria_criada(ana):
    criada = criar(ana, 3)

    vista = ana.get(f"{URL}/{criada['id']}").json()

    assert vista == criada  # recarregar a página mostra as mesmas perguntas, na mesma ordem


def test_bateria_de_outra_conta_e_404(ana, bruno):
    da_ana = criar(ana)

    resposta = bruno.get(f"{URL}/{da_ana['id']}")

    assert resposta.status_code == 404
    assert resposta.json() == bruno.get(f"{URL}/999999").json()  # igual a uma que não existe


def test_falha_no_sorteio_nao_abandona_a_bateria_em_andamento(ana, engine_teste):
    """Se a bateria nova não pode ser criada, a anterior continua em andamento (nada muda pela metade)."""
    primeira = criar(ana, 3)
    with Session(engine_teste) as session:  # deixa só 2 perguntas ativas
        for pergunta in session.exec(select(SpeakingQuestion)).all()[2:]:
            pergunta.ativa = False
            session.add(pergunta)
        session.commit()

    assert ana.post(URL, json={"quantidade": 3}).status_code == 503

    assert ana.get(f"{URL}/{primeira['id']}").json()["estado"] == EM_ANDAMENTO
