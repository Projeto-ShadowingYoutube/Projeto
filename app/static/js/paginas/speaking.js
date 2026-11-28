// Página do Speaking Challenge / One Minute Talk (templates/paginas/speaking.html), Membro 2. Telas na mesma página:
//   início (quantidade, aviso de IA, cota) → bateria (preparo 15 s → gravação automática até 60 s → envio, pergunta a
//   pergunta) → processando (S8: consulta o andamento e mostra o resultado).
//   retomar: a página foi recarregada no meio da bateria (o microfone só pode ser pedido a partir de um clique).
// A bateria aberta fica na URL (/speaking?bateria=7): recarregar volta a ela.
// Conteúdo do servidor (perguntas, mensagens) entra só com textContent, nunca innerHTML.
import { criarAvisoIA } from "../componentes/aviso-ia.js";
import { abrirMicrofone, fecharMicrofone, gravar } from "../componentes/speaking-gravador.js";
import { api } from "../nucleo/api.js";
import { apiSpeaking } from "../nucleo/api-speaking.js";
import { contagemRegressiva, formatarTempo } from "../nucleo/interface.js";
import { registrarPagina } from "../nucleo/paginas.js";

const PREPARO_SEGUNDOS = 15;
const RESPOSTA_SEGUNDOS = 60;  // o servidor confere de novo (até 60 s + 2 s de tolerância)

const plural = (n, singular, varias) => `${n} ${n === 1 ? singular : varias}`;

function tempoLegivel(segundos) {
    const horas = Math.floor(segundos / 3600);
    const minutos = Math.max(1, Math.round((segundos % 3600) / 60));
    return horas ? `${horas} h ${Math.floor((segundos % 3600) / 60)} min` : `${minutos} min`;
}

registrarPagina("speaking", (raiz) => {
    const telas = Object.fromEntries(
        ["inicio", "bateria", "retomar", "processando"].map((nome) => [nome, raiz.querySelector(`[data-tela="${nome}"]`)]),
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
        else mostrarProcessando();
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
        } catch {
            avisar("Não foi possível começar a gravação. Recarregue a página e tente de novo.");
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

    // --- Fim da bateria ---

    function finalizar() {
        pararTudo();  // a última resposta foi enviada: o microfone já pode ser liberado
        mostrarProcessando();
    }

    // S8 completa: consulta o andamento e mostra o resultado (ou o erro, com "Tentar de novo").
    function mostrarProcessando() {
        mostrarTela("processando");
        const textos = {
            processando: "Estamos transcrevendo e avaliando a sua fala. Isso leva alguns segundos por resposta.",
            concluida: "Bateria concluída.",
            erro: "Houve um problema ao processar esta bateria.",
            abandonada: "Esta bateria foi encerrada antes de terminar.",
        };
        em("processando", "processando-texto").textContent = textos[bateria.estado] || "";
    }

    // --- Eventos ---

    botaoComecar.addEventListener("click", comecar);
    em("retomar", "retomar").addEventListener("click", retomar);
    em("bateria", "terminar").addEventListener("click", () => terminarResposta(ordemAtual));
    em("bateria", "reenviar").addEventListener("click", enviar);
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
