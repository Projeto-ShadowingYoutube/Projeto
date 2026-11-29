"""Alarme dos arquivos centrais: o serviço de LLM, o formato dos erros, as fixtures dos testes e as migrações da base.

Reading, Speaking e Writing dependem destes arquivos. Se um deles mudar sem querer, este teste falha antes de a
mudança passar despercebida.

Mudou um destes arquivos de propósito? Atualize o hash abaixo NO MESMO commit e explique a mudança na mensagem do
commit. Nunca atualize o hash só para o teste passar.
"""
import hashlib
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent

# Hash do conteúdo com finais de linha normalizados (o Git no Windows pode trocar \n por \r\n).
HASHES = {
    "app/services/llm.py":
        "f9793e72ab9a64a6d69a2c9f994e1bdfbebd8763ce298e5a3da3317300c6f115",
    "app/api/llm.py":
        "3fc6d891f83fd80a65e42602c1c49de424a181a22425850af559ce90ff27645a",
    "app/erros.py":
        "75b09a4693d8cf1b285b5f92ecfa3c9f4796d0aefb182ca0d78f5431735fd74b",
    "tests/conftest.py":
        "8ed13d1e143365a01b52504f39a1274c33dd3dfa09825cd8e09d30395041b083",
    "migrations/versions/0001_baseline.py":
        "18c9c3e3ae716c71076cdfae21ba234fb77b93bb9b0a72381af2274495630400",
    "migrations/versions/0002_usuarios_e_sessoes.py":
        "57bdef0b8d2453ecf3fff5e23092808327d895e03976fa31b0afe9c95b3d9fd6",
    "migrations/versions/0003_posse_dos_decks.py":
        "cf20d3110c4fb1526e4b74282e745881cc7d43c7522c8e05698a6cf462536ab1",
    "migrations/versions/0004_configuracoes_de_estudo.py":
        "e914812c9baaa864c94d345d6000108cd4da3f20fb3a492506757319a2949f93",
    "migrations/versions/0005_waveform.py":
        "d988da8e843192a92e92f39a6a456a29df068d88c87557764d06c54516f71788",
    "migrations/versions/0006_volume_nas_configuracoes.py":
        "c63d9f09f3489b2ec09a5b2228c2850870e20fb1eef5954eefcd9be7802db099",
}


def hash_do_arquivo(caminho: str) -> str:
    conteudo = (RAIZ / caminho).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(conteudo).hexdigest()


@pytest.mark.parametrize("caminho", HASHES)
def test_arquivo_da_base_nao_foi_alterado(caminho):
    assert hash_do_arquivo(caminho) == HASHES[caminho], (
        f"{caminho} é um arquivo central e foi alterado. Se a mudança foi de propósito, atualize o hash em "
        "tests/test_base_protegida.py no mesmo commit."
    )
