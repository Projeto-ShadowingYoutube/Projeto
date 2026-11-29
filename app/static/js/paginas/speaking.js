// Página do Speaking Challenge / One Minute Talk (templates/paginas/speaking.html), Membro 2. Telas na mesma página:
//   início (quantidade, aviso de IA, cota, histórico) → bateria (preparo 15 s → gravação automática até 60 s → envio,
//   pergunta a pergunta) → processando (consulta o andamento a cada 2 s) → resultado (notas, comentários, transcrição,
//   métricas; em "erro", a mensagem e "Tentar de novo").
//   retomar: a página foi recarregada no meio da bateria (o microfone só pode ser pedido a partir de um clique).
// A bateria aberta fica na URL (/speaking?bateria=7): recarregar volta a ela.
// Conteúdo do servidor (perguntas, mensagens) entra só com textContent, nunca innerHTML.
import { criarAvisoIA } from "../componentes/aviso-ia.js";
import { criarEstadoVazio } from "../componentes/estado-vazio.js";
import { abrirMicrofone, fecharMicrofone, gravar } from "../componentes/speaking-gravador.js";
import {
    CRITERIOS, NOMES_DOS_ESTADOS, dataCurta, etiquetasDasMetricas, formatarNumero, mediaDasNotas, mensagemDoErro,
    tipoDaBateria,
} from "../componentes/speaking-resultado.js";
import { api } from "../nucleo/api.js";
import { apiSpeaking } from "../nucleo/api-speaking.js";
import { contagemRegressiva, formatarTempo } from "../nucleo/interface.js";
import { registrarPagina } from "../nucleo/paginas.js";

const PREPARO_SEGUNDOS = 15;
const RESPOSTA_SEGUNDOS = 60;  // o servidor confere de novo (até 60 s + 2 s de tolerância)
const CONSULTA_MS = 2000;      // de quanto em quanto tempo a tela pergunta se o processamento terminou
// Segundos numa mesma etapa a partir dos quais a tela avisa que o servidor está lento. Normal: a transcrição leva
// ~5 s por resposta de 60 s e a avaliação da IA, ~5 a 15 s. O download do modelo tem a própria barra (%).
const LENTO_SEGUNDOS = { na_fila: 15, transcrevendo: 30, avaliando: 40 };

const plural = (n, singular, varias) => `${n} ${n === 1 ? singular : varias}`;

function tempoLegivel(segundos) {
    const horas = Math.floor(segundos / 3600);
    const minutos = Math.max(1, Math.round((segundos % 3600) / 60));
    return horas ? `${horas} h ${Math.floor((segundos % 3600) / 60)} min` : `${minutos} min`;
}

registrarPagina("speaking", (raiz) => {
    const telas = Object.fromEntries(
        ["inicio", "bateria", "retomar", "processando", "resultado"].map((nome) => [nome, raiz.querySelector(`[data-tela="${nome}"]`)]),
    );
    const em = (tela, nome) => telas[tela].querySelector(`[data-${nome}]`);
    const botaoComecar = em("inicio", "comecar");

    let ativa = true;           // false depois que a página sai da tela: nada mais deve acontecer
    let telaAtual = "inicio";
    let bateria = null;         // a bateria aberta (resposta da API)
    let microfone = null;       // MediaStream, aberto do início ao fim da bateria
    let gravacao = null;        // a gravação em andamento (speaking-gravador.js)
    let cancelarTimer = null;
    let pendente = null;        // { ordem, blob, nome }: a resposta gravada que ainda não chegou ao servidor
    let ordemAtual = null;      // a pergunta na tela
    let consulta = null;        // setTimeout da próxima consulta do andamento

    // --- Telas e mensagens ---

    function mostrarTela(nome) {
        telaAtual = nome;
        Object.entries(telas).forEach(([chave, tela]) => { tela.hidden = chave !== nome; });
        limparErro();
    }

    // Erros na tela aberta, e não no modal da base (mostrarErro): o botão "início" do modal levaria para fora
    // do Speaking no meio de uma bateria.
    function avisar(texto) {
        const erro = em(telaAtual, "erro");
        erro.textContent = texto;
        erro.hidden = false;
    }

    function limparErro() {
        Object.values(telas).forEach((tela) => {
            const erro = tela.querySelector("[data-erro]");
            erro.hidden = true;
            erro.textContent = "";
        });
    }

    function atualizarUrl(id) {
        const url = id ? `/speaking?bateria=${id}` : "/speaking";
        if (location.pathname + location.search !== url) history.replaceState(history.state, "", url);
    }

    function pararTudo() {
        clearTimeout(consulta);
        consulta = null;
        cancelarTimer?.();
        cancelarTimer = null;
        gravacao?.descartar();
        gravacao = null;
        fecharMicrofone(microfone);
        microfone = null;
    }

    // --- Início ---

    async function mostrarInicio() {
        pararTudo();
        bateria = null;
        pendente = null;
        atualizarUrl(null);
        mostrarTela("inicio");
        botaoComecar.disabled = true;
        carregarHistorico();
        try {
            const situacao = await api.situacaoLLM();
            if (!ativa) return;
            em("inicio", "aviso-ia").replaceChildren(criarAvisoIA(situacao.aviso));
            const cota = situacao.cotas.speaking;
            em("inicio", "cota").textContent = `${plural(cota.restantes, "desafio restante", "desafios restantes")} hoje`;
            if (!situacao.configurada) {
                avisar("As funções de IA não estão configuradas neste servidor: o Speaking precisa delas para avaliar a sua fala.");
            } else if (cota.restantes === 0) {
                avisar(`Você já fez os ${cota.limite} desafios de hoje. Novos desafios em ${tempoLegivel(cota.renova_em || 60)}.`);
            } else {
                botaoComecar.disabled = false;
            }
        } catch (erro) {
            if (ativa) avisar(erro.message);
        }
    }

    async function comecar() {
        botaoComecar.disabled = true;
        limparErro();
        const quantidade = Number(telas.inicio.querySelector('input[name="quantidade"]:checked').value);
        // Primeiro o microfone, depois a bateria: se a pessoa negar o microfone, nenhum desafio da cota é gasto.
        try {
            microfone = await abrirMicrofone();
        } catch (erro) {
            if (ativa) { avisar(erro.message); botaoComecar.disabled = false; }
            return;
        }
        if (!ativa) { pararTudo(); return; }
        try {
            bateria = await apiSpeaking.criar(quantidade);
        } catch (erro) {
            pararTudo();
            if (ativa) { avisar(erro.message); botaoComecar.disabled = erro.codigo === "limite_de_desafios"; }
            return;
        }
        if (!ativa) { pararTudo(); return; }
        atualizarUrl(bateria.id);
        seguir();
    }

    // --- Bateria aberta pela URL (recarregar a página) ---

    async function abrirBateria(id) {
        try {
            bateria = await apiSpeaking.obter(id);
        } catch (erro) {
            if (!ativa) return;
            await mostrarInicio();
            avisar(erro.status === 404 ? "Bateria não encontrada." : erro.message);
            return;
        }
        if (!ativa) return;
        if (bateria.estado === "em_andamento") mostrarRetomar();
        else mostrarSituacao();
    }

    function mostrarRetomar() {
        mostrarTela("retomar");
        em("retomar", "retomar-texto").textContent =
            `Você parou na pergunta ${bateria.proxima_ordem} de ${bateria.quantidade_perguntas}. ` +
            "Ao continuar, o navegador pode pedir de novo permissão para usar o microfone.";
    }

    async function retomar() {
        const botao = em("retomar", "retomar");
        botao.disabled = true;
        try {
            microfone = await abrirMicrofone();
        } catch (erro) {
            if (ativa) avisar(erro.message);
            return;
        } finally {
            botao.disabled = false;
        }
        if (!ativa) { pararTudo(); return; }
        seguir();
    }

    // --- Pergunta a pergunta ---

    function seguir() {
        if (!ativa) return;
        if (bateria.estado !== "em_andamento" || bateria.proxima_ordem === null) {
            finalizar();
            return;
        }
        preparar(bateria.proxima_ordem);
    }

    function mostrarFase(fase, situacao, { gravando = false } = {}) {
        em("bateria", "fase").textContent = fase;
        em("bateria", "situacao").textContent = situacao;
        telas.bateria.classList.toggle("gravando", gravando);
    }

    function mostrarTimer(segundos) {
        em("bateria", "timer").textContent = segundos === null ? "" : formatarTempo(segundos);
    }

    function preparar(ordem) {
        const resposta = bateria.respostas.find((item) => item.ordem === ordem);
        ordemAtual = ordem;
        mostrarTela("bateria");
        em("bateria", "progresso").textContent = bateria.one_minute_talk
            ? "One Minute Talk"
            : `Pergunta ${ordem} de ${bateria.quantidade_perguntas}`;
        em("bateria", "pergunta").textContent = resposta.pergunta.texto;
        ["terminar", "reenviar", "voltar"].forEach((nome) => { em("bateria", nome).hidden = true; });
        mostrarFase("Prepare-se", "Pense na sua resposta. A gravação começa sozinha.");
        cancelarTimer = contagemRegressiva(PREPARO_SEGUNDOS, mostrarTimer, () => comecarGravacao(ordem));
    }

    function comecarGravacao(ordem) {
        if (!ativa) return;
        try {
            gravacao = gravar(microfone);
        } catch (erro) {
            const faixas = microfone?.getAudioTracks().map((f) => `${f.label || "?"}: ${f.readyState}`).join(", ") || "nenhuma";
            console.error("Speaking: falha ao começar a gravação", erro, { faixas });
            avisar(`Não foi possível começar a gravação. Recarregue a página e tente de novo. ` +
                `(${erro?.name}: ${erro?.message} | microfone: ${faixas})`);
            em("bateria", "voltar").hidden = false;
            return;
        }
        mostrarFase("● Gravando", "Fale agora, em inglês. A gravação para sozinha no fim do tempo.", { gravando: true });
        em("bateria", "terminar").hidden = false;
        cancelarTimer = contagemRegressiva(RESPOSTA_SEGUNDOS, mostrarTimer, () => terminarResposta(ordem));
    }

    async function terminarResposta(ordem) {
        if (!gravacao) return;
        cancelarTimer?.();
        cancelarTimer = null;
        em("bateria", "terminar").hidden = true;
        const emAndamento = gravacao;
        gravacao = null;
        const { blob, nome } = await emAndamento.parar();
        if (!ativa) return;
        pendente = { ordem, blob, nome };
        await enviar();
    }

    async function enviar() {
        limparErro();
        em("bateria", "reenviar").hidden = true;
        mostrarTimer(null);
        mostrarFase("", "Enviando a resposta…");
        try {
            const atualizada = await apiSpeaking.enviarResposta(bateria.id, pendente.ordem, pendente.blob, pendente.nome);
            if (!ativa) return;
            pendente = null;
            bateria = atualizada;
            seguir();
        } catch (erro) {
            if (!ativa) return;
            mostrarFase("", "");
            if (erro.codigo === "resposta_ja_enviada" || erro.codigo === "fora_de_ordem") {
                // O servidor já tem esta resposta (ex.: o envio chegou, mas a resposta HTTP se perdeu): segue de onde ele está.
                pendente = null;
                await recarregarESeguir();
            } else if (erro.codigo === "bateria_encerrada") {
                pararTudo();
                avisar(`${erro.message} Comece uma nova bateria.`);
                em("bateria", "voltar").hidden = false;
            } else {
                // A gravação continua guardada aqui: dá para reenviar sem gravar de novo.
                avisar(erro.message);
                em("bateria", "reenviar").hidden = false;
                em("bateria", "voltar").hidden = false;
            }
        }
    }

    async function recarregarESeguir() {
        try {
            bateria = await apiSpeaking.obter(bateria.id);
            if (ativa) seguir();
        } catch (erro) {
            if (ativa) { avisar(erro.message); em("bateria", "voltar").hidden = false; }
        }
    }

    // --- Fim da bateria: processamento e resultado ---

    function finalizar() {
        pararTudo();  // a última resposta foi enviada: o microfone já pode ser liberado
        mostrarSituacao();
    }

    // Mostra a tela que corresponde ao estado da bateria (depois da última resposta, ou ao abri-la pela URL).
    function mostrarSituacao() {
        if (bateria.estado === "processando") {
            mostrarTela("processando");
            mostrarAndamento();
            consultarDepois();
        } else if (bateria.estado === "concluida" || bateria.estado === "erro") {
            mostrarResultado();
        } else {  // abandonada
            mostrarTela("processando");
            em("processando", "processando-titulo").textContent = "Bateria encerrada";
            em("processando", "processando-texto").textContent =
                "Esta bateria foi encerrada antes de terminar (uma nova foi começada). Comece outra quando quiser.";
        }
    }

    // Título e texto da etapa em que o servidor está (bateria.andamento) e, se ela passar do tempo normal, o aviso
    // de servidor lento. Sem andamento (ainda não começou ou acabou de terminar), mostra o texto geral.
    function mostrarAndamento() {
        const andamento = bateria.andamento;
        let titulo = "Processando as suas respostas…";
        let texto = "Estamos transcrevendo e avaliando a sua fala. O resultado aparece aqui sozinho.";
        if (andamento?.etapa === "na_fila") {
            titulo = "Na fila…";
            texto = "O processamento das suas respostas começa em instantes.";
        } else if (andamento?.etapa === "preparando_reconhecimento") {
            titulo = `Preparando o reconhecimento de voz… ${andamento.percentual ?? 0}%`;
            texto = "É a primeira vez neste servidor: baixando o modelo de fala (~40 MB). Isso só acontece uma vez.";
        } else if (andamento?.etapa === "transcrevendo") {
            titulo = andamento.total > 1
                ? `Transcrevendo a resposta ${andamento.atual} de ${andamento.total}…`
                : "Transcrevendo a sua resposta…";
            texto = "Transformando a sua fala em texto.";
        } else if (andamento?.etapa === "avaliando") {
            titulo = "Avaliando com a IA…";
            texto = "A transcrição terminou. As notas e os comentários aparecem em instantes.";
        }
        em("processando", "processando-titulo").textContent = titulo;
        em("processando", "processando-texto").textContent = texto;

        const lento = em("processando", "processando-lento");
        const limite = andamento ? LENTO_SEGUNDOS[andamento.etapa] : undefined;
        if (limite !== undefined && andamento.segundos_na_etapa >= limite) {
            lento.textContent =
                `O servidor está mais lento que o normal (${formatarTempo(andamento.segundos_total)} até agora). ` +
                "Ele continua processando: pode deixar esta tela aberta, ou sair e ver o resultado depois no histórico.";
            lento.hidden = false;
        } else {
            lento.hidden = true;
        }
    }

    // Consulta o andamento até a bateria sair de "processando". Se o servidor reiniciou no meio, a própria consulta
    // a passa para "erro" (recuperação do S5): a tela nunca espera para sempre.
    function consultarDepois() {
        clearTimeout(consulta);
        consulta = setTimeout(async () => {
            consulta = null;
            try {
                bateria = await apiSpeaking.obter(bateria.id);
            } catch (erro) {
                if (!ativa) return;
                avisar(`${erro.message} Tentando de novo…`);
                consultarDepois();
                return;
            }
            if (!ativa) return;
            if (bateria.estado === "processando") {
                limparErro();
                mostrarAndamento();
                consultarDepois();
            } else {
                em("processando", "processando-lento").hidden = true;
                mostrarSituacao();
            }
        }, CONSULTA_MS);
    }

    function criar(tag, classe, texto) {
        const elemento = document.createElement(tag);
        if (classe) elemento.className = classe;
        if (texto !== undefined) elemento.textContent = texto;
        return elemento;
    }

    function mostrarResultado() {
        mostrarTela("resultado");
        em("resultado", "resultado-tipo").textContent = tipoDaBateria(bateria);
        const media = mediaDasNotas(bateria.respostas);
        const notaMedia = em("resultado", "nota-media");
        notaMedia.replaceChildren();
        if (media !== null) {
            notaMedia.append(criar("span", "speaking-nota-valor", formatarNumero(media)), criar("span", "speaking-nota-de", "/10"));
        }

        const falha = em("resultado", "falha");
        falha.hidden = bateria.estado !== "erro";
        em("resultado", "falha-texto").textContent = bateria.estado === "erro" ? mensagemDoErro(bateria.erro) : "";
        const tentar = em("resultado", "tentar-de-novo");
        tentar.hidden = !bateria.pode_reprocessar;
        tentar.disabled = false;

        em("resultado", "resumo").textContent = bateria.resumo || "";
        em("resultado", "cartoes").replaceChildren(...bateria.respostas.map(cartaoDaResposta));
    }

    function cartaoDaResposta(resposta) {
        const cartao = criar("article", "speaking-cartao");
        const topo = criar("header", "speaking-cartao-topo");
        const pergunta = criar("p", "speaking-cartao-pergunta", resposta.pergunta.texto);
        pergunta.lang = "en";
        topo.append(criar("span", "speaking-cartao-ordem", `Pergunta ${resposta.ordem}`), pergunta);
        if (resposta.nota_geral !== null) {
            topo.append(criar("span", "speaking-cartao-nota", `${formatarNumero(resposta.nota_geral)}/10`));
        }
        cartao.append(topo);

        if (resposta.avaliacao) {
            const criterios = criar("div", "speaking-criterios");
            for (const [chave, nome] of CRITERIOS) {
                const item = resposta.avaliacao[chave];
                const bloco = criar("div", "speaking-criterio");
                bloco.append(
                    criar("span", "speaking-criterio-nome", nome),
                    criar("span", "speaking-criterio-nota", `${item.nota}/10`),
                    criar("p", "speaking-criterio-comentario", item.comentario),
                );
                criterios.append(bloco);
            }
            cartao.append(criterios);
        }

        if (resposta.transcricao !== null) {
            const transcricao = criar("div", "speaking-transcricao");
            const texto = criar("p", "speaking-transcricao-texto", resposta.transcricao || "(nenhuma fala reconhecida)");
            texto.lang = "en";
            transcricao.append(
                criar("span", "speaking-transcricao-rotulo", "O que você disse (transcrição automática, sem pontuação)"),
                texto,
            );
            cartao.append(transcricao);
        }

        const etiquetas = etiquetasDasMetricas(resposta.metricas);
        if (etiquetas.length) {
            const lista = criar("ul", "speaking-metricas");
            lista.append(...etiquetas.map((etiqueta) => criar("li", "speaking-metrica", etiqueta)));
            cartao.append(lista);
        }
        return cartao;
    }

    async function tentarDeNovo() {
        const botao = em("resultado", "tentar-de-novo");
        botao.disabled = true;
        try {
            bateria = await apiSpeaking.reprocessar(bateria.id);
        } catch (erro) {
            if (!ativa) return;
            botao.disabled = false;
            avisar(erro.message);
            return;
        }
        if (ativa) mostrarSituacao();
    }

    // --- Histórico (tela inicial) ---

    async function carregarHistorico() {
        const lugar = em("inicio", "historico");
        let baterias;
        try {
            baterias = await apiSpeaking.listar();
        } catch {
            if (ativa) lugar.replaceChildren(criar("p", "speaking-dica", "Não foi possível carregar as suas baterias."));
            return;
        }
        if (!ativa) return;
        if (!baterias.length) {
            lugar.replaceChildren(criarEstadoVazio({
                titulo: "Você ainda não fez nenhuma bateria",
                texto: "Escolha uma quantidade de perguntas acima e clique em Começar bateria. O resultado fica guardado aqui.",
            }));
            return;
        }
        const lista = criar("ul", "speaking-lista");
        for (const item of baterias) {
            const linha = criar("li");
            const botao = criar("button", "speaking-item");
            botao.type = "button";
            const nota = item.nota_geral === null ? "–" : `${formatarNumero(item.nota_geral)}/10`;
            botao.append(
                criar("span", "speaking-item-data", dataCurta(item.criada_em)),
                criar("span", "speaking-item-tipo", tipoDaBateria(item)),
                criar("span", `speaking-item-estado estado-${item.estado}`, NOMES_DOS_ESTADOS[item.estado] || item.estado),
                criar("span", "speaking-item-nota", nota),
            );
            botao.addEventListener("click", () => {
                atualizarUrl(item.id);
                abrirBateria(item.id);
            });
            linha.append(botao);
            lista.append(linha);
        }
        lugar.replaceChildren(lista);
    }

    // --- Eventos ---

    botaoComecar.addEventListener("click", comecar);
    em("retomar", "retomar").addEventListener("click", retomar);
    em("bateria", "terminar").addEventListener("click", () => terminarResposta(ordemAtual));
    em("bateria", "reenviar").addEventListener("click", enviar);
    em("resultado", "tentar-de-novo").addEventListener("click", tentarDeNovo);
    raiz.querySelectorAll("[data-voltar]").forEach((botao) => botao.addEventListener("click", mostrarInicio));

    const id = new URLSearchParams(location.search).get("bateria");
    if (id && /^\d+$/.test(id)) abrirBateria(id);
    else mostrarInicio();

    // Limpeza ao sair da página: timers, gravação e microfone (a luz de "gravando" do navegador apaga).
    return () => {
        ativa = false;
        pararTudo();
    };
});
