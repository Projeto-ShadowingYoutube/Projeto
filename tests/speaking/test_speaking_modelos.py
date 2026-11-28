"""S1: modelos do Speaking (app/models_speaking.py) e migrações 0201 (esquema) e 0202 (perguntas iniciais).

A igualdade entre modelos e migrações, e o sobe/desce de todas as versões, já são conferidos por
tests/test_migracoes.py. Aqui ficam as regras próprias do Speaking.
"""
import sqlite3

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import migrar
from app.models import Usuario
from app.models_speaking import CATEGORIAS, EM_ANDAMENTO, ESTADOS, SpeakingAnswer, SpeakingQuestion, SpeakingSession

# --- Modelos ---


@pytest.fixture()
def banco(engine_teste):
    """Sessão do banco de teste com uma conta, duas perguntas e uma bateria de 2 respostas."""
    with Session(engine_teste) as session:
        usuario = Usuario(email="ana@exemplo.com", senha_hash="x")
        perguntas = [SpeakingQuestion(categoria="pessoal", texto=f"Pergunta {i}?") for i in (1, 2)]
        session.add(usuario)
        session.add_all(perguntas)
        session.commit()
        sessao = SpeakingSession(usuario_id=usuario.id, quantidade_perguntas=2)
        session.add(sessao)
        session.commit()
        session.add_all([
            SpeakingAnswer(sessao_id=sessao.id, pergunta_id=pergunta.id, ordem=ordem)
            for ordem, pergunta in enumerate(perguntas, start=1)
        ])
        session.commit()
        yield session


def test_sessao_nova_comeca_em_andamento_e_sem_avaliacao(banco):
    sessao = banco.exec(select(SpeakingSession)).one()

    assert sessao.estado == EM_ANDAMENTO
    assert sessao.criada_em is not None
    assert (sessao.concluida_em, sessao.erro, sessao.resumo, sessao.modelo_llm) == (None, None, None, None)
    assert EM_ANDAMENTO in ESTADOS


def test_respostas_comecam_vazias(banco):
    respostas = banco.exec(select(SpeakingAnswer).order_by(SpeakingAnswer.ordem)).all()

    assert [r.ordem for r in respostas] == [1, 2]
    for resposta in respostas:
        assert resposta.enviada_em is None
        assert resposta.transcricao is None and resposta.palavras is None
        assert resposta.metricas is None and resposta.avaliacao is None and resposta.nota_geral is None


def test_ordem_nao_se_repete_na_mesma_sessao(banco):
    sessao = banco.exec(select(SpeakingSession)).one()
    pergunta = banco.exec(select(SpeakingQuestion)).first()

    banco.add(SpeakingAnswer(sessao_id=sessao.id, pergunta_id=pergunta.id, ordem=1))
    with pytest.raises(IntegrityError):
        banco.commit()


def test_texto_da_pergunta_e_unico(banco):
    banco.add(SpeakingQuestion(categoria="opiniao", texto="Pergunta 1?"))
    with pytest.raises(IntegrityError):
        banco.commit()


def test_json_das_respostas_volta_igual(banco, engine_teste):
    resposta = banco.exec(select(SpeakingAnswer).where(SpeakingAnswer.ordem == 1)).one()
    palavras = [["hello", 0.3, 0.6], ["world", 0.7, 1.1]]
    metricas = {"duracao": 0.8, "palavras_por_minuto": 150.0, "pausas": [{"inicio": 0.6, "duracao": 0.1}]}
    avaliacao = {"fluencia": {"nota": 7, "comentario": "Fala contínua, com acentos e çedilha."}}
    resposta.palavras, resposta.metricas, resposta.avaliacao = palavras, metricas, avaliacao
    banco.add(resposta)
    banco.commit()

    with Session(engine_teste) as outra:  # outra conexão: o que voltou veio do banco, não da memória
        lida = outra.get(SpeakingAnswer, resposta.id)
        assert (lida.palavras, lida.metricas, lida.avaliacao) == (palavras, metricas, avaliacao)


# --- Migração de dados 0202 ---


@pytest.fixture()
def banco_migrado(tmp_path):
    """SQLite temporário com todas as migrações aplicadas: (config do Alembic, arquivo)."""
    arquivo = tmp_path / "estudos.db"
    cfg = migrar.config_alembic(f"sqlite:///{arquivo}")
    command.upgrade(cfg, "head")
    return cfg, arquivo


def _consultar(arquivo, sql):
    conexao = sqlite3.connect(arquivo)
    try:
        return conexao.execute(sql).fetchall()
    finally:
        conexao.close()


def test_0202_insere_30_perguntas_10_por_categoria(banco_migrado):
    _, arquivo = banco_migrado

    por_categoria = dict(_consultar(arquivo, "SELECT categoria, COUNT(*) FROM speakingquestion GROUP BY categoria"))
    textos = [t for (t,) in _consultar(arquivo, "SELECT texto FROM speakingquestion")]

    assert por_categoria == {categoria: 10 for categoria in CATEGORIAS}
    assert _consultar(arquivo, "SELECT COUNT(*) FROM speakingquestion WHERE ativa = 1") == [(30,)]
    assert all(texto.strip() and texto.isascii() for texto in textos)  # perguntas em inglês, sem texto vazio


def test_0202_downgrade_apaga_so_as_perguntas_iniciais(banco_migrado):
    cfg, arquivo = banco_migrado
    conexao = sqlite3.connect(arquivo)
    conexao.execute("INSERT INTO speakingquestion (categoria, texto, ativa) VALUES ('pessoal', 'Extra?', 1)")
    conexao.commit()
    conexao.close()

    command.downgrade(cfg, "0201")

    assert _consultar(arquivo, "SELECT texto FROM speakingquestion") == [("Extra?",)]
    command.upgrade(cfg, "head")  # e sobe de novo sem conflito com a pergunta que ficou
    assert _consultar(arquivo, "SELECT COUNT(*) FROM speakingquestion") == [(31,)]


def test_0202_downgrade_recusa_se_alguma_pergunta_estiver_em_uso(banco_migrado):
    cfg, arquivo = banco_migrado
    conexao = sqlite3.connect(arquivo)
    conexao.execute(
        "INSERT INTO usuario (id, email, senha_hash, data_criacao) VALUES (1, 'a@b.com', 'x', '2026-11-28')"
    )
    conexao.execute(
        "INSERT INTO speakingsession (id, usuario_id, quantidade_perguntas, estado, criada_em)"
        " VALUES (1, 1, 1, 'concluida', '2026-11-28')"
    )
    conexao.execute("INSERT INTO speakinganswer (sessao_id, pergunta_id, ordem) VALUES (1, 1, 1)")
    conexao.commit()
    conexao.close()

    with pytest.raises(migrar.BancoIncompativel, match="1 resposta"):
        command.downgrade(cfg, "0201")

    assert _consultar(arquivo, "SELECT COUNT(*) FROM speakingquestion") == [(30,)]  # nada foi apagado


def test_0201_fks_e_uniques_tem_nome(banco_migrado):
    """O autogenerate cria FKs sem nome e o downgrade quebra (ver a 0003): todas precisam de nome explícito."""
    _, arquivo = banco_migrado
    inspetor = inspect(create_engine(f"sqlite:///{arquivo}"))

    fks = {fk["name"] for tabela in ("speakingsession", "speakinganswer") for fk in inspetor.get_foreign_keys(tabela)}
    uniques = {u["name"] for tabela in ("speakingquestion", "speakinganswer")
               for u in inspetor.get_unique_constraints(tabela)}

    assert fks == {
        "fk_speakingsession_usuario_id_usuario",
        "fk_speakinganswer_sessao_id_speakingsession",
        "fk_speakinganswer_pergunta_id_speakingquestion",
    }
    assert uniques == {"uq_speakingquestion_texto", "uq_speakinganswer_sessao_ordem"}
