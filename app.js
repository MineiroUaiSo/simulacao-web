import * as L from "./logic.js";

const $ = (id) => document.getElementById(id);
const P = "simweb.";
const guardar = (k, v) => localStorage.setItem(P + k, typeof v === "string" ? v : JSON.stringify(v));
const ler = (k) => localStorage.getItem(P + k);
const lerJson = (k, padrao) => {
  try { return JSON.parse(ler(k)) ?? padrao; } catch { return padrao; }
};
const el = (tag, texto, classe) => {
  const e = document.createElement(tag);
  if (texto != null) e.textContent = texto;
  if (classe) e.className = classe;
  return e;
};

let texto = ler("parametros");
let cfg = null;
let ajustes = lerJson("ajustes", []);
let historico = lerJson("historico", []);
let ultimo = lerJson("ultimo", null);
let conversa = [];
let trabalhador = null;
let seq = 0;
let ocupado = null;
let gasto = { entrada: 0, saida: 0, custo: 0 };

// ---------- motor ----------
function pedir(acao, dados, aoProgresso) {
  trabalhador ||= new Worker("worker.js", { type: "module" });
  const id = ++seq;
  return new Promise((ok, falha) => {
    const ouvir = ({ data }) => {
      if (data.id !== undefined && data.id !== id) return;
      if (data.tipo === "fim" || data.tipo === "erro") {
        trabalhador.removeEventListener("message", ouvir);
        ocupado = null;
        data.tipo === "fim" ? ok(data.dados) : falha(new Error(data.texto));
      } else aoProgresso?.(data);
    };
    ocupado = () => falha(new Error("Simulação cancelada."));
    trabalhador.addEventListener("message", ouvir);
    trabalhador.addEventListener("error", () => falha(new Error("Não consegui carregar o motor. Verifique a internet.")), { once: true });
    trabalhador.postMessage({ id, acao, cfg: texto, ...dados });
  });
}

// ---------- perguntas básicas ----------
const PERGUNTAS = [
  { chave: "meta_valor", titulo: "Quanto de renda nova por mês você quer alcançar?", ajuda: "É a meta que o simulador tenta bater.", fmt: L.reais },
  { chave: "perda_maxima", titulo: "Até quanto de dívida você aguenta?", ajuda: "Passar disso conta como ruína.", fmt: L.reais },
  { chave: "teto_horas_semana", titulo: "Máximo de horas de trabalho por semana?", ajuda: "Soma trabalho atual e projetos novos.", fmt: (v) => `${v} h`, min: 30, max: 90 },
  { chave: "caixa_inicial", titulo: "Quanto dinheiro você tem guardado hoje?", ajuda: "Dinheiro disponível no começo.", fmt: L.reais },
  { chave: "ruina_maxima_aceita", titulo: "Que risco de ruína você aceita no plano recomendado?", ajuda: "Menor é mais cauteloso.", fmt: (v) => `${Math.round(v * 100)}%`, min: 0.01, max: 0.6, passo: 0.01 },
];

const comAjustes = (chave) => ajustes.find((a) => a.chave === chave)?.valor ?? L.valorAtual(cfg, chave);

function ajustar(chave, valor) {
  ajustes = L.fundirAjustes(ajustes, [{ chave, valor }]);
  guardar("ajustes", ajustes);
  mostrarAjustes();
}

function montarControles() {
  const alvo = $("controles");
  alvo.replaceChildren();
  for (const q of PERGUNTAS) {
    const atual = comAjustes(q.chave);
    if (typeof atual !== "number") continue;
    const caixa = el("div", null, "pergunta");
    const rotulo = el("label", q.titulo);
    const saida = el("output", q.fmt(atual));
    const barra = el("input");
    barra.type = "range";
    barra.min = q.min ?? 0;
    barra.max = q.max ?? Math.max(atual * 3, 999);
    barra.step = q.passo ?? (q.max ? 1 : "any");
    barra.value = atual;
    const arredondar = () => (q.passo || q.max ? Number(barra.value) : Math.round(barra.value / 50) * 50);
    barra.addEventListener("input", () => (saida.textContent = q.fmt(arredondar())));
    barra.addEventListener("change", () => ajustar(q.chave, arredondar()));
    rotulo.append(saida, barra);
    caixa.append(rotulo, el("small", q.ajuda));
    alvo.append(caixa);
  }
  const meses = el("select");
  meses.id = "horizonte";
  for (const [v, n] of [[3, "3 meses (aperto imediato)"], [6, "6 meses"], [12, "1 ano"], [36, "3 anos"], [60, "5 anos"]]) {
    meses.append(new Option(n, v));
  }
  const rotulo = el("label", "Olhar até quando?");
  rotulo.append(meses);
  alvo.append(rotulo);
  if (cfg.duvidas.escopo) {
    const escopo = el("select");
    escopo.append(new Option("Caixa conjunto (com parceiro ou parceira)", "conjunto"), new Option("Só o meu", "individual"));
    escopo.value = comAjustes("escopo");
    escopo.addEventListener("change", () => ajustar("escopo", escopo.value));
    const r = el("label", "De quem é o orçamento?");
    r.append(escopo);
    alvo.append(r);
  }
}

function mostrarAjustes() {
  $("ajustes").replaceChildren(...ajustes.map((a) => el("li", `${a.chave} = ${JSON.stringify(a.valor)}`)));
}

function carregarDados(novo, origem) {
  const obj = JSON.parse(novo);
  if (!obj?.parametros?.mixes || !obj.duvidas) throw new Error("O arquivo não tem o formato esperado.");
  texto = novo;
  cfg = obj;
  guardar("parametros", novo);
  guardar("origem", origem);
  $("estado-dados").textContent = `Carregado: ${origem}.`;
  $("rodar").disabled = false;
  montarControles();
  mostrarAjustes();
}

async function abrir(obter, origem) {
  $("erro").textContent = "";
  try {
    const novo = await obter();
    ajustes = [];
    guardar("ajustes", ajustes);
    carregarDados(novo, origem);
  } catch (e) {
    $("estado-dados").textContent = `Não consegui abrir: ${e.message}`;
  }
}

// ---------- simulação ----------
const linhasExtras = () => $("extras").value.split("\n").map((s) => s.trim()).filter(Boolean);

function rodando(sim) {
  $("rodar").disabled = sim;
  $("cancelar").hidden = !sim;
  $("andamento").hidden = !sim;
}

async function rodar() {
  $("erro").textContent = "";
  rodando(true);
  $("barra").removeAttribute("value");
  const opcoes = {
    horizonte: Number($("horizonte").value),
    semente: Number($("semente").value) || 0,
    n: Number($("n").value) || null,
    rapido: $("rapido").checked,
  };
  const sets = [...L.paraSets(ajustes), ...linhasExtras()];
  const inicio = performance.now();
  let fase = "Preparando";
  try {
    const r = await pedir("executar", { sets, opcoes }, (m) => {
      if (m.tipo === "fase") fase = m.texto;
      const s = Math.round((performance.now() - inicio) / 1000);
      $("fase").textContent = m.tipo === "sim" ? `${fase} · simulação ${m.texto} · ${s} s` : fase;
    });
    const segundos = Math.round((performance.now() - inicio) / 1000);
    ultimo = resumir(r, opcoes, sets, segundos);
    historico = [...historico, ultimo].slice(-12);
    guardar("ultimo", ultimo);
    guardar("historico", historico);
    mostrarResultado();
    $("saida").scrollIntoView();
  } catch (e) {
    $("erro").textContent = e.message;
  }
  rodando(false);
}

function resumir(r, opcoes, sets, segundos) {
  const rec = r.recomendada;
  return {
    opcoes, sets, segundos,
    politica: rec.politica,
    p_meta: rec.resumo.p_meta,
    p_ruina: rec.resumo.p_ruina,
    nenhuma: rec.nenhuma_respeita_limiar,
    limiar: rec.limiar,
    acoes: L.acoes(rec.campos, r.mixes),
    cauteloso: { politica: r.recomendada_5pct.politica, p_meta: r.recomendada_5pct.resumo.p_meta, p_ruina: r.recomendada_5pct.resumo.p_ruina, acoes: L.acoes(r.recomendada_5pct.campos, r.mixes) },
    n_estrela: r.convergencia.n_estrela,
    convergiu: r.convergencia.convergiu,
    incertezas: r.tornado.slice(0, 5),
    credito: r.credito_dia25,
    marketing: r.marketing,
  };
}

function mostrarResultado() {
  if (!ultimo) return;
  $("saida").hidden = false;
  for (const [campo, chaveP] of [["meta", "p_meta"], ["ruina", "p_ruina"]]) {
    const v = ultimo[chaveP];
    $(`p-${campo}`).textContent = L.chance(v.valor);
    $(`ic-${campo}`).textContent = v.lo != null ? `entre ${(v.lo * 100).toFixed(1)}% e ${(v.hi * 100).toFixed(1)}%` : `${(v.valor * 100).toFixed(1)}%`;
  }
  $("aviso").hidden = !ultimo.nenhuma;
  $("aviso").textContent = "Atenção: nenhum plano fica dentro do risco que você aceita. Este é o de menor risco.";
  $("acoes").replaceChildren(...ultimo.acoes.map((a) => el("li", a)));
  $("detalhes").textContent = `Calculado em ${ultimo.segundos} s, ${ultimo.n_estrela} futuros no plano final${ultimo.convergiu ? "" : " (ainda sem estabilizar)"}, semente ${ultimo.opcoes.semente}.`;
  $("comparacao").replaceChildren(...historico.map((h, i) => {
    const tr = el("tr");
    const nome = `${i + 1}. ${h.opcoes.horizonte} meses${h.opcoes.rapido ? ", rápido" : ""}${h.sets.length ? "; " + h.sets.join("; ") : ""}`;
    tr.append(el("td", nome), el("td", L.chance(h.p_meta.valor)), el("td", L.chance(h.p_ruina.valor)), el("td", h.acoes.join(" ")));
    return tr;
  }));
}

// ---------- assistente ----------
let conhecimento = null;
let codigo = null;

async function contexto() {
  conhecimento ||= await (await fetch("conhecimento.md")).text();
  if ($("com-codigo").checked) codigo ||= await (await fetch("codigo.txt")).text();
  const dados = cfg && {
    parametros: Object.fromEntries(Object.entries(cfg.parametros).map(([k, v]) => [k, { dist: v.dist, valores: v.valores, unidade: v.unidade }])),
    duvidas: cfg.duvidas,
  };
  return [
    conhecimento,
    $("com-codigo").checked ? `\n# Código-fonte do modelo\n${codigo}` : "",
    `\n# Parâmetros carregados pelo usuário\n${dados ? JSON.stringify(dados) : "nenhum"}`,
    `\n# Ajustes ativos sobre o arquivo\n${JSON.stringify(ajustes)}`,
    `\n# Último resultado\n${ultimo ? JSON.stringify(ultimo) : "nenhum"}`,
  ].join("\n");
}

function falar(quem, conteudo) {
  const d = el("div", conteudo, `fala ${quem}`);
  $("conversa").append(d);
  return d;
}

async function mostrarProposta(r) {
  const caixa = falar("modelo proposta", null);
  caixa.append(el("strong", "Mudanças propostas"));
  if (r.motivo) caixa.append(el("p", r.motivo));
  if (!cfg) {
    caixa.append(el("p", "Carregue seus dados antes de aplicar."));
    return;
  }
  const lista = el("ul");
  for (const m of r.mudancas) {
    const antes = comAjustes(m.chave);
    lista.append(el("li", `${m.chave}: de ${antes === undefined ? "(desconhecido)" : JSON.stringify(antes)} para ${JSON.stringify(m.valor)}`));
  }
  const estado = el("p", "Conferindo com o validador…", "nota");
  const botao = el("button", "Aplicar");
  botao.type = "button";
  botao.disabled = true;
  caixa.append(lista, botao, estado);
  const novos = L.fundirAjustes(ajustes, r.mudancas);
  const base = texto;
  try {
    const v = await pedir("validar", { sets: L.paraSets(novos) });
    if (!v.ok) {
      estado.textContent = `Proposta recusada: ${v.erro}`;
      return;
    }
  } catch (e) {
    estado.textContent = e.message;
    return;
  }
  estado.textContent = "Proposta válida. Nada muda até você clicar.";
  botao.disabled = false;
  botao.addEventListener("click", () => {
    if (base !== texto) {
      estado.textContent = "O arquivo mudou; peça a proposta de novo.";
      return;
    }
    for (const m of r.mudancas) ajustar(m.chave, m.valor);
    montarControles();
    botao.disabled = true;
    estado.textContent = "Aplicado. Seu arquivo original não foi alterado. Simule de novo para ver o efeito.";
  });
}

async function perguntar(evento) {
  evento.preventDefault();
  const chave = ler("chave") || $("chave").value.trim();
  const pergunta = $("pergunta").value.trim();
  if (!chave) {
    $("config").open = true;
    $("estado-chave").textContent = "Informe sua chave do OpenRouter.";
    return;
  }
  if (!pergunta || ocupado) {
    if (ocupado) $("uso").textContent = "Espere a simulação terminar.";
    return;
  }
  $("enviar").disabled = true;
  falar("eu", pergunta);
  try {
    const mensagens = [{ role: "system", content: await contexto() }, ...conversa.slice(-8), { role: "user", content: pergunta }];
    const resp = await fetch("https://openrouter.ai/api/v1/chat/completions", {
      method: "POST",
      headers: { Authorization: `Bearer ${chave}`, "Content-Type": "application/json" },
      body: JSON.stringify(L.montarRequisicao($("modelo").value.trim() || L.MODELO_PADRAO, mensagens, $("max-tokens").value)),
    });
    const json = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(json.error?.message || `erro ${resp.status}`);
    const r = L.lerResposta(json);
    if (r.texto) falar("modelo", r.texto);
    conversa.push({ role: "user", content: pergunta }, { role: "assistant", content: r.texto || `Propus: ${JSON.stringify(r.mudancas)}` });
    if (r.uso) {
      gasto = { entrada: gasto.entrada + (r.uso.prompt_tokens || 0), saida: gasto.saida + (r.uso.completion_tokens || 0), custo: gasto.custo + (r.uso.cost || 0) };
      $("uso").textContent = `Última: ${r.uso.prompt_tokens} + ${r.uso.completion_tokens} tokens, US$ ${(r.uso.cost || 0).toFixed(4)}. Nesta visita: ${gasto.entrada} + ${gasto.saida} tokens, US$ ${gasto.custo.toFixed(4)}.`;
    }
    $("pergunta").value = "";
    if (r.mudancas.length) await mostrarProposta(r);
  } catch (e) {
    falar("modelo", `Falha: ${e.message}`);
  }
  $("enviar").disabled = false;
}

// ---------- ligações ----------
$("arquivo").addEventListener("change", (e) => {
  const f = e.target.files[0];
  if (f) abrir(() => f.text(), f.name);
  e.target.value = "";
});
$("exemplo").addEventListener("click", () => abrir(async () => (await fetch("parametros.exemplo.json")).text(), "exemplo fictício"));
$("rodar").addEventListener("click", rodar);
$("cancelar").addEventListener("click", () => {
  trabalhador?.terminate();
  trabalhador = null;
  ocupado?.();
  ocupado = null;
});
$("limpar-ajustes").addEventListener("click", () => {
  ajustes = [];
  guardar("ajustes", ajustes);
  mostrarAjustes();
  if (cfg) montarControles();
});
$("perguntar").addEventListener("submit", perguntar);
$("modelo").value = ler("modelo") || L.MODELO_PADRAO;
$("modelo").addEventListener("change", () => guardar("modelo", $("modelo").value));
const estadoChave = () => ($("estado-chave").textContent = ler("chave") ? "Há uma chave guardada neste aparelho." : "Nenhuma chave guardada.");
$("salvar-chave").addEventListener("click", () => {
  if ($("chave").value.trim()) guardar("chave", $("chave").value.trim());
  $("chave").value = "";
  estadoChave();
});
$("remover-chave").addEventListener("click", () => {
  localStorage.removeItem(P + "chave");
  $("chave").value = "";
  estadoChave();
});
$("apagar").addEventListener("click", () => {
  if (!confirm("Apagar deste aparelho os dados, a chave, os ajustes e os resultados? Isso não pode ser desfeito.")) return;
  Object.keys(localStorage).filter((k) => k.startsWith(P)).forEach((k) => localStorage.removeItem(k));
  trabalhador?.terminate();
  location.reload();
});
$("tema").addEventListener("click", () => {
  const escuro = (document.documentElement.dataset.tema || (matchMedia("(prefers-color-scheme: dark)").matches ? "escuro" : "claro")) === "escuro";
  document.documentElement.dataset.tema = escuro ? "claro" : "escuro";
  guardar("tema", document.documentElement.dataset.tema);
});
estadoChave();
if (texto) {
  try { carregarDados(texto, ler("origem") || "arquivo guardado"); } catch { localStorage.removeItem(P + "parametros"); }
}
mostrarResultado();
