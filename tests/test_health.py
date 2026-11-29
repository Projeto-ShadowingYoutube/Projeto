"""GET /health (B14): público, 200 com o banco de pé e 503 sem ele, sem expor detalhes do erro."""
import pytest
from sqlalchemy.exc import OperationalError

from app import db
from app.services import llm


def test_responde_200_sem_login_com_o_banco_de_pe(client):
    resposta = client.get("/health")

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["status"] == "ok" and corpo["banco"] == "ok"
    assert set(corpo) == {"status", "banco", "versao_banco", "ia_configurada", "ffmpeg"}


def test_mostra_se_a_ia_esta_configurada_sem_mostrar_a_chave(client, monkeypatch):
    monkeypatch.setattr(llm, "configurada", lambda: True)

    resposta = client.get("/health")

    assert resposta.json()["ia_configurada"] is True
    assert "chave" not in resposta.text.lower()


class SessaoQuebrada:
    def connection(self):
        raise OperationalError("SELECT 1", {}, Exception("senha errada para o usuário shadowing em db:5432"))


@pytest.fixture()
def banco_fora_do_ar(app_de_teste):
    def get_session_quebrada():
        yield SessaoQuebrada()

    app_de_teste.dependency_overrides[db.get_session] = get_session_quebrada


def test_responde_503_sem_detalhes_quando_o_banco_esta_fora(client, banco_fora_do_ar):
    resposta = client.get("/health")

    assert resposta.status_code == 503
    assert resposta.json() == {"status": "indisponivel", "banco": "erro"}
    assert "senha" not in resposta.text and "db:5432" not in resposta.text


def test_health_fica_fora_da_api_e_nao_exige_origin(client):
    """Fora de /api: o teste de proteção (toda rota /api exige login) não precisa abrir exceção para ela."""
    assert client.get("/health", headers={"Origin": "https://outro-site.exemplo"}).status_code == 200
