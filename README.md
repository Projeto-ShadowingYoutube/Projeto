# 🗣️ Shadowing

Plataforma para praticar inglês com vídeos do YouTube. Quatro modos:

- **Shadowing:** cole o link de um vídeo do YouTube com legenda em inglês, ouça cada frase e repita. O app grava a
  sua voz, compara com o original (karaokê, onda do áudio, avaliação da fala) e deixa salvar frases em Decks para
  revisar depois. Não usa IA.
- **📖 Reading:** um texto da Wikipedia ou de um livro do Project Gutenberg, com tempo de leitura, e 5 perguntas
  (múltipla escolha ou abertas) corrigidas pela IA.
- **🎤 Speaking:** responda em inglês a 1, 3 ou 5 perguntas, com 60 s cada. A IA avalia fluência, clareza e conteúdo.
- **✍️ Writing:** escreva uma redação sobre um tema sorteado (estilo IELTS/TOEFL). A IA corrige, destaca os trechos
  com problema e propõe o Rewrite Challenge.

Reading, Speaking e Writing usam IA com a **sua própria chave** (há provedores grátis). Este repositório não traz
chave nenhuma.

## ✅ Requisitos

- **Python 3.11 ou mais novo** (3.10 também funciona)
- **FFmpeg**: baixa os vídeos e processa os áudios
- **Git**
- **Chrome ou Edge**: o reconhecimento de voz do shadowing só funciona neles
- **Microfone**: para o shadowing e o Speaking

Tem o Docker? Dá para pular a instalação do Python e do FFmpeg: veja [Rodar com Docker](#-rodar-com-docker).

## 🚀 Como rodar

**1. Baixe o projeto:**
```bash
git clone https://github.com/Projeto-ShadowingYoutube/Projeto.git
cd Projeto
```

**2. Crie e ative o ambiente virtual:**
```bash
python -m venv venv
```
- Linux / macOS / WSL: `source venv/bin/activate`
- Windows: `venv\Scripts\activate`

Com o ambiente ativo, o terminal mostra `(venv)` no começo da linha. Os próximos comandos precisam dele.

**3. Instale as dependências:**
```bash
pip install -r requirements.txt
```

**4. Instale o FFmpeg:**
- Linux / WSL: `sudo apt update && sudo apt install -y ffmpeg`
- macOS: `brew install ffmpeg`
- Windows: `winget install ffmpeg` (depois, feche e abra o terminal de novo)

**5. Crie o banco de dados:**
```bash
python -m app.migrar
```
Na primeira vez ele cria `dados/estudos.db` (SQLite, não precisa instalar nada). Rode de novo depois de cada
`git pull`: ele aplica só o que mudou e faz backup antes.

**6. Configure a IA com a sua chave** (só para Reading, Speaking e Writing; o shadowing funciona sem):
```bash
python -m app.configurar
```
Ele mostra os provedores, pede a sua chave sem mostrá-la na tela, grava no arquivo `.env` e faz um teste.
Veja [Inteligência artificial](#-inteligência-artificial-sua-chave).

**7. Rode o servidor:**
```bash
python -m uvicorn app.main:app --reload
```
Abra **http://127.0.0.1:8000** no Chrome ou no Edge, crie uma conta e comece. Para parar o servidor: `Ctrl+C`.

### Atualizar para uma versão nova
```bash
git pull
pip install -r requirements.txt
python -m app.migrar
```

## 🤖 Inteligência artificial (sua chave)

Quem roda o app usa a própria conta de um provedor de IA, e o custo (ou o limite grátis) é dessa conta. O jeito
mais fácil de configurar é o `python -m app.configurar`. Para testar a configuração depois:
`python -m app.configurar --testar`.

| Provedor | Custo | Onde criar a chave | Observações |
|---|---|---|---|
| Groq | grátis, com limite diário | https://console.groq.com/keys | Muito rápido |
| OpenRouter | grátis nos modelos que terminam em `:free` | https://openrouter.ai/settings/keys | Escolha o modelo em https://openrouter.ai/models (filtre por preço 0) |
| Gemini (Google) | plano grátis com limites | https://aistudio.google.com/apikey | No plano grátis, o Google pode usar os textos enviados |
| DeepSeek | pago, barato (crédito pré-pago) | https://platform.deepseek.com/api_keys | |
| Claude (Anthropic) | pago | https://platform.claude.com/settings/keys | |
| Ollama | grátis, no seu computador | não precisa | Precisa do Ollama instalado; lento sem placa de vídeo |

Os nomes dos modelos mudam com o tempo. Se o teste falhar dizendo que o modelo não existe, confira o nome no site
do provedor e rode o `python -m app.configurar` de novo.

**Configuração à mão (`.env`).** O `python -m app.configurar` preenche estas linhas. O `.env.example` traz um
exemplo para cada provedor.

| Variável | Para que serve |
|---|---|
| `LLM_CHAVE` | A sua chave. Sem ela, o app funciona, mas Reading, Speaking e Writing avisam que a IA não está configurada |
| `LLM_BASE_URL` | Endereço da API do provedor (formato da OpenAI) |
| `LLM_MODELO` | Nome do modelo |
| `LLM_MODO_JSON` | `true` pede a resposta em JSON ao provedor. Use `false` no Claude e no OpenRouter |
| `LLM_TEMPERATURA` | Padrão `0.2`. Deixe vazio nos modelos Claude 4.7+ e Claude 5, que recusam temperatura |
| `LLM_PARAMETROS_EXTRAS` | Opções próprias do provedor, em JSON entre aspas simples. Ex. (DeepSeek): `'{"thinking":{"type":"disabled"}}'` |
| `LLM_TIMEOUT_SEGUNDOS` | Espera máxima por uma resposta (padrão 60) |
| `LIMITE_DESAFIOS_LLM` | Desafios com IA por conta, por dia, em cada modo (padrão `10/day`) |

**Cuidados:**
- **Nunca** coloque a chave no `.env.example`, num commit ou num print de tela. O `.env` já fica fora do Git. Se a
  chave vazar, apague-a no site do provedor e crie outra.
- O texto da redação, as respostas do Reading e a transcrição da fala vão para o provedor escolhido. Não escreva
  dados pessoais.
- Quando o limite grátis do dia acaba, a IA responde "serviço indisponível" até renovar. O shadowing continua
  funcionando.

## 📱 Usar de outro computador ou do celular (na mesma rede)

Rode o servidor aberto para a rede:
```bash
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```
No outro aparelho, abra `http://<IP deste computador>:8000`. O IP aparece em `ipconfig` (Windows) ou `hostname -I`
(Linux).

**Microfone:** o navegador só libera o microfone em `https://` ou em `localhost`. Pelo IP da rede, ative no
Chrome ou no Edge do outro aparelho a opção `chrome://flags/#unsafely-treat-insecure-origin-as-secure` (no Edge:
`edge://flags/...`), coloque o endereço (ex.: `http://192.168.0.10:8000`), escolha **Enabled** e reinicie o
navegador.

## 💾 Onde ficam os dados

Tudo o que o app gera fica na pasta `dados/`, fora do Git: o banco `estudos.db` (e backups em `dados/backup/`), os
vídeos baixados (só os 5 usados mais recentemente), a cache de legendas e o modelo de fala do Vosk (cerca de 40 MB,
baixado no primeiro uso). Para fazer backup das suas contas e Decks, copie o `dados/estudos.db` com o servidor parado.

## 🐳 Rodar com Docker

Com o [Docker](https://www.docker.com/products/docker-desktop/) instalado, o app e um banco PostgreSQL sobem com um
comando, sem instalar Python nem FFmpeg:

1. Crie o `.env`: `cp .env.example .env` (no Windows, `copy .env.example .env`). Troque `POSTGRES_PASSWORD` por uma
   senha sua, **só com letras, números, `-` e `_`**.
2. Configure a IA (opcional): preencha as linhas `LLM_*` do `.env` (veja a tabela em
   [Inteligência artificial](#-inteligência-artificial-sua-chave)). Se tiver o Python, `python -m app.configurar`
   preenche para você.
3. Suba tudo:
   ```bash
   docker compose up -d --build
   ```
   Na primeira vez, o build leva alguns minutos. Depois, abra **http://127.0.0.1:8000**.

| Para | Comando |
|---|---|
| Ver se está tudo de pé | `docker compose ps` (o app fica `healthy`) ou abra http://127.0.0.1:8000/health |
| Ver o log do app | `docker compose logs -f app` |
| Parar (mantém os dados) | `docker compose stop` |
| Atualizar depois de um `git pull` | `docker compose up -d --build` (as migrações rodam sozinhas ao subir) |
| Mudou o `.env` | `docker compose up -d` (recria o app com os valores novos) |
| Apagar tudo, inclusive contas e Decks | `docker compose down -v` |

- O app só fica acessível **neste computador**. Para abrir na rede local, coloque `APP_BIND=0.0.0.0` no `.env` (e veja
  [Usar de outro computador](#-usar-de-outro-computador-ou-do-celular-na-mesma-rede) por causa do microfone). Porta
  8000 ocupada? `APP_PORT=8001` no `.env`.
- Os dados ficam em volumes do Docker: `postgres_dados` (contas, Decks, desafios) e `app_dados` (vídeos e o modelo de
  fala). Eles sobrevivem a `stop`, `down` e atualizações; só `down -v` apaga.
- O `.env` nunca entra na imagem: o compose lê o arquivo ao subir.

## 🐘 Só o PostgreSQL (app na venv)

Por padrão, o app rodando na venv usa SQLite. Para usar o PostgreSQL do Docker com o app na venv:
1. No `.env` (se ainda não existir, crie com `cp .env.example .env`; no Windows, `copy .env.example .env`), troque `POSTGRES_PASSWORD` por uma senha sua e descomente a linha `DATABASE_URL`, com a mesma senha.
   Use `127.0.0.1` e não `localhost` (no Windows, `localhost` deixa a conexão lenta).
2. Suba o banco: `docker compose up -d db` e espere o `docker compose ps` mostrar `(healthy)`.
3. Rode `python -m app.migrar` e o servidor normalmente.

Para voltar ao SQLite, comente a linha `DATABASE_URL`. `docker compose stop db` para o banco e mantém os dados; só
`docker compose down -v` apaga os dados.

## 🛠️ Problemas comuns

| Erro ou sintoma | O que fazer |
|---|---|
| `No module named 'app'` | Você está fora da pasta `Projeto`. Entre nela com `cd` |
| `No module named ...` (numpy, fastapi...) | O ambiente virtual não está ativo: faça o passo 2 de novo |
| `BancoDesatualizado ... Rode: python -m app.migrar` | Rode `python -m app.migrar` |
| Vídeos ou legendas pararam de carregar | O YouTube mudou. Atualize: `pip install -U "yt-dlp[default]" youtube-transcript-api` |
| "address already in use" | A porta 8000 está ocupada. Use outra: `--port 8001` e abra `http://127.0.0.1:8001` |
| O microfone não funciona | Use Chrome ou Edge e permita o microfone no ícone ao lado do endereço |
| "A IA não está configurada" | Rode `python -m app.configurar` e reinicie o servidor |

## ⚠️ Avisos

- O vídeo é baixado do YouTube (yt-dlp) para tocar sem a interface do YouTube. Isso contraria os termos de uso do
  YouTube: use só para estudo pessoal.
- Para não sobrecarregar o YouTube, cada conta carrega até 5 vídeos novos a cada 5 minutos.
- A nota de entonação do shadowing está desligada e a pronúncia de cada som ainda não é avaliada.

## 🧪 Para quem desenvolve

```bash
pip install -r requirements-dev.txt
pytest          # testes (usam um banco temporário e uma IA falsa: não gastam a sua chave)
ruff check .    # lint
```

- **Testes de navegador** (opcionais, mais lentos): `python -m playwright install chromium firefox` uma vez, depois
  rode o `pytest` com a variável `E2E=1`.
- **Testes no PostgreSQL:** defina `TEST_DATABASE_URL` só no terminal, apontando para o banco `shadowing_teste`
  (o `docker-compose.yml` já cria esse banco). Os testes recusam rodar num banco cujo nome não termine em `_teste`.
- **Mudou um modelo do banco (`app/models*.py`)?** Gere a migração, revise o arquivo gerado e aplique:
  ```bash
  python -m alembic revision --autogenerate -m "descricao curta" --rev-id 0008
  python -m app.migrar
  ```
  O `tests/test_migracoes.py` falha se um modelo mudar sem a migração correspondente.
- **Documentação da API:** com o servidor rodando, em http://127.0.0.1:8000/docs.
- **Arquivos centrais** (`app/services/llm.py`, `app/api/llm.py`, `app/erros.py`, `tests/conftest.py` e as migrações
  0001 a 0006): o `tests/test_base_protegida.py` confere o conteúdo deles. Se mudar um de propósito, atualize o
  hash nesse teste no mesmo commit.
