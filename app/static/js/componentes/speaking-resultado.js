// Textos do resultado do Speaking (Membro 2, S8): funções PURAS (dados da API → textos da tela), sem DOM.
// Por não tocarem na página, são testadas sem navegador: tests/speaking/test_speaking_resultado_js.py (Deno).

export const CRITERIOS = [
    ["fluencia", "Fluência"],
    ["clareza", "Clareza"],
    ["conteudo", "Conteúdo"],
];

export const NOMES_DOS_ESTADOS = {
    em_andamento: "em andamento",
    processando: "processando",
    concluida: "concluída",
    erro: "com erro",
    abandonada: "abandonada",
};

// SessaoSpeaking.erro → mensagem para a pessoa (códigos documentados no README_MEMBRO2.md).
const MENSAGENS_DE_ERRO = {
    transcricao_indisponivel: "Não foi possível transcrever as suas respostas agora (o reconhecimento de voz está indisponível). As gravações foram guardadas.",
    audio_indisponivel: "As gravações desta bateria não foram encontradas no servidor. Comece uma nova bateria.",
    erro_interno: "Houve um erro inesperado ao processar esta bateria. O que já foi feito está salvo.",
    processamento_interrompido: "O processamento foi interrompido (o servidor pode ter reiniciado). O que já foi feito está salvo.",
    llm_indisponivel: "O serviço de IA está indisponível agora. As suas respostas e transcrições foram salvas.",
    llm_tempo_esgotado: "A avaliação demorou demais. As suas respostas e transcrições foram salvas.",
    llm_resposta_invalida: "A IA devolveu uma avaliação fora do formato esperado. As suas respostas e transcrições foram salvas.",
    llm_nao_configurada: "As funções de IA não estão configuradas neste servidor. As suas respostas e transcrições foram salvas.",
};

export function mensagemDoErro(codigo) {
    return MENSAGENS_DE_ERRO[codigo] || "Houve um problema ao processar esta bateria.";
}

// 1234.5 → "1.234,5"; inteiros sem casa decimal ("2", e não "2,0").
export function formatarNumero(valor, casas = 1) {
    return Number(valor).toLocaleString("pt-BR", { maximumFractionDigits: casas });
}

const plural = (n, singular, varias) => `${formatarNumero(n, 0)} ${n === 1 ? singular : varias}`;

// Métricas de uma resposta (speaking_metricas.calcular) → etiquetas curtas para a tela.
export function etiquetasDasMetricas(metricas) {
    if (!metricas) return [];
    if (!metricas.palavras) return ["Nenhuma fala detectada"];
    const pausas = metricas.pausas
        ? `${plural(metricas.pausas, "pausa longa", "pausas longas")} (maior: ${formatarNumero(metricas.maior_pausa)} s)`
        : "Nenhuma pausa longa";
    return [
        `${formatarNumero(metricas.duracao)} s de fala`,
        `${formatarNumero(metricas.palavras_por_minuto, 0)} palavras/min`,
        pausas,
        `Começou após ${formatarNumero(metricas.inicio_fala)} s`,
        `Usou ${formatarNumero(metricas.percentual_tempo, 0)}% do minuto`,
    ];
}

// Média das notas gerais das respostas avaliadas (null se nenhuma foi avaliada), com 1 casa.
export function mediaDasNotas(respostas) {
    const notas = respostas.map((resposta) => resposta.nota_geral).filter((nota) => nota !== null && nota !== undefined);
    if (!notas.length) return null;
    return Math.round((notas.reduce((soma, nota) => soma + nota, 0) / notas.length) * 10) / 10;
}

export function tipoDaBateria(bateria) {
    return bateria.one_minute_talk ? "One Minute Talk" : plural(bateria.quantidade_perguntas, "pergunta", "perguntas");
}

// "2026-11-28T18:17:40.421024" → "28/11 18:17" (o servidor já manda no horário de Brasília).
export function dataCurta(dataIso) {
    return `${dataIso.slice(8, 10)}/${dataIso.slice(5, 7)} ${dataIso.slice(11, 16)}`;
}
