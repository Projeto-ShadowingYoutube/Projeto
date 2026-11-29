// Cliente da API do Speaking (Membro 2). Usa requisitarJSON/enviarJSON da base (nucleo/api.js, que não é alterado):
// eles já tratam a sessão vencida (vão ao login) e o formato de erro (erro.message, erro.codigo).
import { enviarJSON, requisitarJSON } from "./api.js";

const BASE = "/api/speaking/sessions";

export const apiSpeaking = {
    criar: (quantidade) => enviarJSON(BASE, "POST", { quantidade }),
    listar: () => requisitarJSON(BASE),
    obter: (id) => requisitarJSON(`${BASE}/${id}`),
    // Multipart: o navegador monta o corpo e o Content-Type (com o boundary). Não defina o Content-Type à mão.
    enviarResposta: (id, ordem, blob, nome) => {
        const formulario = new FormData();
        formulario.append("gravacao", blob, nome);
        return requisitarJSON(`${BASE}/${id}/answers/${ordem}`, { method: "POST", body: formulario });
    },
    reprocessar: (id) => enviarJSON(`${BASE}/${id}/reprocessar`, "POST"),
};
