"""Configura a IA do app com a SUA chave, sem editar arquivos à mão. Uso: python -m app.configurar

1. Mostra os provedores suportados (os gratuitos primeiro) e pergunta qual usar.
2. Pede a chave sem mostrá-la na tela (e o modelo, com uma sugestão).
3. Grava as linhas LLM_* no .env da raiz do projeto: cria o .env a partir do .env.example se ele não existir e
   preserva o resto do arquivo. O .env está no .gitignore: a chave nunca vai para o Git.
4. Opcional: faz uma chamada curta de teste e diz se deu certo (a chave nunca é impressa).

Teste sozinho, depois de configurar: python -m app.configurar --testar
"""
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from getpass import getpass
from pathlib import Path

from app import config

ARQUIVO_ENV = config.RAIZ_PROJETO / ".env"
ARQUIVO_EXEMPLO = config.RAIZ_PROJETO / ".env.example"


@dataclass(frozen=True)
class Provedor:
    nome: str
    descricao: str
    base_url: str
    modelo: str  # sugestão; a pessoa pode digitar outro
    onde_pegar_a_chave: str
    modo_json: bool = True
    temperatura: str = "0.2"  # "" = não envia
    extras: dict = field(default_factory=dict)
    pede_chave: bool = True


# Os nomes de modelo mudam com o tempo: confira no site do provedor se a sugestão ainda existe.
PROVEDORES = [
    Provedor("Groq", "grátis, com limite diário; muito rápido", "https://api.groq.com/openai/v1",
             "llama-3.3-70b-versatile", "https://console.groq.com/keys"),
    Provedor("OpenRouter", "modelos grátis (terminam em :free), com limite diário; escolha o modelo no site",
             "https://openrouter.ai/api/v1", "", "https://openrouter.ai/settings/keys", modo_json=False),
    Provedor("Gemini (Google)", "plano grátis com limites (o Google pode usar os textos do plano grátis)",
             "https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-flash-lite-latest",
             "https://aistudio.google.com/apikey"),
    Provedor("DeepSeek", "pago e barato (crédito pré-pago)", "https://api.deepseek.com", "deepseek-flash",
             "https://platform.deepseek.com/api_keys", extras={"thinking": {"type": "disabled"}}),
    Provedor("Claude (Anthropic)", "pago; para modelos Claude 4.7+ ou 5, deixe a temperatura vazia",
             "https://api.anthropic.com/v1/", "claude-haiku-4-5", "https://platform.claude.com/settings/keys",
             modo_json=False),
    Provedor("Ollama (local)", "grátis, roda no seu computador; precisa do Ollama instalado e do modelo baixado",
             "http://127.0.0.1:11434/v1", "qwen3:8b", "não precisa de chave", pede_chave=False),
]


def valores_do_env(provedor: Provedor, chave: str, modelo: str) -> dict[str, str]:
    """As linhas LLM_* que vão para o .env (nome → valor já no formato do arquivo)."""
    extras = json.dumps(provedor.extras, separators=(",", ":")) if provedor.extras else ""
    return {
        "LLM_BASE_URL": provedor.base_url,
        "LLM_MODELO": modelo,
        "LLM_CHAVE": chave if provedor.pede_chave else "ollama",
        "LLM_MODO_JSON": "true" if provedor.modo_json else "false",
        "LLM_TEMPERATURA": provedor.temperatura,
        # Entre aspas simples: o python-dotenv lê o JSON sem mexer, e um "source .env" no bash também.
        "LLM_PARAMETROS_EXTRAS": f"'{extras}'" if extras else "",
    }


def atualizar_env(texto: str, valores: dict[str, str]) -> str:
    """Troca (ou descomenta) a linha de cada variável e acrescenta no fim as que não existirem. O resto fica igual."""
    linhas = texto.splitlines()
    for nome, valor in valores.items():
        padrao = re.compile(rf"^#?\s*{re.escape(nome)}=")
        for i, linha in enumerate(linhas):
            if padrao.match(linha):
                linhas[i] = f"{nome}={valor}"
                break
        else:
            linhas.append(f"{nome}={valor}")
    return "\n".join(linhas) + "\n"


def gravar_env(valores: dict[str, str], arquivo: Path | None = None, exemplo: Path | None = None) -> None:
    arquivo = arquivo or ARQUIVO_ENV
    exemplo = exemplo or ARQUIVO_EXEMPLO
    base = arquivo if arquivo.exists() else exemplo
    texto = base.read_text(encoding="utf-8") if base.exists() else ""
    arquivo.write_text(atualizar_env(texto, valores), encoding="utf-8")
    if os.name == "posix":
        arquivo.chmod(0o600)  # só o dono lê (a chave está aqui)


def _escolher(opcoes: int) -> int:
    while True:
        resposta = input(f"Número (1-{opcoes}): ").strip()
        if resposta.isdigit() and 1 <= int(resposta) <= opcoes:
            return int(resposta) - 1
        print("Opção inválida.")


def testar() -> int:
    """Uma chamada curta com o .env atual. 0 = deu certo."""
    from pydantic import BaseModel

    from app.services import llm

    class Teste(BaseModel):
        ok: bool

    if not llm.configurada():
        print("A IA não está configurada (falta LLM_CHAVE, LLM_MODELO ou LLM_BASE_URL no .env).")
        return 1
    print(f"Testando {config.LLM_MODELO} em {config.LLM_BASE_URL} ...")
    try:
        resposta = llm.gerar_json(sistema="Responda que está tudo certo.", usuario="teste", modelo=Teste)
    except llm.ErroLLM as erro:
        print(f"Falhou ({erro.codigo}): {erro.mensagem}")
        print("Confira a chave, o nome do modelo e, se o provedor recusar algum parâmetro, LLM_MODO_JSON e "
              "LLM_TEMPERATURA no .env. O terminal do servidor (ou esta saída) mostra o motivo.")
        return 1
    print("Deu certo: a IA respondeu." if resposta.ok else "A IA respondeu, mas de um jeito inesperado.")
    return 0


def main() -> int:
    if "--testar" in sys.argv[1:]:
        return testar()
    print("Configurar a IA do Shadowing (Reading, Writing e Speaking)\n")
    for numero, provedor in enumerate(PROVEDORES, start=1):
        print(f"  {numero}. {provedor.nome}: {provedor.descricao}")
    provedor = PROVEDORES[_escolher(len(PROVEDORES))]

    chave = ""
    if provedor.pede_chave:
        print(f"\nCrie a sua chave em: {provedor.onde_pegar_a_chave}")
        while not chave:
            chave = getpass("Cole a chave (ela não aparece na tela): ").strip()
    sugestao = provedor.modelo
    modelo = ""
    while not modelo:
        modelo = input(f"Modelo{f' [{sugestao}]' if sugestao else ''}: ").strip() or sugestao

    gravar_env(valores_do_env(provedor, chave, modelo))
    print(f"\nPronto: {ARQUIVO_ENV} atualizado (a chave fica só nesse arquivo, que não vai para o Git).")

    if input("Fazer uma chamada de teste agora? [S/n]: ").strip().lower() in ("", "s", "sim", "y"):
        # Processo novo: a configuração é lida quando o app é importado, e este processo já leu a antiga.
        return subprocess.call([sys.executable, "-m", "app.configurar", "--testar"], cwd=config.RAIZ_PROJETO)
    return 0


if __name__ == "__main__":
    sys.exit(main())
