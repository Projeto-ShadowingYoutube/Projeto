# Membro 2 — Speaking Challenge / One Minute Talk

## Visão geral

A pessoa responde em voz alta a uma **bateria de perguntas** em inglês. Para cada pergunta, tem **15 s para se
preparar** e **60 s para responder**. A gravação começa e termina sozinha. Quando a bateria acaba, o servidor
transcreve as respostas, calcula as métricas da fala (duração, palavras por minuto, pausas, % do minuto usado) e pede
à IA um feedback de **fluência, clareza e conteúdo** para cada resposta.

O **One Minute Talk** é o modo rápido do mesmo fluxo: uma bateria com **uma pergunta sorteada**.

As perguntas são de conversação geral (estilo IELTS/TOEFL Speaking), de um banco fixo. Não dependem de vídeo.

## Como usar

1. Tenha a `LLM_CHAVE` no `.env` (sem ela, a página explica que a IA não está configurada e não deixa começar).
2. Rode o app (`python -m uvicorn app.main:app --reload`), entre com a sua conta e abra **`/speaking`**.
3. Escolha **One Minute Talk** (1 pergunta), **3** ou **5** perguntas e clique em **Começar bateria**. O navegador
   pede o microfone (se você negar, nenhum desafio da cota é gasto).
4. Para cada pergunta: **15 s para se preparar**; a gravação **começa sozinha** e **para sozinha em 60 s** (ou no
   botão **Terminar resposta**). A resposta é enviada e a próxima pergunta aparece.
5. Depois da última resposta, a tela mostra "Processando…" e, em alguns segundos, o **resultado** aparece sozinho:
   nota média, resumo e, por pergunta, fluência, clareza e conteúdo (nota + comentário), a transcrição e as métricas.
   Se algo falhar, uma faixa explica o motivo e oferece **Tentar de novo** (até 3 vezes por bateria).
6. O botão **🎤 Speaking** na navbar leva à página; a tela inicial lista **Suas baterias** (clique para ver de novo).

Recarregar a página no meio da bateria mostra **Continuar a bateria** (a URL guarda `?bateria=ID`). Sair da página
desliga o microfone. Funciona no Chrome, no Edge e no Firefox (a transcrição é no servidor).

## Arquitetura

```
NAVEGADOR  paginas/speaking.js ── componentes/speaking-gravador.js (getUserMedia + MediaRecorder: webm/ogg)
           │  (telas: início+histórico → bateria → processando → resultado; textos em speaking-resultado.js)
           └─ nucleo/api-speaking.js (requisitarJSON/enviarJSON da base; áudio em FormData)
                │
SERVIDOR   api/speaking.py (login, isolamento _sessao → 404, cota, códigos de erro, página /speaking)
           ├─ speaking_sessoes.py      criar (sorteio, abandono), listar, visão completa
           ├─ speaking_respostas.py    envio: ordem/estado, 413, FFmpeg → PCM, duração ≤ 62 s, UPDATE condicional
           │     └─ speaking_arquivos.py   dados/speaking/<sessão>/<ordem>.pcm (temporário + publicar)
           └─ speaking_processamento.py  BackgroundTasks depois da última resposta (e no reprocessar):
                 ├─ speaking_transcricao.py  Vosk (alinhamento.reconhecer, base) → [(palavra, início, fim)]
                 ├─ speaking_metricas.py     duração, palavras/min, pausas, início da fala, % do minuto
                 └─ speaking_llm.py          1 chamada por bateria (llm.gerar_json, base) → fluência/clareza/conteúdo
BANCO      models_speaking.py: speakingquestion, speakingsession, speakinganswer (migrações 0201–0203)
```

Estados da bateria: `em_andamento` → (última resposta) `processando` → `concluida` | `erro` (→ reprocessar →
`processando`); `abandonada` quando outra bateria começa.

Ferramentas, todas já presentes no projeto e gratuitas:

| Necessidade | Ferramenta | Onde |
|---|---|---|
| Voz → texto, com o tempo de cada palavra | Vosk (`vosk-model-small-en-us-0.15`) | `alinhamento.reconhecer` (base) |
| Converter webm/ogg do navegador em PCM 16 kHz | FFmpeg | `midia.audio_pcm` (base) |
| Avaliação da fala | Gemini Flash (grátis no desenvolvimento) | `llm.gerar_json` (base) |
| Cota diária e aviso de privacidade | `exigir_cota("speaking")`, `criarAvisoIA` | base (B-LLM) |
| Timers | `contagemRegressiva`, `formatarTempo` | `nucleo/interface.js` (base) |
| Gravação no navegador | `MediaRecorder` + `getUserMedia` (API do navegador) | gravador próprio (o `gravador.js` exige o reconhecimento de voz do Chrome) |

## API

Todas as rotas exigem login (`APIRouter(..., dependencies=[Depends(usuario_atual)])`). Bateria de outra conta
responde **404**, igual a uma inexistente (`_sessao` em `app/api/speaking.py`). Erros no formato padrão
`{detail, codigo}`.

| Rota | Entrada | Saída | Erros |
|---|---|---|---|
| `POST /api/speaking/sessions` | `{"quantidade": 1–10}` (inteiro estrito; campo a mais → 422) | **201** `SessaoSpeaking` com as perguntas sorteadas | 422 `dados_invalidos`; 503 `llm_nao_configurada` (antes da cota); 429 `limite_de_desafios`; 503 `sem_perguntas` |
| `GET /api/speaking/sessions` | — | `[ResumoSessao]`, da mais recente para a mais antiga | — |
| `GET /api/speaking/sessions/{id}` | — | `SessaoSpeaking` | 404 |
| `POST /api/speaking/sessions/{id}/reprocessar` | — | **202** `SessaoSpeaking` em `processando` (retoma: transcreve só o que falta e refaz a avaliação). **Não gasta a cota** | 404; 409 `nao_reprocessavel` (não está em `erro`, ou `audio_indisponivel`); 409 `limite_de_reprocessamentos` (3 por bateria, DS7); 503 `llm_nao_configurada` |
| `POST /api/speaking/sessions/{id}/answers/{ordem}` | multipart: `gravacao` (arquivo webm/ogg do `MediaRecorder`) | **200** `SessaoSpeaking` atualizada (`proxima_ordem` avança; na última, `estado = "processando"`) | 404 (bateria de outra conta ou `ordem` fora de 1..N); 409 `bateria_encerrada` / `resposta_ja_enviada` / `fora_de_ordem`; 413 `gravacao_grande_demais`; 400 `gravacao_ilegivel` / `gravacao_longa_demais`; 422 sem o arquivo |

**`SessaoSpeaking`:** `id`, `estado`, `quantidade_perguntas`, `one_minute_talk` (quantidade = 1), `criada_em`,
`concluida_em`, `erro`, `resumo`, `proxima_ordem` (próxima pergunta a responder; `null` se todas foram enviadas ou a
bateria não está em andamento) e `respostas[]` com `ordem`, `pergunta {id, categoria, texto}`, `enviada`,
`duracao_gravacao`, `transcricao`, `metricas`, `avaliacao`, `nota_geral`.

**`ResumoSessao`:** `id`, `estado`, `quantidade_perguntas`, `one_minute_talk`, `criada_em`, `concluida_em`,
`nota_geral` (média das respostas avaliadas; `null` enquanto não há avaliação).

**Regras da criação:** a IA precisa estar configurada (conferido **antes** da cota, para um servidor sem chave não
gastar o desafio); sorteio de N perguntas **ativas e distintas** (`func.random()`); as N respostas são criadas vazias
na mesma transação; as baterias `em_andamento` da conta viram `abandonada` (DS5) só quando a nova é criada com sucesso.

**Códigos próprios:**

| Status | `codigo` | Quando |
|---|---|---|
| 503 | `sem_perguntas` | Menos perguntas ativas que o pedido (hoje há 30 e o máximo é 10). A cota já foi gasta nesse caso |
| 409 | `bateria_encerrada` | Envio para bateria que não está `em_andamento` (abandonada, processando, concluída) |
| 409 | `resposta_ja_enviada` | A resposta desta pergunta já foi enviada (inclusive dois envios simultâneos) |
| 409 | `fora_de_ordem` | Envio pulando uma pergunta ainda não respondida |
| 413 | `gravacao_grande_demais` | Arquivo acima de 5 MB |
| 400 | `gravacao_ilegivel` | O FFmpeg não consegue ler o arquivo |
| 400 | `gravacao_longa_demais` | Mais de 62 s (60 s + 2 s de tolerância), medidos no servidor pelo áudio convertido |
| 409 | `nao_reprocessavel` | Reprocessar uma bateria que não está em `erro`, ou cujo erro é `audio_indisponivel` |
| 409 | `limite_de_reprocessamentos` | A bateria já foi reprocessada 3 vezes (DS7) |

**Códigos em `SessaoSpeaking.erro`** (a bateria em `erro`; não são respostas HTTP): `transcricao_indisponivel`,
`audio_indisponivel`, `erro_interno`, `processamento_interrompido` (S5) e os da LLM (S6): `llm_indisponivel`,
`llm_tempo_esgotado`, `llm_resposta_invalida`, `llm_nao_configurada`.

**Avaliação (S6):** cada resposta avaliada tem `avaliacao = {fluencia, clareza, conteudo}`, cada um
`{nota: 0–10, comentario}` (em português), e `nota_geral` = média dos três (calculada pelo servidor). A bateria tem o
`resumo`. Respostas com menos de 3 palavras recebem nota 0 sem passar pela LLM.

**Regras do envio (S4):** confere a bateria e a ordem **antes** de ler o arquivo; lê no máximo 5 MB + 1 byte;
converte para PCM 16 kHz e mede a duração no servidor; grava num temporário em `dados/speaking/<sessão>/`; marca a
resposta com um UPDATE condicional (`enviada_em IS NULL`) e só então renomeia para `<ordem>.pcm` e faz o commit. Quem
perde uma corrida recebe 409 e o temporário é descartado. Na última resposta, a bateria vai para `processando` (UPDATE
condicional no estado: só uma requisição dispara o processamento do S5). Resposta sem fala (áudio legível) é aceita.

## Banco de dados

Modelos em `app/models_speaking.py`, registrados pelo encaixe no fim de `app/models.py`.

```
Usuario ──1:N──► SpeakingSession ──1:N──► SpeakingAnswer ──N:1──► SpeakingQuestion
                 (a bateria)               (uma por pergunta)      (banco compartilhado, sem dono)
```

| Tabela | Campos | Restrições |
|---|---|---|
| `speakingquestion` | `id`, `categoria` (`pessoal`/`opiniao`/`descricao`), `texto`, `ativa` | `uq_speakingquestion_texto`; índice em `categoria` |
| `speakingsession` | `id`, `usuario_id`, `quantidade_perguntas`, `estado`, `criada_em`, `concluida_em`, `erro`, `resumo`, `modelo_llm`, `versao_prompt` | `fk_speakingsession_usuario_id_usuario`; índice em `usuario_id` |
| `speakinganswer` | `id`, `sessao_id`, `pergunta_id`, `ordem`, `enviada_em`, `duracao_gravacao`, `transcricao`, `palavras` (JSON), `metricas` (JSON), `avaliacao` (JSON), `nota_geral` | `uq_speakinganswer_sessao_ordem`; `fk_speakinganswer_sessao_id_speakingsession`; `fk_speakinganswer_pergunta_id_speakingquestion`; índices em `sessao_id` e `pergunta_id` |

- **Estados da sessão** (texto validado no código): `em_andamento` → `processando` → `concluida` | `erro`;
  `abandonada` quando a pessoa começa outra bateria sem terminar esta (DS5).
- **Dono:** a sessão tem `usuario_id`; a resposta pertence à sessão (como o Card ao Deck).
- **Respostas pré-criadas:** uma linha por pergunta sorteada, criada junto com a sessão. O envio só preenche a linha.
- **`palavras`:** `[[palavra, inicio, fim], ...]` do Vosk, para recalcular as métricas sem o áudio (que é apagado).
- **`modelo_llm` / `versao_prompt`:** quem gerou a avaliação, para comparar depois de mudar o prompt ou o modelo.

| Migração | Tipo | Conteúdo |
|---|---|---|
| `0201` | esquema | As três tabelas. `down_revision = "0006"` (faixa 02xx) |
| `0202` | dados | 30 perguntas originais, 10 por categoria. O downgrade apaga só elas e recusa (`BancoIncompativel`) se alguma estiver em uso |
| `0203` | esquema | `speakingsession.reprocessamentos` (inteiro, `server_default 0`): limite de reprocessamentos (DS7, S6) |

## Decisões

| ID | Data | Decisão | Motivo |
|---|---|---|---|
| DM1 | 28/11/2026 | Transcrição com **Vosk** (já no projeto), não com Whisper/faster-whisper | Gratuito e já instalado (sem dependência nova nem mudança no Docker). Medido na Fase 0: 60 s de fala transcritos em ~4,2 s, com tempos por palavra. Perde-se pontuação e um pouco de precisão em fala livre |
| DM2 | 28/11/2026 | Perguntas de um **banco fixo** (migração de dados 0202), não geradas pela LLM | Grátis, não gasta a cota, sem ponto de falha e testes determinísticos |
| DM3 | 28/11/2026 | **One Minute Talk** = bateria de 1 pergunta sorteada (mesmo fluxo) | Evita uma segunda feature para implementar e testar |
| DM4 | 28/11/2026 | Tarefas de **agosto e setembro** ficam fora do escopo: já estão na base (ver "Tarefas × situação") | Algo implementado, mesmo com outra ferramenta, conta como pronto. Alterar `gravador.js`/`player.js` violaria a base protegida |
| DM5 | 28/11/2026 | O usuário prefere sempre ferramentas já presentes no projeto e gratuitas | Decisão do usuário |
| DS1 | 28/11/2026 | Todos os blocos (S1–S9) no mesmo dia, sem cortes | Decisão do usuário |
| DS2 | 28/11/2026 | Feedback da LLM em **português**; trechos citados da fala ficam em inglês | Coerente com a interface |
| DS3 | 28/11/2026 | Tela: atalhos de **1 (One Minute Talk), 3 e 5** perguntas; a API aceita 1–10 | Simples para o usuário, flexível na API |
| DS4 | 28/11/2026 | Botão **"Terminar resposta"** antes dos 60 s | Evita esperar em silêncio; a parada automática aos 60 s continua |
| DS5 | 28/11/2026 | Bateria abandonada no meio vira **`abandonada`** quando a pessoa começa outra; os áudios dela são apagados | Não deixa arquivos órfãos nem sessões penduradas |
| DS6 | 28/11/2026 | Instalar **Playwright + Chromium** (já em `requirements-dev.txt`) no S9, para o teste no navegador com microfone falso | Gratuito e já previsto no projeto |
| DT1 | 28/11/2026 | Processamento com **`BackgroundTasks` do FastAPI** (roda depois da resposta HTTP), com no máximo 2 transcrições simultâneas | O `TestClient` espera a tarefa terminar: testes determinísticos, sem `sleep` |
| DT2 | 28/11/2026 | Gravador próprio na página (não o `gravador.js`) e erros mostrados na própria tela (não o `mostrarErro`) | O `gravador.js` recusa gravar sem o reconhecimento de voz do navegador (Firefox); o modal de erro global leva ao Shadowing (o Membro 3 achou isso no W10.1) |
| DS7 | 28/11/2026 | **No máximo 3 reprocessamentos por bateria**, contados numa coluna nova (migração `0203`) | Reprocessar pode chamar a LLM sem gastar a cota; mesmo padrão do Membro 3 (D4 dele) |
| DT3 | 28/11/2026 | "Modelo do Vosk indisponível" é diferente de "resposta sem fala": consultar `alinhamento._carregar_modelo()` (só chamar, sem alterar) | `reconhecer` devolve `[]` nos dois casos |

## Plano e progresso

### Tarefas × situação

**Agosto e setembro (já na base, DM4):** waveform com WaveSurfer.js e onda calculada no servidor (B9); clique e
arraste na onda levam o vídeo ao ponto (o player é um `<video>` HTML5, não o IFrame do YouTube); ouvir a própria
gravação; velocidade de 0,25x a 1,5x salva por conta (B8); várias tentativas por frase sem reabrir o microfone (cada
uma substitui a anterior); escala temporal da onda; captura com `MediaRecorder`; timer proporcional à frase e à
velocidade; detecção de silêncio com a Web Audio API; troca de frase recarrega a onda. A tolerância configurável foi
descartada pela equipe (decisão D2 da base); a margem de 10% existe como margens fixas (0,1 s / 0,15 s + folga).

**Outubro e novembro:**

| Tarefa | Bloco |
|---|---|
| Modelagem de SpeakingSession, SpeakingQuestion e SpeakingAnswer | S1 |
| Endpoint FastAPI para iniciar bateria de perguntas | S3 |
| Configuração da quantidade de perguntas por bateria | S3 (API), S7 (tela) |
| Desenvolvimento da interface de Speaking | S7, S8 |
| Timer de preparação de 15 segundos | S7 |
| Timer de resposta de 60 segundos | S7 |
| Inicialização automática da gravação ao terminar o preparo | S7 |
| Encerramento automático da gravação ao atingir o limite | S7 |
| Upload do Blob do MediaRecorder via multipart/form-data | S4 (API), S7 (tela) |
| Pipeline de transcrição (Vosk no lugar do Whisper, DM1) | S2 |
| Persistência da transcrição e metadados da tentativa | S5 |
| Modalidade One Minute Talk | S3 (API), S7 (tela) |
| Seleção de perguntas rápidas | S1 (banco), S3 (sorteio) |
| Armazenamento das diferentes respostas de uma bateria | S4 |
| Processamento somente após o término da bateria | S5 |
| Métricas: duração, palavras por minuto, pausas, % do tempo | S2 |
| Envio de transcrição + métricas para avaliação por LLM | S6 |
| Feedback estruturado de fluência, clareza e conteúdo | S6, S8 |
| Testes com Chrome/Firefox e permissões de microfone | S9 |
| Testes de integração áudio → transcrição → avaliação | S9 |

### Mapa de dependências

```
S1 Modelos + migrações (0201 esquema, 0202 perguntas)
 ├─► S2 Transcrição (Vosk) + métricas
 └─► S3 API: criar / listar / ver a bateria
        └─► S4 API: enviar o áudio de cada resposta
               └─► S5 Processamento no fim da bateria (usa S2)
                      └─► S6 Avaliação pela LLM + reprocessar
S3 + S4 ──► S7 Tela: início, microfone, timers, gravação e envio
S5 + S6 + S7 ──► S8 Tela: processando, resultado, erros, navbar e CSS
tudo ──► S9 Integração, navegador e entrega ao Membro 4
```

### Blocos

| ID | Bloco | Depende de | Status |
|---|---|---|---|
| S1 | Modelos e migrações (0201 esquema, 0202 banco de perguntas) | — | ✅ concluído (`c7e7f98`) |
| S2 | Transcrição (Vosk) e métricas | S1 | ✅ concluído (`1e7a1dc`) |
| S3 | API da bateria (criar com cota, listar, ver; One Minute Talk; isolamento) | S1 | ✅ concluído (`e2f6a96`) |
| S4 | Envio das respostas (multipart, 413, duração no servidor, ordem) | S3 | ✅ concluído (`237295a`) |
| S5 | Processamento no fim da bateria (BackgroundTasks, recuperação, limpeza) | S2, S4 | ✅ concluído (`7145b40`) |
| S6 | Avaliação pela LLM e reprocessar | S5 | ✅ concluído (`3633af9`) |
| S7 | Tela da bateria (microfone, timers 15 s/60 s, gravação automática, envio) | S3, S4 | ✅ concluído (`09b8037`) |
| S8 | Tela de resultado, erros, histórico, navbar e CSS | S5, S6, S7 | ✅ concluído (`12f3cb4`); bug de CSS corrigido no S9 |
| S9 | Integração, navegador (Playwright) e entrega ao Membro 4 | tudo | ✅ concluído, aguardando commit |

### Registro por bloco

**Fase 0 (28/11/2026):** auditoria concluída. Baseline na branch `Membro2` (`49636dd`): SQLite 266 ✔ / 2 pulados /
0 falhas; `ruff` limpo; `test_base_protegida` verde; Alembic na `0006`. Postgres e E2E não executáveis nesta
máquina (sem Docker; Playwright não instalado). Vosk medido: 60 s de fala → 4,2 s de transcrição, pico de 289 MB.

#### S1 — Modelos e migrações
- **Status:** concluído (28/11/2026), commit `c7e7f98`. Banco local: o `dados/estudos.db` antigo (0002, decks sem
  dono) foi movido para `dados/backup/estudos-antes-do-S1-0002-decks-sem-dono.db` (opção "a" do usuário) e um banco
  novo foi criado pelo `app.migrar`, já na 0202 com as 30 perguntas.
- **Tarefas atendidas:** modelagem de SpeakingSession, SpeakingQuestion e SpeakingAnswer; banco das perguntas rápidas
  (o sorteio fica no S3).
- **Arquivos:** `app/models_speaking.py` (novo), `migrations/versions/0201_speaking_challenge.py` (novo, gerado pelo
  autogenerate e revisado: FKs nomeadas, estilo das migrações da base), `migrations/versions/0202_speaking_perguntas_iniciais.py`
  (novo), `tests/speaking/__init__.py` e `tests/speaking/test_speaking_modelos.py` (novos); **encaixe:** 1 linha em
  `app/models.py` (`import app.models_speaking`).
- **Decisões:** respostas pré-criadas com a sessão; métricas/avaliação em JSON; `palavras` guardadas para recalcular
  sem o áudio; perguntas escritas na própria migração (resultado sempre igual).
- **Testes:** 9 novos (estado inicial, respostas vazias, ordem única, texto único, JSON de ida e volta, 30 perguntas
  10/10/10, downgrade apaga só as iniciais e sobe de novo, downgrade recusa pergunta em uso, nomes de FKs/UNIQUEs).
  Suíte: **275 ✔ / 2 pulados / 0 falhas** (266 + 9); `ruff` limpo; `test_base_protegida` verde.
  **Mutações (6/6 detectadas):** sem UNIQUE de ordem; downgrade sem conferir uso; downgrade apagando tudo; FK sem nome;
  uma pergunta a menos; coluna JSON como texto na migração.
- **Problemas:** a primeira rodada das mutações não mostrou o resultado (filtro de saída errado); repetida mostrando os
  testes que falharam em cada uma, com os arquivos conferidos byte a byte depois. **`python -m app.migrar` no
  `dados/estudos.db` local parou na 0003** (problema anterior ao S1: o banco estava na 0002, com 2 decks sem dono e
  nenhuma conta; nada foi alterado, backup criado). A migração foi validada numa cópia do `dados/estudos_membro4.db`:
  0006 → 0202, 30 perguntas.
- **Próxima ação:** Etapa A do S2 (transcrição com Vosk e métricas).

#### S2 — Transcrição (Vosk) e métricas
- **Status:** concluído (28/11/2026), commit `1e7a1dc`.
- **Tarefas atendidas:** pipeline de transcrição (Vosk, DM1); extração das métricas (duração, palavras por minuto,
  pausas, % do tempo).
- **Arquivos (todos novos):** `app/services/speaking_transcricao.py` (`pcm_da_gravacao`, `duracao`, `transcrever`,
  `texto`; exceções `GravacaoIlegivel` e `TranscricaoIndisponivel`), `app/services/speaking_metricas.py` (`calcular`),
  `tests/speaking/conftest.py` (fixture `gravacao_de_teste`: webm/ogg reais gerados pelo FFmpeg),
  `tests/speaking/test_speaking_metricas.py`, `tests/speaking/test_speaking_transcricao.py`. Base: nenhum arquivo.
- **Decisões:** métricas como funções puras (recalculáveis a partir de `palavras`); "% do tempo" mede o trecho falado
  e a espera até começar fica em `inicio_fala`; pausa = intervalo **maior** que 0,5 s; "sem modelo" lança
  `TranscricaoIndisponivel` em vez de devolver `[]` (DT3); `texto()` junta as palavras (o Vosk não pontua).
- **Testes:** 20 novos (+1 opcional `VOSK_REAL`). Suíte: **295 ✔ / 3 pulados / 0 falhas**; `ruff` limpo;
  `test_base_protegida` verde; cobertura dos dois serviços 100%. `VOSK_REAL` com 60 s de fala real: ✔.
  **Mutações (8/8 detectadas):** pausa com `>=`; sem teto de 100%; sem ordenar; ppm pelo limite; sem conferir o
  modelo; erro do FFmpeg não convertido; bytes por segundo errado; PCM vazio chamando o Vosk.
- **Problemas:** na mutação "bytes por segundo errado", o teste `test_duracao_pelo_tamanho_do_pcm` passava, porque
  calculava o esperado com a própria constante do código; corrigido para um número fixo (64.000 bytes = 2 s) e agora
  falha com a mutação.
- **Próxima ação:** Etapa A do S3 (API da bateria).

#### S3 — API da bateria
- **Status:** concluído (28/11/2026), commit `e2f6a96`.
- **Tarefas atendidas:** endpoint para iniciar a bateria; configuração da quantidade de perguntas (API); modalidade
  One Minute Talk (API: quantidade 1); seleção das perguntas rápidas (sorteio).
- **Arquivos:** `app/schemas_speaking.py`, `app/services/speaking_sessoes.py`, `app/api/speaking.py`,
  `tests/speaking/test_speaking_api_sessoes.py` (novos); `tests/speaking/conftest.py` (cota zerada a cada teste e
  fixture `perguntas`); **encaixe:** 2 linhas em `app/main.py` (`from app.api import speaking` /
  `rotas += [speaking.router]`). O router da página entra no S7.
- **Decisões:** dependências na ordem IA configurada → cota (503 não gasta desafio); `quantidade` com `strict=True`
  ("3", 2.5 e `true` → 422); `proxima_ordem` para a tela retomar a bateria depois de recarregar; sortear **antes** de
  abandonar (se o sorteio falhar, nada muda); histórico com a média só das respostas avaliadas.
- **Testes:** 26 novos. Suíte: **321 ✔ / 3 pulados / 0 falhas**; `ruff` limpo; `test_base_protegida` verde;
  `test_protecao_api` cobre as 3 rotas novas (401 sem login); cobertura dos arquivos do Speaking 100%.
  **Mutações (11/11 detectadas, a 11ª depois de um teste novo):** sem conferir o dono; cota antes da IA; sem cota;
  sem abandonar; abandonar de todas as contas; sortear inativas; quantidade até 11; aceitar campo a mais; histórico
  de todas as contas; média contando nota ausente como zero; abandonar antes de sortear.
- **Problemas:** (1) a mutação "abandonar antes de sortear" passou sem ser detectada: nenhum teste cobria uma falha
  no sorteio com uma bateria em andamento. Criado `test_falha_no_sorteio_nao_abandona_a_bateria_em_andamento`, que
  agora a detecta. (2) O script das mutações passou do tempo limite do terminal e terminou em segundo plano; os
  arquivos só foram tocados depois de ele restaurá-los (conferido byte a byte).
- **Próxima ação:** Etapa A do S4 (envio das respostas).

#### S4 — Envio das respostas
- **Status:** concluído (28/11/2026), commit `237295a`.
- **Tarefas atendidas:** upload do Blob do MediaRecorder via multipart/form-data (lado do servidor); armazenamento
  das diferentes respostas de uma bateria.
- **Arquivos:** `app/services/speaking_arquivos.py` e `app/services/speaking_respostas.py` (novos);
  `app/api/speaking.py` (rota de envio + tabela `_ERROS` exceção → status/código); `app/services/speaking_sessoes.py`
  (apaga os áudios das baterias abandonadas, depois do commit); `tests/speaking/conftest.py` (fixture automática
  `pasta_de_audios`: os testes nunca escrevem em `dados/speaking`); `tests/speaking/test_speaking_api_respostas.py`
  (novo). Base: nenhum arquivo.
- **Decisões:** guarda o PCM já convertido (o S5 não chama o FFmpeg de novo); confere bateria, dono, ordem e repetição
  **antes** de ler o arquivo; UPDATE condicional + temporário renomeado no fim (corrida segura); ordem obrigatória;
  resposta sem fala é aceita; tolerância de 2 s além dos 60. **Mudança em relação à Etapa A:** a rota é `def` (não
  `async`): o FastAPI a roda numa thread, então ler o arquivo, o FFmpeg e o banco (síncrono) não bloqueiam o servidor,
  sem precisar de `to_thread`. O 413 usa o número (a constante `HTTP_413_REQUEST_ENTITY_TOO_LARGE` está obsoleta e
  gerava aviso).
- **Testes:** 25 novos (webm e ogg reais; última resposta → `processando`; One Minute Talk; silêncio aceito; 413;
  ilegível; 63 s recusado e 61,5 s aceito; sem arquivo 422; repetida, fora de ordem, ordem inexistente, abandonada, em
  processamento; outra conta 404 sem gravar nada; abandono apaga os áudios só da conta; corrida simulada; recusas sem
  converter; temporários distintos). Suíte: **346 ✔ / 3 pulados / 0 falhas**; `ruff` limpo; `test_base_protegida`
  verde; cobertura dos arquivos do Speaking 100%.
  **Mutações (11/11 detectadas, 2 depois de testes novos):** sem limite de duração; sem tolerância; sem limite de
  tamanho; sem conferir a ordem; sem conferir o estado; UPDATE sem condição; temporário não descartado; nunca vai para
  `processando`; abandono não apaga os áudios; arquivo temporário com nome fixo; sem conferir a repetição antes de ler.
- **Problemas:** duas mutações passaram na primeira rodada. (1) "Sem conferir se já foi enviada": o UPDATE condicional
  recusava do mesmo jeito, mas depois de converter o arquivo; criado o teste de que envios recusados pela conferência
  não chamam o FFmpeg. (2) "Temporário com nome fixo": o teste de corrida é sequencial e não via a colisão; criado o
  teste de que cada envio ganha um temporário próprio. Nas duas, a mutação agora é detectada.
- **Próxima ação:** Etapa A do S5 (processamento no fim da bateria).

#### S5 — Processamento no fim da bateria
- **Status:** concluído (28/11/2026), commit `7145b40`.
- **Tarefas atendidas:** processamento somente após o término da bateria; persistência da transcrição e dos metadados
  da tentativa (palavras com tempos, texto, métricas).
- **Arquivos:** `app/services/speaking_processamento.py` (novo: `agendar`, `processar`, `recuperar_se_interrompida`,
  `em_execucao`); `app/services/speaking_respostas.py` (`registrar` devolve se foi ele que passou a bateria para
  `processando`); `app/api/speaking.py` (`BackgroundTasks` no envio; recuperação no `GET /sessions/{id}`);
  `tests/speaking/conftest.py` (Vosk falso **automático** em todos os testes do Speaking + marcador `vosk_real`);
  `tests/speaking/test_speaking_processamento.py` (novo); ajustes em `test_speaking_api_respostas.py` (o teste do S4
  desliga o processamento) e `test_speaking_transcricao.py` (o teste opcional usa o marcador `vosk_real`). Base:
  nenhum arquivo.
- **Decisões:** `BackgroundTasks` com o **engine da própria requisição** (os testes trocam só a dependência
  `get_session`; abrir `db.engine` na tarefa escreveria no banco real); marca "em execução" no `agendar`, antes da
  resposta HTTP; commit por resposta e retomada (pula as já transcritas); semáforo de 2 transcrições; áudios apagados
  só depois de tudo transcrito (em erro, ficam para reprocessar); recuperação ao consultar, com carência de 30 s
  contada da última resposta enviada. No S6, a avaliação pela LLM entra antes de "concluida".
- **Códigos gravados em `SpeakingSession.erro`:** `transcricao_indisponivel` (modelo do Vosk não carrega),
  `audio_indisponivel` (o `<ordem>.pcm` sumiu), `erro_interno` (erro inesperado, com a stack no log),
  `processamento_interrompido` (servidor reiniciado no meio).
- **Testes:** 17 novos. Suíte: **363 ✔ / 3 pulados / 0 falhas**; `ruff` limpo; `test_base_protegida` verde;
  cobertura dos arquivos do Speaking 100%; nenhum arquivo criado em `dados/` pelos testes.
  **Mutações (14/14 detectadas, 2 depois de testes novos):** não apagar os áudios; Vosk indisponível como erro
  interno; erro inesperado deixando preso; sem commit por resposta; transcrever de novo as já feitas; sem semáforo;
  processar fora de `processando`; recuperação sem carência; recuperação ignorando "em execução"; não sair da lista
  "em execução"; rota sem recuperação; agendar sem conferir o UPDATE do estado; agendar sem marcar "em execução";
  concluída sem data.
- **Problemas:** (1) com o processamento ligado, os testes do S4 passaram a rodar o **Vosk real** em segundo plano
  (e um deles quebrou, porque os áudios passaram a ser apagados): criado o Vosk falso automático, e o teste do S4
  desliga o processamento. (2) Dois testes meus usavam `monkeypatch.undo()`, que desfaz **todas** as substituições
  (Vosk falso, pasta temporária); trocado por religar só o `processar` original. (3) Duas mutações passaram na
  primeira rodada (agendar sem conferir o UPDATE; agendar sem marcar "em execução"): criados um teste da corrida no
  `registrar` e um teste direto do `agendar`; agora ambas são detectadas.
- **Próxima ação:** Etapa A do S6 (avaliação pela LLM e reprocessar).

#### S6 — Avaliação pela LLM e reprocessar
- **Status:** concluído (28/11/2026), commit `3633af9`.
- **Tarefas atendidas:** envio de transcrição + métricas para avaliação por LLM; retorno estruturado de feedback de
  fluência, clareza e conteúdo.
- **Arquivos:** `app/services/speaking_llm.py` (novo: prompt, schemas, `modelo_para(ordens)`, `avaliar`);
  `migrations/versions/0203_speaking_reprocessamentos.py` (novo); `app/models_speaking.py` (`reprocessamentos`);
  `app/services/speaking_processamento.py` (avaliação depois da transcrição; falha da LLM → `erro` com o código dela;
  `reprocessar`); `app/api/speaking.py` (rota `POST /sessions/{id}/reprocessar`, 202);
  `tests/speaking/conftest.py` (`avaliacao_valida`); `tests/speaking/test_speaking_avaliacao.py` (novo); dois testes do
  S5 passaram a preparar a resposta da LLM. Base: nenhum arquivo (o `llm.py` só é usado). Banco local migrado para a
  0203 (backup criado).
- **Decisões:** uma chamada por bateria; schema por bateria exigindo exatamente as ordens enviadas (a nova tentativa
  do `llm.gerar_json` cobre o erro); respostas com menos de 3 palavras não vão à LLM (nota 0); sem fala nenhuma, zero
  chamadas; média calculada pelo servidor; modelo e versão do prompt gravados; áudios apagados antes da LLM;
  reprocessar sem cota, com limite de 3 (DS7), UPDATE condicional e marca "em execução" **antes** do commit (a última
  resposta foi enviada há tempo, e a recuperação do S5 daria a bateria como interrompida no intervalo).
- **Testes:** 25 novos. Suíte: **388 ✔ / 3 pulados / 0 falhas**; `ruff` limpo; `test_base_protegida` verde;
  `test_protecao_api` cobre as 5 rotas do Speaking; cobertura dos arquivos do Speaking 100%.
  **Mutações (17/17 detectadas, 1 depois de um teste novo):** sem exigir as ordens exatas; respostas sem fala à LLM;
  mínimo de 1 palavra; soma no lugar da média; sem o aviso de transcrição automática; sem métricas na mensagem; sem
  gravar o modelo; erro da LLM como erro interno; reprocessar sem limite; reprocessar de qualquer estado; reprocessar
  áudio sumido; não contar o reprocessamento; marcar "em execução" depois do commit; corrida que não desmarca;
  reprocessar sem exigir a IA; reprocessar gastando cota; migração sem valor padrão.
- **Problemas:** (1) dois testes do S5 quebraram, como esperado: as respostas deles têm fala e agora a LLM é chamada;
  passaram a preparar a resposta da `llm_falsa`. (2) Ao revisar o `reprocessar`, vi que marcar "em execução" só no
  agendamento deixaria uma janela para a recuperação do S5 dar a bateria como interrompida; corrigido antes dos
  testes (marca antes do commit). (3) A mutação "reprocessar de qualquer estado" passou na primeira rodada: o UPDATE
  condicional recusava igual, mas tirava a marca "em execução" de uma bateria que estava de fato processando. Criado
  o teste do clique durante o processamento; agora a mutação é detectada.
- **Próxima ação:** Etapa A do S7 (tela da bateria).

#### S7 — Tela da bateria
- **Status:** concluído (28/11/2026), commit `09b8037`. **Teste manual do usuário (Chrome):** criar bateria,
  microfone, preparo de 15 s, gravação automática até 60 s, envio e processamento completo (~7 s: Vosk + Gemini em
  1,6 s) ✔. A tela ficava em "Processando…" (esperado: a consulta do andamento é do S8). Não testados manualmente:
  negar o microfone, retomar depois de recarregar, sair durante a gravação (ficam para o teste no navegador do S9).
- **Tarefas atendidas:** interface de Speaking; timer de preparação de 15 s; timer de resposta de 60 s; início
  automático da gravação ao fim do preparo; encerramento automático ao atingir o limite; quantidade de perguntas e One
  Minute Talk na tela; upload do Blob via multipart (lado do navegador).
- **Arquivos (novos):** `app/templates/paginas/speaking.html` (telas `inicio`, `bateria`, `retomar`, `processando`,
  cada uma com `[data-erro]`), `app/static/js/paginas/speaking.js`, `app/static/js/componentes/speaking-gravador.js`
  (microfone + `MediaRecorder`; webm no Chrome, ogg no Firefox), `app/static/js/nucleo/api-speaking.js`,
  `app/static/css/speaking.css`, `tests/speaking/test_speaking_paginas.py`. **Alterados:** `app/api/speaking.py`
  (router `paginas`, `GET /speaking` com `pagina_protegida`). **Encaixes:** `app/main.py` (`speaking.paginas`),
  `app/static/js/main.js` (1 linha), `app/templates/base.html` (1 linha, CSS).
- **Decisões:** microfone pedido **antes** de criar a bateria (negar não gasta cota); um pedido de microfone por
  bateria (fica aberto entre as perguntas: a gravação começa sozinha); a resposta gravada fica guardada até o servidor
  confirmar ("Tentar enviar de novo" sem regravar); `resposta_ja_enviada`/`fora_de_ordem` → recarrega a bateria e segue
  de onde o servidor está; bateria na URL (`?bateria=ID`) e tela "Continuar a bateria" (o microfone só pode ser pedido
  a partir de um clique); erros na própria tela (DT2); limpeza ao sair (timers, gravação e microfone).
- **Testes:** 16 novos (login/redirecionamento, telas e espaços de erro, opções 1/3/5, CSS e JS na página, arquivos
  servidos, sem `innerHTML` no código, imports apontando para arquivos e nomes que existem, tempos da tela × servidor).
  Sintaxe dos 3 arquivos JS conferida com `deno lint` (o Deno está na venv). Suíte: **404 ✔ / 3 pulados / 0 falhas**;
  `ruff` limpo; `test_base_protegida` verde. **Mutações (10/10 detectadas):** sem o import no `main.js`; sem o router
  da página; sem o CSS; tela sem espaço de erro; `innerHTML` na pergunta; preparo de 10 s; import com caminho errado;
  import de nome inexistente; página sem login; opção de quantidade trocada.
- **Não testado automaticamente:** o fluxo na tela (microfone, timers, gravação, envio, retomada) — não há Node nem
  Playwright instalados para isso. Fica para o teste manual do usuário agora e para o teste no navegador com microfone
  falso no S9 (DS6).
- **Problemas:** o teste "sem innerHTML" achou a palavra num **comentário** ("nunca innerHTML"); passou a olhar só o
  código.
- **Próxima ação:** teste manual do usuário; depois, Etapa A do S8.

#### S8 — Tela de resultado, erros, histórico e navbar
- **Status:** concluído (28/11/2026), commit `12f3cb4`. O E2E do S9 achou um bug de CSS deste bloco (a faixa de
  erro aparecia vazia em todo resultado); corrigido no S9.
- **Tarefas atendidas:** interface de Speaking (completa); retorno estruturado de feedback de fluência, clareza e
  conteúdo (na tela).
- **Arquivos:** `app/static/js/componentes/speaking-resultado.js` (novo: funções puras de texto — mensagem de cada
  código de erro, etiquetas das métricas, média, tipo da bateria, data, números com vírgula);
  `app/static/js/paginas/speaking.js` (consulta do andamento a cada 2 s, tela de resultado, "Tentar de novo",
  histórico); `app/templates/paginas/speaking.html` (tela `resultado`, lugar do histórico); `speaking.css`;
  `app/schemas_speaking.py` + `speaking_sessoes.visao_completa` (`reprocessamentos_restantes` e `pode_reprocessar`);
  testes: `test_speaking_resultado_js.py` (novo, executa o JS com o Deno da venv), `test_speaking_paginas.py`,
  `test_speaking_avaliacao.py`. **Encaixe:** 1 linha no `base.html` (botão 🎤 Speaking na navbar).
- **Decisões:** consulta periódica (2 s) em vez de WebSocket/SSE, como o `/status` do player; uma tela de resultado
  para `concluida` e `erro` (o que já foi salvo continua visível); funções de texto puras e separadas para testar sem
  navegador. **Acréscimo à Etapa A:** além de `reprocessamentos_restantes`, a API informa `pode_reprocessar` (o
  servidor decide; a tela não repete a regra de `audio_indisponivel`).
- **Testes:** 20 novos (14 executando o JS no Deno: etiquetas, plural, vírgula decimal, média, mensagens de todos os
  códigos de erro do servidor, nomes de todos os estados). Suíte: **424 ✔ / 3 pulados / 0 falhas**; `ruff` e
  `deno lint` limpos; `test_base_protegida` verde. **Mutações (11/12 detectadas):** média com ausente como zero;
  mensagem de erro faltando; ponto decimal; sem fala com métricas zeradas; estado sem nome; sem botão na navbar;
  resultado sem "Tentar de novo"; `pode_reprocessar` ignorando o limite ou `audio_indisponivel`; `innerHTML` no
  comentário da IA; import de nome inexistente. **Não detectada:** plural com `n > 1` no lugar de `n === 1` — é
  **equivalente**: só difere com `n = 0`, que nunca chega à função (sem pausas há texto próprio; bateria tem ≥ 1
  pergunta).
- **Não testado automaticamente:** a consulta periódica e a montagem da tela no navegador (S9).
- **Próxima ação:** teste manual do usuário; depois, Etapa A do S9.

#### S9 — Integração, navegador e entrega ao Membro 4
- **Status:** concluído (28/11/2026), aguardando commit.
- **Tarefas atendidas:** testes com Chrome/Firefox e permissões de microfone; testes de integração áudio →
  transcrição → avaliação.
- **Arquivos:** `tests/speaking/test_speaking_e2e.py` (novo), `tests/speaking/test_speaking_integracao.py` (novo),
  `app/static/css/speaking.css` (correção do bug), este README (Arquitetura, Testes, Alterações na base, Para o
  Membro 4). Ambiente: `playwright==1.64.1` instalado na venv (já estava no `requirements-dev.txt`) e o Firefox do
  Playwright (`python -m playwright install firefox`, DS8); o Chromium já estava no cache.
- **E2E (`E2E=1`), Chromium e Firefox, 6 cenários cada:** One Minute Talk (preparo de 15 s → grava sozinho → para
  sozinho aos 60 s → "processando" → resultado aparece sozinho, com a transcrição lenta para exigir várias consultas);
  bateria de 3 com "Terminar resposta", recarregar no meio e "Continuar a bateria", e o histórico; microfone negado
  (mensagem + cota intacta); sair durante a gravação (microfone desligado); erro da LLM + "Tentar de novo"; IA não
  configurada (botão desligado). Microfone falso dos navegadores e relógio controlado (`page.clock`).
- **Integração (sempre):** bateria de 3 pela API, com webm e ogg reais: a duração, as palavras do Vosk (falso), as
  métricas, a mensagem enviada à LLM e a avaliação gravada batem em cada etapa. **Opcional com tudo de verdade**
  (`VOSK_REAL` + `LLM_REAL=1`, `gemini-flash-lite-latest`): ✔ em 14–18 s para 60 s de fala. Com a pergunta real
  "Describe a typical weekend for you." e um áudio sobre vetores, a IA deu conteúdo 4–5 e explicou que a resposta fugiu
  do tema (o prompt avalia a aderência à pergunta).
- **Bug achado pelo E2E (S8):** `.speaking-falha { display: flex }` vencia o atributo `hidden` (regra padrão do
  navegador), e a faixa de erro aparecia **vazia em todo resultado** — e continuava depois de "Tentar de novo" dar
  certo. Relatado, aprovado e corrigido com `.speaking [hidden] { display: none !important; }`. Os testes em Python e
  no Deno não aplicam CSS; só o navegador revelou.
- **Mutações na tela (9/9 detectadas, 1 depois de ajustar o teste):** gravação não começa sozinha; não para aos 60 s;
  sem consulta repetida do andamento; microfone não desligado ao sair; bateria criada antes do microfone; sem a tela
  de retomar; sem a regra do `hidden`; "Tentar de novo" sem chamar a API; microfone não fechado no fim. A de
  consulta repetida passou na 1ª rodada (o processamento falso terminava antes da 1ª consulta); com a transcrição
  lenta no cenário, passou a ser detectada.
- **Qualidade observada (LLM real, modelo lite):** numa das rodadas, os comentários vieram **sem acentos** ("Voce",
  "vocabulario"). Não alterei o prompt (seria mudança no S6); se quiser, dá para pedir acentuação explícita nas
  instruções e subir a `VERSAO_PROMPT`.
- **Suíte final:** SQLite **425 ✔ / 5 pulados (opcionais) / 0 falhas**, cobertura total 91% (arquivos do Speaking
  100%); **E2E 25 ✔** (12 do Speaking em Chromium + Firefox, 13 da base); `ruff` e `deno lint` limpos;
  `test_base_protegida` verde. **Postgres: não executado** (sem Docker nesta máquina; rodar na integração).
- **Próxima ação:** commit do S9; restaurar o `docs/guias/PROMPT_INICIAL.md` antes (`git restore`); trocar a chave do
  Gemini que apareceu na conversa.

## Testes

```bash
pytest tests/speaking                                   # tudo do Speaking (sem rede: LLM e Vosk falsos)
pytest                                                  # a suíte inteira
E2E=1 pytest tests/speaking/test_speaking_e2e.py        # navegador: Chromium E Firefox (microfone falso)
VOSK_REAL=<áudio com fala> pytest tests/speaking -k vosk_real                     # Vosk de verdade
VOSK_REAL=<áudio com fala> LLM_REAL=1 pytest tests/speaking/test_speaking_integracao.py -s --no-cov   # tudo de verdade
```

- **Fixtures** (`tests/speaking/conftest.py`): `vosk_falso` (automática: o Vosk nunca roda de verdade, salvo com o
  marcador `vosk_real`), `pasta_de_audios` (automática: áudios num diretório temporário), `cota_nova` (automática),
  `perguntas`, `gravacao_de_teste` (webm/ogg reais gerados pelo FFmpeg) e `avaliacao_valida(...)` (resposta válida
  da LLM para a `llm_falsa`).

| Arquivo | Cobre |
|---|---|
| `test_speaking_modelos.py` | modelos, restrições do banco, migrações 0201/0202 (30 perguntas, downgrade seguro, nomes de FKs) |
| `test_speaking_metricas.py` | métricas (funções puras) |
| `test_speaking_transcricao.py` | conversão FFmpeg (webm/ogg), duração, transcrição, "modelo indisponível"; opcional `VOSK_REAL` |
| `test_speaking_api_sessoes.py` | criar (cota, IA antes da cota, sorteio, One Minute Talk, abandono), listar, ver, isolamento |
| `test_speaking_api_respostas.py` | envio (413, ilegível, > 62 s, ordem, estado, isolamento, corrida, limpeza) |
| `test_speaking_processamento.py` | processamento em segundo plano, falhas, retomada, recuperação, limite de 2 transcrições |
| `test_speaking_avaliacao.py` | avaliação pela LLM (schema exato, falhas, sem fala), reprocessar (limite, corrida) |
| `test_speaking_paginas.py` | página `/speaking`, encaixes, arquivos estáticos, sem `innerHTML`, imports |
| `test_speaking_resultado_js.py` | funções de texto do resultado, executadas no Deno (pulado sem Deno) |
| `test_speaking_integracao.py` | áudio → transcrição → métricas → LLM → banco; opcional com tudo de verdade |
| `test_speaking_e2e.py` | navegador real (`E2E=1`), Chromium e Firefox: os 6 cenários do fluxo na tela |

## Alterações na base

**Nenhuma.** Só os pontos de encaixe do Membro 2, cada um logo abaixo do comentário `Membro 2 (Speaking)`:

| Arquivo | Linhas |
|---|---|
| `app/models.py` | `import app.models_speaking  # noqa: E402, F401` |
| `app/main.py` (`_rotas_das_features`) | `from app.api import speaking` / `rotas += [speaking.router, speaking.paginas]` |
| `app/static/js/main.js` | `import "./paginas/speaking.js";` |
| `app/templates/base.html` (CSS) | `<link rel="stylesheet" href="/static/css/speaking.css">` |
| `app/templates/base.html` (navbar) | `<button class="nav-btn" hx-get="/speaking" ...>🎤 Speaking</button>` |

`requirements.txt`: nenhuma linha (sem dependência nova). `tests/test_base_protegida.py`: verde em todos os blocos.
`docs/guias/PROMPT_INICIAL.md` foi editado localmente para o prompt inicial e **não** foi commitado.

## Para o Membro 4

| Item | Speaking |
|---|---|
| **Dependências novas** | **Nenhuma** em produção. Usa o Vosk (`vosk==0.3.45`, modelo `vosk-model-small-en-us-0.15`, ~40 MB em `dados/modelos/`, baixado no primeiro uso) e o FFmpeg, que já estão na base. Desenvolvimento: `playwright==1.64.1` (já no `requirements-dev.txt`) + `python -m playwright install chromium firefox` para o E2E |
| **Variáveis de ambiente** | **Nenhuma nova.** Usa as da LLM da base (`LLM_CHAVE`, `LLM_MODELO`...). Sem `LLM_CHAVE`, o app sobe e a página do Speaking explica que a IA não está configurada (503 `llm_nao_configurada` na API, antes de gastar a cota) |
| **URLs externas** | API da LLM (`LLM_BASE_URL`, Gemini: `generativelanguage.googleapis.com`); download do modelo do Vosk (`alphacephei.com`, só se `dados/modelos/` estiver vazio; já usado pela base) |
| **Arquivos em disco** | `dados/speaking/<sessão>/<ordem>.pcm` (PCM 16 kHz, ~1,9 MB por minuto): só até a transcrição; apagados ao concluir e ao abandonar a bateria. Em erro de transcrição, ficam para reprocessar |
| **Migrações** | `0201` (esquema, `down_revision = "0006"`), `0202` (**dados**: 30 perguntas), `0203` (esquema: `reprocessamentos`). Na integração, `alembic merge` com as cabeças do Reading (`01xx`) e do Writing (`03xx`) |
| **Alterações na base** | Nenhuma (só os encaixes acima) |
| **CPU, memória e tempos** | Vosk: ~4,2 s para transcrever 60 s de fala (i7-1165G7, 8 núcleos), pico de ~289 MB no processo; no máximo 2 transcrições simultâneas. LLM (`gemini-flash-lite-latest`): ~1,5 s por bateria. Cadeia completa real (envio de 60 s + FFmpeg + Vosk + LLM): ~14–18 s |
| **Processo** | Um processo só (BackgroundTasks e a lista "em execução" em memória), como o resto da base |
| **Suíte final** | SQLite **425 ✔ / 5 pulados (opcionais) / 0 falhas**; E2E (`E2E=1`) **25 ✔** (Speaking em Chromium **e** Firefox + base); cadeia real (`VOSK_REAL` + `LLM_REAL=1`) ✔; `ruff` limpo. **Postgres: não executado** (sem Docker na máquina do Membro 2): rodar com `TEST_DATABASE_URL` na integração, incluindo o sobe/desce das migrações 0201–0203 |

- **Atenção na integração:** `app/services/speaking_transcricao.py` chama `alinhamento._carregar_modelo()` (função
  interna da base, só chamada, não alterada) para separar "modelo indisponível" de "sem fala". Se ela for renomeada,
  `tests/speaking/test_speaking_transcricao.py` acusa.
- **Modelo da LLM (achado em 28/11/2026, no teste manual do S7):** com uma chave nova do AI Studio (plano gratuito),
  `gemini-flash-latest` e `gemini-3.8-flash` **não respondiam** (timeout de 60–90 s, até pela API nativa), e
  `gemini-2.5-flash` responde 404 ("no longer available to new users"). `gemini-flash-lite-latest` respondeu em
  ~1,5 s com uma avaliação completa do Speaking. No `.env` local foi usado `LLM_MODELO=gemini-flash-lite-latest`
  (sem mudar o código nem o `.env.example`). Conferir o modelo do deploy no B16.
- **Processo único:** a lista de baterias "em execução" e o semáforo de transcrições ficam em memória
  (`speaking_processamento.py`), como os downloads e as cotas da base. Com mais de um processo, a recuperação de
  bateria presa poderia marcar como interrompida uma bateria que outro processo está transcrevendo (pendência do B16).
