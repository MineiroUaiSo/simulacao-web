// Lógica pura da interface (sem DOM).
export const TETO_TOKENS = 4096;
export const MODELO_PADRAO = "anthropic/claude-sonnet-5.5";
// margem de 95% de uma proporção estimada com N sorteios; p = 0,5 é o pior caso
export function conselhoN(n, p = 0.5) {
  if (n === null) return "Automático: 1.000 no modo rápido; no completo, o simulador para sozinho (até 20.000).";
  if (!Number.isInteger(n) || n < 200 || n > 100000) return "Use um número inteiro entre 200 e 100000, ou deixe vazio.";
  const margem = (1.96 * Math.sqrt((p * (1 - p)) / n) * 100).toFixed(1).replace(".", ",");
  const veredito = n < 2000 ? "Pouco: serve só para explorar"
    : n < 8000 ? "Bom para comparar cenários"
    : n <= 20000 ? "Recomendado para decidir"
    : "Não compensa: suas estimativas pesam muito mais que o sorteio, e o tempo cresce com N";
  return `${veredito}. Margem do sorteio: cerca de ±${margem} pontos.`;
}

export const EXECUCAO_PADRAO = {
  horizonte: 12, semente: 1, n: null, rapido: true, qualidade: "rapida",
};
export const TIPOS = { renda: "Renda", despesa: "Despesa", divida: "Dívida", imprevisto: "Imprevisto" };
export const EMBUTIDOS = [
  "plantao_base", "tele", "at", "viab", "dev", "pericia", "prod", "prep",
  "extra", "aluguel", "parcela_familiar", "contas", "gasolina", "cartao",
  "saude", "pagador", "gasto_inesperado", "entrada_inesperada",
];
const CONFIG_PRECISAO_REFORCADA = {
  n_triagem: 5000, n_min: 5000, n_max: 50000, n_ese: 5000,
  n_credito: 10000, alvo_prova: 50000,
};
const FAIXAS = {
  min: [0, 1e9], moda: [0, 1e9], max: [0, 1e9], prob: [0, 1], inicio: [1, 600],
  duracao: [0, 600], rampa: [0, 120], horas: [0, 120], juros: [0, 1],
};
const INTEIROS = ["inicio", "duracao", "rampa"];
const PADRAO_ITEM = { ativo: true, prob: 1, inicio: 1, duracao: 0, rampa: 0, horas: 0, juros: 0, meta: false };
const CAMPOS_ITEM = ["id", "tipo", "nome", "ativo", "meta", ...Object.keys(FAIXAS)];

const tem = (o, k) => o != null && Object.prototype.hasOwnProperty.call(o, k);
const numero = (v) => typeof v === "number" && Number.isFinite(v);
const exigir = (c, m) => { if (!c) throw new Error(m); };
const copia = (x) => structuredClone(x);

export function validarItem(b) {
  exigir(b && typeof b === "object", "Item inválido.");
  const estranhos = Object.keys(b).filter((k) => !CAMPOS_ITEM.includes(k));
  exigir(!estranhos.length, `Campo desconhecido no item: ${estranhos.join(", ")}.`);
  exigir(typeof b.nome === "string" && b.nome.trim() && b.nome.length <= 60, "Dê um nome de até 60 letras.");
  exigir(tem(TIPOS, b.tipo), `Tipo inválido: ${b.tipo}.`);
  exigir(typeof b.id === "string" && /^[a-z0-9_-]{1,40}$/.test(b.id), "Identificador inválido.");
  exigir(typeof b.ativo === "boolean" && typeof b.meta === "boolean", `${b.nome}: sim/não inválido.`);
  for (const [campo, [menor, maior]] of Object.entries(FAIXAS)) {
    exigir(numero(b[campo]) && b[campo] >= menor && b[campo] <= maior, `${b.nome}: ${campo} deve ficar entre ${menor} e ${maior}.`);
    exigir(!INTEIROS.includes(campo) || Number.isInteger(b[campo]), `${b.nome}: ${campo} deve ser inteiro.`);
  }
  exigir(b.min <= b.moda && b.moda <= b.max, `${b.nome}: use mínimo ≤ provável ≤ máximo.`);
  exigir(b.tipo !== "divida" || b.duracao >= 1, `${b.nome}: informe o número de parcelas da dívida.`);
  return b;
}

const novoId = () => `u${globalThis.crypto.randomUUID().slice(0, 12)}`;

// Segue "a.b.c" só por propriedades próprias; devolve [pai, última chave].
function localizar(raiz, partes, chave) {
  let pai = raiz;
  for (const p of partes.slice(0, -1)) {
    exigir(tem(pai, p) && pai[p] && typeof pai[p] === "object", `Chave desconhecida: ${chave}.`);
    pai = pai[p];
  }
  exigir(tem(pai, partes.at(-1)), `Chave desconhecida: ${chave}.`);
  return [pai, partes.at(-1)];
}

function mesmoFormato(novo, atual) {
  if (atual === null) return novo === null || numero(novo);
  if (typeof atual === "number") return numero(novo);
  if (typeof atual !== "object") return typeof novo === typeof atual && String(novo).length <= 200;
  if (Array.isArray(atual)) {
    return Array.isArray(novo) && novo.length <= 200 &&
      (!atual.length || novo.every((v) => mesmoFormato(v, atual[0])));
  }
  return novo && typeof novo === "object" && !Array.isArray(novo) &&
    Object.keys(novo).length === Object.keys(atual).length &&
    Object.keys(atual).every((k) => tem(novo, k) && mesmoFormato(novo[k], atual[k]));
}

function conferirDistribuicao(id, { dist, valores: v }) {
  const ordem = {
    tri: ["min", "moda", "max"], pert: ["min", "moda", "max"], ln_trunc: ["min", "moda", "max"],
    normal_trunc: ["min", "mediana", "max"], ln_quantis: ["p10", "p50", "p90"], uniforme: ["min", "max"],
  }[dist] || [];
  for (let i = 1; i < ordem.length; i++) exigir(v[ordem[i - 1]] <= v[ordem[i]], `${id}: use ${ordem.join(" ≤ ")}.`);
  if (dist === "bern") exigir(v.p >= 0 && v.p <= 1, `${id}: a chance vai de 0 a 1.`);
  if (dist === "ln_quantis") exigir(v.p10 > 0, `${id}: p10 deve ser maior que zero.`);
  if (dist === "ln_trunc") exigir(v.moda > 0, `${id}: o provável deve ser maior que zero.`);
}

// "param:" e "duvida:" desambiguam identidades existentes nos dois grupos.
export function resolver(cfg, chave) {
  const texto = String(chave);
  const forcaParametro = texto.startsWith("param:");
  const forcaDuvida = texto.startsWith("duvida:");
  const [id, ...resto] = texto.replace(/^(param|duvida):/, "").split(".");
  if (forcaDuvida || (!forcaParametro && tem(cfg.duvidas, id))) {
    exigir(tem(cfg.duvidas, id), `Dúvida desconhecida: ${chave}.`);
    const [pai, k] = localizar(cfg.duvidas[id], ["valor", ...resto], chave);
    return { pai, k, id, duvida: resto.length ? null : cfg.duvidas[id] };
  }
  exigir(tem(cfg.parametros, id), `Chave desconhecida: ${chave}.`);
  const spec = cfg.parametros[id];
  const curto = { fixo: "valor", bern: "p" }[spec.dist];
  const partes = resto.length ? resto : curto ? [curto] : null;
  exigir(partes, `${chave}: indique o campo (${Object.keys(spec.valores).join(", ")}).`);
  const [pai, k] = localizar(spec.valores, partes, chave);
  return { pai, k, id, spec };
}

function definir(cfg, chave, valor, tocados) {
  const alvo = resolver(cfg, chave);
  const antes = alvo.pai[alvo.k];
  exigir(mesmoFormato(valor, antes), `${chave}: valor de formato inválido.`);
  if (alvo.duvida && typeof antes === "string") {
    const aceitos = [antes, alvo.duvida.valor_padrao, ...(alvo.duvida.alternativas || [])];
    exigir(aceitos.includes(valor), `${chave}: aceitos ${aceitos.filter(Boolean).join(", ")}.`);
  }
  alvo.pai[alvo.k] = copia(valor);
  if (alvo.spec) tocados.set(alvo.id, alvo.spec);
  return antes;
}

const ver = (v) => (typeof v === "boolean" ? (v ? "sim" : "não") : JSON.stringify(v));

export function resumoItem(b) {
  return `${TIPOS[b.tipo]} "${b.nome}": ${b.min} / ${b.moda} / ${b.max}, chance ${Math.round(b.prob * 100)}%, ` +
    `mês ${b.inicio}, duração ${b.duracao || "até o fim"}, rampa ${b.rampa}, ${b.horas} h/sem` +
    `${b.tipo === "divida" ? `, juros ${(b.juros * 100).toFixed(2)}% ao mês` : ""}` +
    `${b.tipo === "renda" ? `, ${b.meta ? "conta" : "não conta"} na meta` : ""}${b.ativo ? "" : " (desligado)"}`;
}

const OPERACOES = {
  adicionar(s, { item }) {
    exigir(s.cfg.blocos.length < 100, "Limite de 100 itens.");
    const novo = validarItem({ ...PADRAO_ITEM, ...item, id: novoId() });
    s.cfg.blocos.push(novo);
    s.linhas.push({ rotulo: "Novo item", chave: novo.id, antes: "(não existia)", depois: resumoItem(novo) });
  },
  editar(s, { id, campos }) {
    const i = s.cfg.blocos.findIndex((b) => b.id === id);
    exigir(i >= 0, `Item não encontrado: ${id}.`);
    const velho = s.cfg.blocos[i];
    const novo = validarItem({ ...velho, ...campos, id });
    s.cfg.blocos[i] = novo;
    s.linhas.push({ rotulo: velho.nome, antes: resumoItem(velho), depois: resumoItem(novo) });
  },
  duplicar(s, { id }) {
    const b = s.cfg.blocos.find((x) => x.id === id);
    exigir(b, `Item não encontrado: ${id}.`);
    const { id: _, ...resto } = b;
    OPERACOES.adicionar(s, { item: { ...resto, nome: `${b.nome} (cópia)`.slice(0, 60) } });
  },
  remover(s, { id }) {
    const b = s.cfg.blocos.find((x) => x.id === id);
    exigir(b, `Só itens criados por você podem ser apagados (${id}). Os do plano podem ser desligados.`);
    s.cfg.blocos = s.cfg.blocos.filter((x) => x.id !== id);
    s.linhas.push({ rotulo: b.nome, antes: resumoItem(b), depois: "(apagado)" });
  },
  ativar(s, { id, ativo }) {
    exigir(typeof ativo === "boolean", "Informe ligado ou desligado.");
    if (s.cfg.blocos.some((b) => b.id === id)) return OPERACOES.editar(s, { id, campos: { ativo } });
    exigir(EMBUTIDOS.includes(id), `Item não encontrado: ${id}.`);
    const antes = !s.cfg.desligados.includes(id);
    s.cfg.desligados = s.cfg.desligados.filter((x) => x !== id);
    if (!ativo) s.cfg.desligados.push(id);
    s.linhas.push({ rotulo: id, embutido: id, antes: antes ? "ligado" : "desligado", depois: ativo ? "ligado" : "desligado" });
  },
  parametro(s, { chave, valor }) {
    const antes = definir(s.cfg, chave, valor, s.tocados);
    s.linhas.push({ rotulo: chave, chave, antes: ver(antes), depois: ver(valor) });
  },
  execucao(s, { campos }) {
    const regras = {
      horizonte: (v) => Number.isInteger(v) && v >= 3 && v <= 120,
      semente: (v) => Number.isInteger(v) && v >= 0 && v <= 1e9,
      n: (v) => v === null || (Number.isInteger(v) && v >= 200 && v <= 100000),
      rapido: (v) => typeof v === "boolean",
      qualidade: (v) => ["rapida", "padrao", "reforcada"].includes(v),
    };
    for (const [k, v] of Object.entries(campos || {})) {
      exigir(tem(regras, k) && regras[k](v), `Opção de simulação inválida: ${k} = ${ver(v)}.`);
      s.linhas.push({ rotulo: `simulação: ${k}`, antes: ver(s.execucao[k]), depois: ver(v) });
      s.execucao[k] = v;
    }
    if (tem(campos, "qualidade")) {
      s.execucao.rapido = campos.qualidade === "rapida";
    } else if (tem(campos, "rapido")) {
      s.execucao.qualidade = campos.rapido ? "rapida" : "padrao";
    }
  },
  simular(s) { s.simular = true; },
};

// Tudo ou nada; nunca altera os objetos recebidos.
export function aplicarOps(cfg, execucao, ops) {
  const s = { cfg: copia(cfg), execucao: { ...execucao }, linhas: [], simular: false, tocados: new Map() };
  s.cfg.blocos ||= [];
  s.cfg.desligados ||= [];
  for (const o of ops) {
    exigir(tem(OPERACOES, o?.op), `Operação desconhecida: ${o?.op}.`);
    OPERACOES[o.op](s, o);
  }
  for (const [id, spec] of s.tocados) conferirDistribuicao(id, spec);
  return s;
}

export function listar(cfg, execucao) {
  return [
    "## Itens criados pelo usuário (id: descrição)",
    ...(cfg.blocos || []).map((b) => `${b.id}: ${resumoItem(b)}`),
    "## Itens do plano (id: situação)",
    ...EMBUTIDOS.map((id) => `${id}: ${(cfg.desligados || []).includes(id) ? "desligado" : "ligado"}`),
    "## Parâmetros",
    ...Object.entries(cfg.parametros).map(([k, v]) => `param:${k} (${v.dist}): ${JSON.stringify(v.valores)}`),
    "## Dúvidas",
    ...Object.entries(cfg.duvidas).map(([k, v]) => `duvida:${k}: ${JSON.stringify(v.valor)}`),
    `## Simulação\n${JSON.stringify(execucao)}`,
  ].join("\n");
}

function folhasValor(valor, caminho = []) {
  return valor && typeof valor === "object" &&
    !(Array.isArray(valor) && valor.every((x) => typeof x !== "object"))
    ? Object.entries(valor).flatMap(([k, v]) => folhasValor(v, [...caminho, k]))
    : [[caminho, valor]];
}

export function camposConfig(cfg, chave) {
  const forcadoParametro = chave.startsWith("param:");
  const forcadoDuvida = chave.startsWith("duvida:");
  const [id, ...resto] = chave.replace(/^(param|duvida):/, "").split(".");
  const duvida = forcadoDuvida || (!forcadoParametro && cfg.duvidas?.[id] && !cfg.parametros?.[id]);
  const spec = duvida ? cfg.duvidas[id] : cfg.parametros?.[id];
  if (!spec) return [];
  let raiz = duvida ? spec.valor : spec.valores;
  for (const parte of resto) raiz = raiz?.[parte];
  const prefixo = [(duvida ? "duvida:" : "param:") + id, ...resto].join(".");
  return folhasValor(raiz).map(([caminho, valor]) => ({
    chave: [prefixo, ...caminho].join("."),
    caminho,
    valor,
    spec: duvida ? spec : null,
  }));
}

export function itemDaChave(rotulos, chave) {
  const caminho = String(chave).replace(/^(param|duvida):/, "");
  const itens = rotulos?.itens || [];
  const encontrados = itens.flatMap((item) =>
    (item.campos || [])
      .filter((campo) => caminho === campo || caminho.startsWith(`${campo}.`))
      .map((campo) => ({ item, comprimento: campo.length })),
  );
  const associado = encontrados.reduce(
    (melhor, atual) => !melhor || atual.comprimento > melhor.comprimento ? atual : melhor,
    null,
  );
  if (associado) return associado.item;

  const id = caminho.split(".")[0];
  const especiais = {
    "contas.dia": "contas",
    "vencimentos.aluguel": "aluguel",
    "vencimentos.familiar": "parcela_pai",
    "vencimentos.contas": "contas",
    "vencimentos.gasolina": "gasolina",
    "vencimentos.fechamento_cartao": "cartao",
    "vencimentos.fatura_cartao": "cartao",
  };
  const destino = especiais[caminho] || especiais[id];
  return destino ? itens.find((item) => item.id === destino) || null : null;
}

export function cfgComPrecisao(cfg, qualidade) {
  const saida = copia(cfg);
  if (qualidade !== "reforcada") return saida;
  const estudo = saida.parametros?.estudo?.valores;
  exigir(estudo && typeof estudo === "object", "Configuração de amostragem indisponível.");
  for (const [chave, minimo] of Object.entries(CONFIG_PRECISAO_REFORCADA)) {
    exigir(numero(estudo[chave]), `Configuração de amostragem inválida: ${chave}.`);
    estudo[chave] = Math.max(estudo[chave], minimo);
  }
  estudo.n_max = Math.max(estudo.n_max, estudo.n_min);
  exigir(numero(estudo.tol_prob) && numero(estudo.tol_reais),
    "Tolerâncias de convergência indisponíveis.");
  estudo.tol_prob = Math.min(estudo.tol_prob, 0.005);
  estudo.tol_reais = Math.min(estudo.tol_reais, 125);
  return saida;
}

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
  const extras = campos.plantoes_extras_mes;
  const saida = [
    partes.length ? `Dedique o tempo de projeto a: ${partes.join(", ")}.` : "Não abra nenhuma fonte nova de renda.",
    extras ? `Faça ${extras} ${extras > 1 ? "plantões extras" : "plantão extra"} por mês.` : "Não faça plantão extra.",
    campos.marketing_total ? `Invista ${reais(campos.marketing_total)} em divulgação, no total.` : "Não gaste com divulgação.",
  ];
  if (campos.corte_cartao_mes) saida.push(`Corte ${reais(campos.corte_cartao_mes)} por mês no cartão.`);
  saida.push(`Se faltar dinheiro no vencimento: ${CREDITOS[campos.credito_dia25] || campos.credito_dia25}.`);
  return saida;
}

export function marcosPlano(series, horizonte) {
  const diaria = series?.diaria;
  const dias = diaria?.dia;
  const datas = diaria?.data;
  if (!Array.isArray(dias) || !Array.isArray(datas) || dias.length !== datas.length || !dias.length) return [];

  const quantis = (fonte, indice) => Object.fromEntries(
    ["p5", "p50", "p95"].map((p) => [p, fonte?.[p]?.[indice] ?? null]),
  );
  const caixa = diaria.caixa;
  const divida = diaria.divida;
  const linhas = [];
  let ultimoIndice = -1;
  const adicionar = (indice, periodo, data = null) => {
    if (indice < 0 || indice >= dias.length || indice === ultimoIndice) return;
    ultimoIndice = indice;
    linhas.push({
      periodo, data,
      caixa: quantis(caixa, indice),
      divida: quantis(divida, indice),
    });
  };
  const indiceAte = (alvo) => {
    let indice = -1;
    for (let i = 0; i < dias.length && Number(dias[i]) <= alvo; i++) {
      indice = i;
    }
    return indice;
  };

  const meses = Number.isInteger(horizonte) && horizonte > 0 ? horizonte : 0;
  const ultimoDia = Number(dias.at(-1));
  const limiteDiario = Math.min(90, meses * 30, Number.isFinite(ultimoDia) ? ultimoDia : 0);
  for (let alvo = 7; alvo < limiteDiario; alvo += 7) {
    const indice = indiceAte(alvo);
    adicionar(indice, `Semana ${Math.ceil(alvo / 7)}`, datas[indice]);
  }
  if (limiteDiario > 0) {
    const indice = indiceAte(limiteDiario);
    adicionar(indice, limiteDiario >= 90 ? "Fechamento dos primeiros 90 dias" : "Fechamento do horizonte", datas[indice]);
  }

  const mensal = series?.mensal;
  if (meses > 3 && mensal) {
    for (let mes = 4; mes <= meses; mes++) {
      const indice = mes - 1;
      if (indice >= (mensal.caixa?.p50?.length || 0)) break;
      linhas.push({
        periodo: `Mês ${mes}`, data: null,
        caixa: quantis(mensal.caixa, indice),
        divida: quantis(mensal.divida, indice),
      });
    }
  }
  return linhas;
}

const ITEM_ESQUEMA = {
  tipo: { type: "string", enum: Object.keys(TIPOS) },
  nome: { type: "string" },
  min: { type: "number", description: "R$ por mês; em dívida, saldo devedor" },
  moda: { type: "number", description: "valor mais provável" },
  max: { type: "number" },
  prob: { type: "number", description: "0 a 1; em imprevisto, chance por mês" },
  inicio: { type: "integer", description: "mês de início; 1 é o primeiro mês" },
  duracao: { type: "integer", description: "meses (parcelas na dívida); 0 até o fim" },
  rampa: { type: "integer", description: "meses até o valor cheio" },
  horas: { type: "number", description: "horas por semana" },
  juros: { type: "number", description: "fração ao mês, só dívida" },
  meta: { type: "boolean", description: "renda conta para a meta" },
  ativo: { type: "boolean" },
};
const objeto = (properties, required = []) => ({ type: "object", properties, required });
const f = (name, description, parameters) => ({ type: "function", function: { name, description, parameters } });
const NOTA = " Só é aplicado quando o usuário clica em Aplicar.";
const FERRAMENTAS = [
  f("listar_itens", "Lista itens, parâmetros e opções atuais.", objeto({})),
  f("adicionar_item", `Cria item de renda, despesa, dívida ou imprevisto.${NOTA}`, objeto(ITEM_ESQUEMA, ["tipo", "nome", "min", "moda", "max"])),
  f("editar_item", `Muda campos de um item criado pelo usuário.${NOTA}`, objeto({ id: { type: "string" }, campos: objeto(ITEM_ESQUEMA) }, ["id", "campos"])),
  f("remover_item", `Apaga um item criado pelo usuário.${NOTA}`, objeto({ id: { type: "string" } }, ["id"])),
  f("ativar_item", `Liga ou desliga um item (criado ou do plano).${NOTA}`, objeto({ id: { type: "string" }, ativo: { type: "boolean" } }, ["id", "ativo"])),
  f("definir_parametro", `Define um parâmetro ou dúvida. Use param:<id> ou duvida:<id> quando houver nomes iguais.${NOTA}`, objeto({ chave: { type: "string" }, valor: {} }, ["chave", "valor"])),
  f("configurar_simulacao", `Opções da simulação.${NOTA}`, objeto({ horizonte: { type: "integer" }, semente: { type: "integer" }, n: { type: ["integer", "null"] }, rapido: { type: "boolean" }, qualidade: { type: "string", enum: ["rapida", "padrao", "reforcada"] } })),
  f("simular", `Roda a simulação.${NOTA}`, objeto({})),
];
const PARA_OP = {
  adicionar_item: (a) => ({ op: "adicionar", item: a }),
  editar_item: (a) => ({ op: "editar", id: a.id, campos: a.campos }),
  remover_item: (a) => ({ op: "remover", id: a.id }),
  ativar_item: (a) => ({ op: "ativar", id: a.id, ativo: a.ativo }),
  definir_parametro: (a) => ({ op: "parametro", chave: a.chave, valor: a.valor }),
  configurar_simulacao: (a) => ({ op: "execucao", campos: a }),
  simular: () => ({ op: "simular" }),
};

export function montarRequisicao(modelo, mensagens, maxTokens) {
  return {
    model: modelo,
    messages: mensagens,
    max_tokens: Math.max(1, Math.min(Number(maxTokens) || 2048, TETO_TOKENS)),
    provider: { data_collection: "deny" },
    usage: { include: true },
    tools: FERRAMENTAS,
  };
}

export function lerResposta(json) {
  const msg = json?.choices?.[0]?.message || {};
  let texto = typeof msg.content === "string" ? msg.content : "";
  const ops = [];
  let listarPedido = false;
  for (const chamada of msg.tool_calls || []) {
    const nome = chamada.function?.name;
    if (nome === "listar_itens") { listarPedido = true; continue; }
    try {
      exigir(tem(PARA_OP, nome), "ferramenta desconhecida");
      ops.push(PARA_OP[nome](JSON.parse(chamada.function.arguments || "{}")));
    } catch {
      texto += "\n[O modelo enviou uma proposta inválida; peça de novo.]";
    }
  }
  return { texto, ops, listar: listarPedido, mensagem: msg, uso: json?.usage || null };
}
