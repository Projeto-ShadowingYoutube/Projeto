"""Configuração da IA pelo terminal (app/configurar.py): grava só as linhas LLM_* do .env, sem vazar a chave."""
import os

import pytest

from app import config, configurar

EXEMPLO = """# comentário que tem de ficar
POSTGRES_PASSWORD=troque-esta-senha
# LLM_CHAVE=
#   DeepSeek: LLM_BASE_URL=https://api.deepseek.com  (exemplo: não pode ser trocado)
# LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
# LLM_MODELO=gemini-flash-latest
"""


@pytest.fixture(autouse=True)
def nunca_o_env_de_verdade(tmp_path, monkeypatch):
    """Nenhum teste deste arquivo pode gravar no .env/.env.example do projeto (o .env de quem roda tem a chave)."""
    monkeypatch.setattr(configurar, "ARQUIVO_ENV", tmp_path / "padrao.env")
    monkeypatch.setattr(configurar, "ARQUIVO_EXEMPLO", tmp_path / "padrao.env.example")


def provedor(nome):
    return next(p for p in configurar.PROVEDORES if p.nome.startswith(nome))


def test_troca_as_linhas_comentadas_preserva_o_resto_e_acrescenta_as_que_faltam():
    valores = configurar.valores_do_env(provedor("Groq"), "chave-x", "modelo-y")

    texto = configurar.atualizar_env(EXEMPLO, valores)

    linhas = texto.splitlines()
    assert "# comentário que tem de ficar" in linhas
    assert "POSTGRES_PASSWORD=troque-esta-senha" in linhas
    assert "#   DeepSeek: LLM_BASE_URL=https://api.deepseek.com  (exemplo: não pode ser trocado)" in linhas
    assert "LLM_CHAVE=chave-x" in linhas
    assert "LLM_MODELO=modelo-y" in linhas
    assert "LLM_BASE_URL=https://api.groq.com/openai/v1" in linhas
    assert "LLM_MODO_JSON=true" in linhas  # não existia: foi acrescentada
    assert sum(linha.startswith("LLM_CHAVE=") for linha in linhas) == 1


def test_rodar_de_novo_troca_o_provedor_sem_duplicar_linhas():
    primeiro = configurar.atualizar_env(EXEMPLO, configurar.valores_do_env(provedor("Groq"), "a", "m1"))
    segundo = configurar.atualizar_env(primeiro, configurar.valores_do_env(provedor("DeepSeek"), "b", "m2"))

    linhas = segundo.splitlines()
    assert "LLM_CHAVE=b" in linhas and "LLM_CHAVE=a" not in linhas
    assert sum(linha.startswith("LLM_MODELO=") for linha in linhas) == 1
    assert "LLM_PARAMETROS_EXTRAS='{\"thinking\":{\"type\":\"disabled\"}}'" in linhas


def test_ollama_nao_pede_chave():
    assert configurar.valores_do_env(provedor("Ollama"), "", "qwen3:8b")["LLM_CHAVE"] == "ollama"


def test_claude_desliga_o_modo_json():
    assert configurar.valores_do_env(provedor("Claude"), "k", "claude-haiku-4-5")["LLM_MODO_JSON"] == "false"


@pytest.mark.parametrize("nome", [p.nome for p in configurar.PROVEDORES])
def test_o_env_gravado_e_lido_pelo_app_sem_erro(tmp_path, monkeypatch, nome):
    """O que o configurar grava tem de ser aceito pelas validações de app/config.py (aspas, JSON, temperatura)."""
    for variavel in ("LLM_CHAVE", "LLM_BASE_URL", "LLM_MODELO", "LLM_MODO_JSON", "LLM_TEMPERATURA",
                     "LLM_PARAMETROS_EXTRAS"):
        monkeypatch.delenv(variavel, raising=False)
    arquivo, exemplo = tmp_path / ".env", tmp_path / ".env.example"
    exemplo.write_text(EXEMPLO, encoding="utf-8")
    p = provedor(nome)

    configurar.gravar_env(configurar.valores_do_env(p, "chave-secreta", p.modelo or "algum:free"), arquivo, exemplo)
    lido = config.Configuracoes(_env_file=arquivo)

    assert lido.llm_base_url == p.base_url
    assert lido.llm_chave.get_secret_value() in ("chave-secreta", "ollama")
    assert lido.llm_modo_json is p.modo_json
    assert exemplo.read_text(encoding="utf-8") == EXEMPLO  # o modelo versionado nunca recebe a chave


@pytest.mark.skipif(os.name != "posix", reason="permissões de arquivo POSIX")
def test_env_gravado_so_o_dono_le(tmp_path):
    arquivo = tmp_path / ".env"

    configurar.gravar_env({"LLM_CHAVE": "x"}, arquivo, tmp_path / "nao-existe")

    assert (arquivo.stat().st_mode & 0o777) == 0o600


def test_fluxo_interativo_nao_mostra_a_chave(tmp_path, monkeypatch, capsys):
    arquivo = tmp_path / ".env"
    monkeypatch.setattr(configurar, "ARQUIVO_ENV", arquivo)
    monkeypatch.setattr(configurar, "ARQUIVO_EXEMPLO", tmp_path / "nao-existe")
    monkeypatch.setattr("sys.argv", ["configurar"])
    respostas = iter(["1", "", "n"])  # Groq, modelo sugerido, sem teste
    monkeypatch.setattr("builtins.input", lambda _texto: next(respostas))
    monkeypatch.setattr(configurar, "getpass", lambda _texto: "chave-super-secreta")

    assert configurar.main() == 0

    assert "chave-super-secreta" not in capsys.readouterr().out
    assert "LLM_CHAVE=chave-super-secreta" in arquivo.read_text(encoding="utf-8")


def test_testar_sem_configuracao_avisa_e_nao_chama_o_provedor(capsys):
    # A fixture llm_desligada (conftest) já zera a chave e bloqueia a rede.
    assert configurar.testar() == 1
    assert "não está configurada" in capsys.readouterr().out
