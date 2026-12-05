// Lógica pura da interface (sem DOM).
export const TETO_TOKENS = 4096;
export const MODELO_PADRAO = "anthropic/claude-sonnet-5.5";

const tem = (o, k) => o != null && Object.prototype.hasOwnProperty.call(o, k);

export function valorAtual(cfg, chave) {
  const [id, campo] = String(chave).split(".");
  if (!campo && tem(cfg.duvidas, id)) return cfg.duvidas[id].valor;
  if (!tem(cfg.parametros, id)) return undefined;
  const { dist, valores } = cfg.parametros[id];
  if (campo) return tem(valores, campo) ? valores[campo] : undefined;
  if (dist === "fixo") return valores.valor;
  if (dist === "bern") return valores.p;
  return valores;
}

export function fundirAjustes(atuais, novos) {
  const mapa = new Map(atuais.map((a) => [a.chave, a.valor]));
  for (const n of novos) mapa.set(n.chave, n.valor);
  return [...mapa].map(([chave, valor]) => ({ chave, valor }));
}

export const paraSets = (ajustes) =>
  ajustes.map((a) => `${a.chave}=${JSON.stringify(a.valor)}`);

export function chance(p) {
  if (p == null) return "sem dado";
  if (p < 0.01) return "menos de 1 em 100";
  if (p > 0.99) return "mais de 99 em 100";
  return `${Math.round(p * 100)} em 100`;
}

export const reais = (x) =>
  x == null ? "–" : x.toLocaleString("pt-BR", { style: "currency", currency: "BRL", maximumFractionDigits: 0 });

export const FONTES = {
  tele: "telemedicina", at: "assistência técnica pericial", viab: "análise de viabilidade pericial",
  dev: "programação e IA", pericia: "perícias", prod: "produto por assinatura", prep: "preparatório por assinatura",
};
export const CREDITOS = {
  ponte_outro_cartao: "pagar com outro cartão (ponte)", rotativo: "rotativo do cartão",
  atraso_fatura: "atrasar a fatura", pessoal: "empréstimo pessoal",
  composicao_dividas: "composição de dívidas", giro_pj: "capital de giro da empresa",
  desconto_recebiveis_pj: "antecipação de recebíveis",
};

export function acoes(campos, mixes) {
  const partes = Object.entries(mixes.fracoes[campos.mix] || {})
    .map(([f, v]) => `${FONTES[f] || f} (${Math.round(v * 100)}%)`);
  const saida = [partes.length
    ? `Dedique o tempo de projeto a: ${partes.join(", ")}.`
    : "Não abra nenhuma fonte nova de renda."];
  const extras = campos.plantoes_extras_mes;
  saida.push(extras
    ? `Faça ${extras} plantão${extras > 1 ? "ões" : ""} extra por mês.`.replace("plantãoões", "plantões")
    : "Não faça plantão extra.");
  saida.push(campos.marketing_total
    ? `Invista ${reais(campos.marketing_total)} em divulgação, no total.`
    : "Não gaste com divulgação.");
  if (campos.corte_cartao_mes) saida.push(`Corte ${reais(campos.corte_cartao_mes)} por mês no cartão.`);
  if (campos.outro_telemedicina) saida.push("A outra pessoa também faz telemedicina.");
  saida.push(`Se faltar dinheiro no vencimento: ${CREDITOS[campos.credito_dia25] || campos.credito_dia25}.`);
  return saida;
}

const FERRAMENTA = {
  type: "function",
  function: {
    name: "propor_mudancas",
    description: "Propõe mudanças nos parâmetros. Nada é aplicado sem o clique do usuário.",
    parameters: {
      type: "object",
      properties: {
        motivo: { type: "string" },
        mudancas: {
          type: "array",
          items: {
            type: "object",
            properties: {
              chave: { type: "string", description: "id, id.campo ou nome de dúvida" },
              valor: { description: "novo valor (número, texto, booleano ou objeto)" },
            },
            required: ["chave", "valor"],
          },
        },
      },
      required: ["mudancas"],
    },
  },
};

export function montarRequisicao(modelo, mensagens, maxTokens) {
  return {
    model: modelo,
    messages: mensagens,
    max_tokens: Math.max(1, Math.min(Number(maxTokens) || 2048, TETO_TOKENS)),
    provider: { data_collection: "deny" },
    usage: { include: true },
    tools: [FERRAMENTA],
  };
}

export function lerResposta(json) {
  const msg = json?.choices?.[0]?.message || {};
  let texto = typeof msg.content === "string" ? msg.content : "";
  const mudancas = [];
  let motivo = "";
  for (const call of msg.tool_calls || []) {
    if (call.function?.name !== "propor_mudancas") continue;
    try {
      const a = JSON.parse(call.function.arguments);
      motivo = String(a.motivo || "");
      for (const m of a.mudancas) {
        if (typeof m.chave === "string" && m.valor !== undefined) mudancas.push({ chave: m.chave, valor: m.valor });
      }
    } catch {
      texto += "\n[O modelo enviou uma proposta inválida; peça de novo.]";
    }
  }
  return { texto, motivo, mudancas, uso: json?.usage || null };
}
