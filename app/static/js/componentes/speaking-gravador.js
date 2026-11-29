// Gravador do Speaking (Membro 2, S7): microfone + MediaRecorder, sem o reconhecimento de voz do navegador.
// (O componentes/gravador.js da base exige o reconhecimento de voz, que só existe no Chrome/Edge; aqui a transcrição
// é no servidor, com o Vosk, então o Firefox também funciona.)
//
//   const microfone = await abrirMicrofone();   // pede a permissão: chame a partir de um clique
//   const gravacao = gravar(microfone);         // começa a gravar na hora (sem novo clique)
//   const { blob, nome } = await gravacao.parar();
//   fecharMicrofone(microfone);                 // apaga a luz de "gravando" do navegador

// Formatos com Opus, na ordem de preferência: Chrome/Edge gravam webm, Firefox grava ogg. O servidor converte os dois.
const FORMATOS = [
    ["audio/webm;codecs=opus", "webm"],
    ["audio/ogg;codecs=opus", "ogg"],
    ["audio/webm", "webm"],
    ["audio/ogg", "ogg"],
];

export class MicrofoneIndisponivel extends Error {}

export async function abrirMicrofone() {
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
        throw new MicrofoneIndisponivel("Este navegador não grava áudio. Use uma versão recente do Chrome, Edge ou Firefox.");
    }
    try {
        return await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (erro) {
        if (erro.name === "NotFoundError" || erro.name === "OverconstrainedError") {
            throw new MicrofoneIndisponivel("Nenhum microfone encontrado. Conecte um microfone e tente de novo.");
        }
        if (erro.name === "NotReadableError") {
            throw new MicrofoneIndisponivel("O microfone está sendo usado por outro programa. Feche-o e tente de novo.");
        }
        throw new MicrofoneIndisponivel(
            "Permita o uso do microfone no navegador (ícone de cadeado ou de câmera na barra de endereço) e tente de novo.",
        );
    }
}

export function fecharMicrofone(microfone) {
    microfone?.getTracks().forEach((faixa) => faixa.stop());
}

function formatoSuportado() {
    return FORMATOS.find(([tipo]) => MediaRecorder.isTypeSupported?.(tipo)) || ["", "webm"];
}

// Começa a gravar na hora. parar() devolve { blob, nome } com o tipo que o navegador realmente usou.
export function gravar(microfone) {
    const [tipo, extensaoPadrao] = formatoSuportado();
    const recorder = new MediaRecorder(microfone, tipo ? { mimeType: tipo } : undefined);
    const partes = [];
    recorder.ondataavailable = (evento) => { if (evento.data.size) partes.push(evento.data); };
    recorder.start();

    let parada = null;
    return {
        parar() {
            parada ??= new Promise((resolver) => {
                recorder.onstop = () => {
                    const mime = recorder.mimeType || tipo || "audio/webm";
                    const extensao = mime.includes("ogg") ? "ogg" : mime.includes("webm") ? "webm" : extensaoPadrao;
                    resolver({ blob: new Blob(partes, { type: mime }), nome: `resposta.${extensao}` });
                };
                if (recorder.state === "inactive") recorder.onstop();
                else recorder.stop();
            });
            return parada;
        },
        // Para sem entregar nada (ao sair da página no meio da gravação).
        descartar() {
            recorder.onstop = null;
            if (recorder.state !== "inactive") recorder.stop();
        },
    };
}
