import * as L from "./logic.js";
import * as C from "./cofre.js";

const $ = (id) => document.getElementById(id);
const CHAVE_ESTADO = "sim2.estado";
const el = (tag, texto, classe) => {
  const e = document.createElement(tag);
  if (texto != null) e.textContent = texto;
  if (classe) e.className = classe;
  return e;
};

let base = null;       // conteúdo decifrado do site (só memória)
let estado = null;     // cópia de trabalho do usuário (gravada cifrada)
let cofre = null;      // { chave, cabecalho } do estado
let nomes = new Map(); // chave -> nome em português
let conversa = [];
let revisao = null;
let trabalhador = null;
let seq = 0;
let ocupado = null;
let gravacao = Promise.resolve();

// ---------- chaves lembradas ----------
function banco(modo, acao) {
  return new Promise((ok, falha) => {
    const pedido = indexedDB.open("sim2", 1);
    pedido.onupgradeneeded = () => pedido.result.createObjectStore("k");
    pedido.onerror = () => falha(pedido.error);
    pedido.onsuccess = () => {
      const t = pedido.result.transaction("k", modo);
      const r = acao(t.objectStore("k"));
      t.oncomplete = () => { pedido.result.close(); ok(r.result); };
      t.onerror = () => falha(t.error);
    };
  });
}
const lembradas = () => banco("readonly", (s) => s.get("chaves")).catch(() => null);
const lembrar = (v) => banco("readwrite", (s) => s.put(v, "chaves"));
const esquecer = () => banco("readwrite", (s) => s.delete("chaves")).catch(() => {});

// ---------- estado ----------
function gravar() {
  const copia = structuredClone(estado);
  gravacao = gravacao
    .then(async () => localStorage.setItem(CHAVE_ESTADO, JSON.stringify(await C.cifrar(cofre.chave, cofre.cabecalho, copia))))
    .catch(() => avisar("Não consegui salvar neste aparelho (armazenamento cheio ou bloqueado)."));
}
const avisar = (t) => { $("aviso-geral").textContent = t; $("aviso-geral").hidden = !t; };

async function versaoDe(cfg) {
  const h = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(JSON.stringify(cfg)));
  return [...new Uint8Array(h).slice(0, 8)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
const estadoNovo = async (antes) => ({
  cfg: structuredClone(base.cfg), execucao: { ...L.EXECUCAO_PADRAO }, historico: [], ultimo: null,
  chave: antes?.chave || "", modelo: antes?.modelo || L.MODELO_PADRAO, versao: await versaoDe(base.cfg),
});

function operar(ops) {
  const r = L.aplicarOps(estado.cfg, estado.execucao, ops);
  estado = { ...estado, cfg: r.cfg, execucao: r.execucao };
  gravar();
  return r;
}

// ---------- abertura ----------
async function lerCofreDoSite() {
  const r = await fetch("dados.cifrado.json", { cache: "no-store" });
  if (!r.ok) throw new Error("Não encontrei os dados cifrados deste site.");
  return r.json();
}

async function entrar(chaveDados, caixa, senha, salvas) {
  base = await C.abrir(chaveDados, caixa);
  const guardado = JSON.parse(localStorage.getItem(CHAVE_ESTADO) || "null");
  let anterior = null;
  if (salvas) cofre = { chave: salvas.estado, cabecalho: salvas.cabecalho };
  else {
    const cabecalho = guardado || C.novoCabecalho();
    cofre = { chave: await C.derivar(senha, cabecalho), cabecalho };
  }
  if (guardado) {
    try { anterior = await C.abrir(cofre.chave, guardado); } catch {
      localStorage.setItem(`${CHAVE_ESTADO}.antigo`, JSON.stringify(guardado));
      cofre = { ...cofre, cabecalho: C.novoCabecalho() };
      cofre.chave = await C.derivar(senha, cofre.cabecalho);
      avisar("As mudanças guardadas aqui usavam outra senha. Comecei da base publicada.");
    }
  }
  estado = anterior || (await estadoNovo());
  if (anterior && anterior.versao !== (await versaoDe(base.cfg))) {
    avisar("A base publicada mudou. Você continua vendo suas mudanças; em Conta dá para voltar à base nova.");
  }
  nomes = new Map([
    ...base.rotulos.grupos.flatMap((g) => g.campos),
    ...base.rotulos.itens.map((i) => [i.id, i.nome]),
  ]);
  if (localStorage.getItem("simweb.parametros")) {
    avisar("A versão antiga deixou uma cópia dos seus dados sem senha neste navegador. Em Conta, toque em Apagar deste aparelho.");
  }
  $("porta").hidden = true;
  $("app").hidden = false;
  $("modelo").value = estado.modelo;
  estadoChave();
  desenhar();
}

async function abrirPorSenha(evento) {
  evento.preventDefault();
  const senha = $("senha").value;
  $("erro-porta").textContent = "";
  $("entrar").disabled = true;
  $("entrar").textContent = "Abrindo…";
  try {
    const caixa = await lerCofreDoSite();
    const chave = await C.derivar(senha, caixa);
    try { await C.abrir(chave, caixa); } catch {
      throw new Error("Senha incorreta. Confira maiúsculas e espaços e tente de novo.");
    }
    await entrar(chave, caixa, senha);
    if ($("lembrar").checked) {
      await lembrar({ salt: caixa.salt, dados: chave, estado: cofre.chave, cabecalho: cofre.cabecalho });
      gravar();
    }
    $("senha").value = "";
  } catch (e) {
    $("erro-porta").textContent = e.message;
  }
  $("entrar").disabled = false;
  $("entrar").textContent = "Abrir";
}

async function tentarLembrado() {
  const salvas = await lembradas();
  if (!salvas) return;
  try {
    const caixa = await lerCofreDoSite();
    if (caixa.salt !== salvas.salt) throw new Error("republicado");
    await entrar(salvas.dados, caixa, null, salvas);
  } catch {
    await esquecer();
  }
}

// ---------- campos de premissas ----------
const NOME_FOLHA = {
  min: "mínimo", moda: "mais provável", max: "máximo", p: "chance (0 a 1)", prob: "chance", valor: "valor", p10: "baixo",
  p50: "meio", p90: "alto", mediana: "mediana", dp: "desvio", dia: "dia", data: "data",
  itens: "", internet: "internet", energia: "energia", agua: "água", gasolina_diluida: "gasolina por mês",
  dia_util: "dia útil", fim_de_semana: "fim de semana", por_mes: "mês", depois: "meses seguintes",
  quantidade: "quantidade", honorario: "honorário", degraus: "degrau", mes: "mês", n_parcelas: "nº de parcelas",
  horas: "horas", opcoes_por_mes: "opções por mês", assinatura: "na assinatura", entrega: "na entrega",
  dia_vencimento: "dia do vencimento", dia_fechamento: "dia do fechamento",
  aluguel: "aluguel", familiar: "parcela familiar", contas: "contas", gasolina: "gasolina",
  fechamento_cartao: "fechamento do cartão", fatura_cartao: "vencimento da fatura",
};

// Aceita "param:id", "duvida:id", "id" ou "id.campo"; devolve folhas editáveis.
const folhasDe = (chave) => L.camposConfig(estado.cfg, chave);

function nomeDe(chave) {
  if (nomes.has(chave)) return nomes.get(chave);
  const nomeParte = (parte) => /^\d+$/.test(parte)
    ? String(Number(parte) + 1) : NOME_FOLHA[parte] || parte.replaceAll("_", " ");
  const partes = chave.replace(/^(param|duvida):/, "").split(".");
  for (let i = partes.length - 1; i > 0; i--) {
    const pai = partes.slice(0, i).join(".");
    const nome = nomes.get(pai) || nomes.get(`param:${pai}`) || nomes.get(`duvida:${pai}`);
    if (nome) return `${nome}: ${partes.slice(i).map(nomeParte).filter(Boolean).join(" ")}`;
  }
  const semPrefixo = chave.replace(/^(param|duvida):/, "");
  return nomes.get(`param:${semPrefixo}`) || nomes.get(`duvida:${semPrefixo}`) || semPrefixo.replaceAll("_", " ");
}

function unidadeDe(chave) {
  const [id, ...caminho] = chave.replace(/^(param|duvida):/, "").split(".");
  const folha = caminho.at(-1);
  if (id === "vencimentos") return "dia do mês";
  if (["dia", "dia_util", "dia_vencimento", "dia_fechamento"].includes(folha)) return "dia do mês";
  if (["mes", "meses", "inicio", "duracao"].includes(folha)) return "meses";
  if (folha === "p") return "";
  if (folha === "prob") return "0 a 1";
  if (folha === "data") return "data";
  return estado.cfg.parametros[id]?.unidade || estado.cfg.duvidas[id]?.unidade || "";
}

function entradaDe(f, titulo) {
  const rotulo = el("label", titulo);
  let e;
  const opcoes = f.spec && typeof f.valor === "string" && f.spec.alternativas?.length
    ? [...new Set([f.valor, f.spec.valor_padrao, ...f.spec.alternativas].filter(Boolean))] : null;
  if (opcoes) {
    e = el("select");
    e.append(...opcoes.map((o) => new Option(o.replaceAll("_", " "), o)));
  } else {
    e = el("input");
    e.type = typeof f.valor === "boolean" ? "checkbox" : typeof f.valor === "number" ? "number" : "text";
    if (e.type === "number") { e.step = "any"; e.inputMode = "decimal"; }
  }
  if (e.type === "checkbox") { e.checked = f.valor; rotulo.className = "caixa"; rotulo.prepend(e); }
  else {
    e.value = Array.isArray(f.valor) ? JSON.stringify(f.valor) : f.valor;
    rotulo.append(e);
  }
  e.dataset.chave = f.chave;
  e.ler = () => {
    if (e.type === "checkbox") return e.checked;
    if (typeof f.valor === "number") return e.value.trim() === "" ? NaN : Number(e.value);
    if (Array.isArray(f.valor)) { try { return JSON.parse(e.value); } catch { return null; } }
    return e.value;
  };
  e.mudou = () => JSON.stringify(e.ler()) !== JSON.stringify(f.valor);
  e.confirmar = () => { f.valor = e.ler(); };
  return rotulo;
}

// Um bloco salva junto tudo o que mudou nele (ex.: mínimo e máximo).
function blocoDe(chave, titulo) {
  const lista = folhasDe(chave);
  if (!lista.length) return null;
  const caixa = el("fieldset", null, "premissa");
  const grade = el("div", null, "folhas");
  const erro = el("p", "", "erro");
  erro.setAttribute("role", "alert");
  grade.append(...lista.map((f) => entradaDe(f, f.caminho.map((p) => NOME_FOLHA[p] ?? p.replaceAll("_", " ")).join(" ").trim() || "valor")));
  caixa.append(el("legend", titulo), grade, erro);
  caixa.addEventListener("change", () => {
    const entradas = [...grade.querySelectorAll("[data-chave]")].filter((e) => e.mudou());
    try {
      operar(entradas.map((e) => ({ op: "parametro", chave: e.dataset.chave, valor: e.ler() })));
      entradas.forEach((e) => { e.confirmar(); e.removeAttribute("aria-invalid"); });
      erro.textContent = "";
      desenharNumeros();
    } catch (e) {
      erro.textContent = `Ainda não salvei. ${e.message}`;
      entradas.forEach((x) => x.setAttribute("aria-invalid", "true"));
    }
  });
  return caixa;
}

// ---------- painel ----------
const NUMEROS = [
  ["param:meta_valor.valor", "Meta de renda nova (R$)"],
  ["param:perda_maxima.valor", "Dívida máxima (R$)"],
  ["param:caixa_inicial.valor", "Guardado hoje (R$)"],
  ["param:teto_horas_semana.valor", "Teto de horas/semana"],
];

function desenharNumeros() {
  $("numeros").replaceChildren(...NUMEROS.flatMap(([chave, titulo]) => folhasDe(chave.replace(/\.valor$/, "")).map((f) => {
    const r = entradaDe(f, titulo);
    r.className = "numero";
    const e = r.querySelector("input");
    e.addEventListener("change", () => {
      try { operar([{ op: "parametro", chave: f.chave, valor: e.ler() }]); avisar(""); desenhar(); }
      catch (x) { avisar(x.message); desenharNumeros(); }
    });
    return r;
  })));
}

function mesNome(m) {
  const [ano, mes] = estado.cfg.parametros.data_inicio.valores.valor.split("-").map(Number);
  return new Date(ano, mes - 1 + m - 1, 1).toLocaleDateString("pt-BR", { month: "short", year: "numeric" });
}

function linhaItem(titulo, subtitulo, ligado, aoLigar, aoAbrir, etiqueta) {
  const linha = el("div", null, ligado ? "item" : "item desligado");
  const cabeca = el("div", null, "cabeca");
  const chave = el("input");
  chave.type = "checkbox";
  chave.checked = ligado;
  chave.setAttribute("aria-label", `Ligar ou desligar ${titulo}`);
  chave.addEventListener("change", () => aoLigar(chave.checked));
  const abre = el("button", null, "abre");
  abre.type = "button";
  const texto = el("span", titulo);
  if (etiqueta) texto.append(el("span", etiqueta, "etiqueta"));
  texto.append(el("small", subtitulo));
  abre.append(texto);
  abre.addEventListener("click", () => aoAbrir(linha));
  cabeca.append(chave, abre);
  linha.append(cabeca);
  return linha;
}

// Mostra o valor provável da primeira premissa do item, com o nome dela.
function resumoCurto(chave) {
  const lista = folhasDe(chave);
  const texto = (v) => (typeof v === "number" ? v.toLocaleString("pt-BR") : String(v));
  const f = lista.find((x) => ["moda", "p50", "mediana", "valor", "p"].includes(x.caminho.at(-1)));
  if (f) return `${nomeDe(chave)}: ${texto(f.valor)}`;
  if (lista.length === 1) return `${nomeDe(chave)}: ${texto(lista[0].valor)}`;
  return lista.slice(0, 3).map((x) => `${x.caminho.map((p) => NOME_FOLHA[p] ?? p).join(" ").trim()} ${texto(x.valor)}`).join(" · ");
}

function ligar(id, ativo) {
  operar([{ op: "ativar", id, ativo }]);
  desenharItens();
}

const abertos = new Set();
function alternarCampos(linha, item) {
  const aberto = linha.querySelector(".campos");
  if (aberto) { aberto.remove(); abertos.delete(item.id); return; }
  abertos.add(item.id);
  const campos = el("div", null, "campos");
  campos.append(...item.campos.map((c) => {
    const k = estado.cfg.parametros[c.split(".")[0]] ? `param:${c}` : c;
    return blocoDe(k, nomeDe(k));
  }).filter(Boolean));
  linha.append(campos);
}

const GRUPOS = [["Renda", "renda"], ["Despesas", "despesa"], ["Dívidas", "divida"], ["Imprevistos", "imprevisto"]];
function desenharItens() {
  const nos = [];
  for (const [grupo, tipo] of GRUPOS) {
    nos.push(el("h3", grupo));
    for (const b of estado.cfg.blocos.filter((x) => x.tipo === tipo)) {
      const sub = `${L.reais(b.moda)}${tipo === "divida" ? ` em ${b.duracao}x` : tipo === "imprevisto" ? ` · ${Math.round(b.prob * 100)}% ao mês` : " por mês"} · desde ${mesNome(b.inicio)}`;
      nos.push(linhaItem(b.nome, sub, b.ativo, (v) => ligar(b.id, v), () => editar(b), "seu"));
    }
    for (const item of base.rotulos.itens.filter((i) => i.grupo === grupo)) {
      const linha = linhaItem(item.nome, resumoCurto(estado.cfg.parametros[item.campos[0].split(".")[0]] ? `param:${item.campos[0]}` : item.campos[0]),
        !estado.cfg.desligados.includes(item.id), (v) => ligar(item.id, v), (l) => alternarCampos(l, item));
      if (abertos.has(item.id)) alternarCampos(linha, item);
      nos.push(linha);
    }
  }
  $("itens").replaceChildren(...nos);
}

// ---------- editor de item ----------
let editando = null;
const campo = (n) => $("form-item").elements[n];

function ajustarEditor() {
  const tipo = campo("tipo").value;
  for (const e of $("form-item").querySelectorAll("[data-de]")) e.hidden = !e.dataset.de.split(" ").includes(tipo);
  $("legenda-valor").textContent = { renda: "Valor líquido por mês (R$)", despesa: "Valor por mês (R$)", divida: "Saldo devedor hoje (R$)", imprevisto: "Quanto custa cada vez (R$)" }[tipo];
  $("rotulo-prob").textContent = tipo === "imprevisto" ? "Chance em cada mês (%)" : "Chance de acontecer (%)";
  $("rotulo-duracao").textContent = tipo === "divida" ? "Número de parcelas" : "Dura (meses, 0 = sem fim)";
  $("nota-item").textContent = tipo === "divida"
    ? "A parcela entra como conta obrigatória. O saldo não soma na dívida máxima; o crédito tomado para pagar a parcela soma." : "";
}

function editar(b) {
  editando = b?.id || null;
  const v = b || { tipo: "renda", nome: "", min: "", moda: "", max: "", prob: 1, inicio: 1, duracao: 0, rampa: 0, horas: 0, juros: 0, meta: false, ativo: true };
  campo("inicio").replaceChildren(...Array.from({ length: Math.max(60, v.inicio) }, (_, i) => new Option(mesNome(i + 1), i + 1)));
  for (const n of ["tipo", "nome", "min", "moda", "max", "inicio", "duracao", "rampa", "horas"]) campo(n).value = v[n];
  campo("prob").value = +(v.prob * 100).toFixed(4);
  campo("juros").value = +(v.juros * 100).toFixed(4);
  campo("meta").checked = v.meta;
  campo("ativo").checked = v.ativo;
  $("t-editor").textContent = b ? "Editar item" : "Novo item";
  $("duplicar").hidden = $("excluir").hidden = !b;
  $("erro-item").textContent = "";
  ajustarEditor();
  $("editor").showModal();
}

function tentarNoEditor(ops) {
  try {
    operar(ops);
    $("editor").close();
    desenharItens();
  } catch (e) {
    $("erro-item").textContent = e.message;
  }
}

function salvarItem(evento) {
  evento.preventDefault();
  const n = (k) => (campo(k).value.trim() === "" ? NaN : Number(campo(k).value));
  const tipo = campo("tipo").value;
  const item = {
    tipo, nome: campo("nome").value.trim(), min: n("min"), moda: n("moda"), max: n("max"),
    prob: n("prob") / 100, inicio: n("inicio"), duracao: n("duracao"),
    rampa: ["renda", "despesa"].includes(tipo) ? n("rampa") : 0,
    horas: tipo === "imprevisto" ? 0 : n("horas"),
    juros: tipo === "divida" ? n("juros") / 100 : 0,
    meta: tipo === "renda" && campo("meta").checked, ativo: campo("ativo").checked,
  };
  // só o valor provável preenchido: sem faixa
  if (!Number.isNaN(item.moda)) {
    if (Number.isNaN(item.min)) item.min = item.moda;
    if (Number.isNaN(item.max)) item.max = item.moda;
  }
  tentarNoEditor([editando ? { op: "editar", id: editando, campos: item } : { op: "adicionar", item }]);
}

// ---------- premissas ----------
function desenharPremissas() {
  const busca = $("busca").value.trim().toLowerCase();
  const grupos = base.rotulos.grupos.map((g) => {
    const campos = g.campos.filter(([k, n]) => !busca || `${k} ${n}`.toLowerCase().includes(busca));
    if (!campos.length) return null;
    const d = el("details");
    d.append(el("summary", `${g.nome} (${campos.length})`));
    const preencher = () => {
      if (d.childElementCount === 1) d.append(...campos.map(([k, n]) => blocoDe(k, n)).filter(Boolean));
    };
    d.addEventListener("toggle", preencher);
    if (busca) { d.open = true; preencher(); }
    return d;
  }).filter(Boolean);
  $("premissas").replaceChildren(...grupos);
}

// ---------- simulação ----------
function pedir(dados, aoProgresso) {
  trabalhador ||= new Worker("worker.js", { type: "module" });
  const id = ++seq;
  const w = trabalhador;
  return new Promise((ok, falha) => {
    const fim = (acao, v) => {
      w.removeEventListener("message", ouvir);
      w.removeEventListener("error", quebrou);
      ocupado = null;
      acao(v);
    };
    const ouvir = ({ data }) => {
      if (data.id !== undefined && data.id !== id) return;
      if (data.tipo === "fim") fim(ok, data.dados);
      else if (data.tipo === "erro") fim(falha, new Error(data.texto));
      else aoProgresso(data);
    };
    const quebrou = () => { trabalhador = null; fim(falha, new Error("Não consegui carregar o motor. Verifique a internet.")); };
    ocupado = () => fim(falha, new Error("Simulação cancelada."));
    w.addEventListener("message", ouvir);
    w.addEventListener("error", quebrou);
    w.postMessage({ id, ...dados });
  });
}

function rodando(sim) {
  $("rodar").disabled = sim;
  $("cancelar").hidden = !sim;
}

async function rodar() {
  if (ocupado) return;
  $("erro").textContent = "";
  const qualidade = estado.execucao.qualidade || (estado.execucao.rapido ? "rapida" : "padrao");
  if (qualidade === "reforcada" &&
      !confirm("A amostragem reforçada pode demorar bem mais. Ela reduz erro de simulação, não valida as premissas. Continuar?")) return;
  rodando(true);
  const opcoes = { ...estado.execucao, rapido: qualidade === "rapida" };
  delete opcoes.qualidade;
  const opcoesResultado = { ...opcoes, qualidade };
  const inicio = performance.now();
  let fase = "Preparando";
  $("fase").textContent = fase;
  try {
    const cfgExecucao = L.cfgComPrecisao(estado.cfg, qualidade);
    const r = await pedir({ acao: "executar", cfg: JSON.stringify(cfgExecucao), sets: [], opcoes }, (m) => {
      if (m.tipo === "fase") fase = m.texto;
      const s = Math.round((performance.now() - inicio) / 1000);
      $("fase").textContent = m.tipo === "sim" ? `${fase} · simulação ${m.texto} · ${s} s` : fase;
    });
    const rec = r.recomendada;
    const variacao = r.prova_estabilidade.variacao_max[rec.politica] || {};
    const ultimo = {
      opcoes: opcoesResultado, segundos: Math.round((performance.now() - inicio) / 1000),
      p_meta: rec.resumo.p_meta, p_ruina: rec.resumo.p_ruina, nenhuma: rec.nenhuma_respeita_limiar,
      acoes: L.acoes(rec.campos, r.mixes),
      cauteloso: { p_meta: r.recomendada_5pct.resumo.p_meta, p_ruina: r.recomendada_5pct.resumo.p_ruina, acoes: L.acoes(r.recomendada_5pct.campos, r.mixes) },
      incertezas: r.tornado.slice(0, 5), n: r.convergencia.n_estrela, convergiu: r.convergencia.convergiu,
      amostragem: r.meta.opcoes,
      estabilidade: {
        n_final: r.prova_estabilidade.n_final,
        variacao, tol_prob: r.meta.opcoes.tol_prob,
      },
      marcos: L.marcosPlano(r.series, opcoes.horizonte),
      marketing: r.marketing,
      credito: r.credito_dia25.recomendada,
      investimento: {
        fracoes: r.mixes.fracoes[rec.campos.mix] || {},
        marketing_total: rec.campos.marketing_total,
        credito_dia25: rec.campos.credito_dia25,
      },
      versaoCfg: await versaoDe(estado.cfg),
      versaoExec: await versaoDe(estado.execucao),
    };
    estado = { ...estado, ultimo, historico: [...estado.historico, ultimo].slice(-8) };
    gravar();
    $("fase").textContent = "";
    await desenharResultado();
  } catch (e) {
    $("fase").textContent = "";
    $("erro").textContent = e.message;
  }
  rodando(false);
}

async function desenharResultado() {
  const u = estado.ultimo;
  const percentual = (p) => p?.valor == null ? "–" : `${(p.valor * 100).toFixed(0)}%`;
  const pctPrecisao = (v) => Number.isFinite(v) ? `${(v * 100).toFixed(1)}%` : "–";
  const faixa = (x) => x?.p50 == null ? "–"
    : `${L.reais(x.p50)} (${L.reais(x.p5)}–${L.reais(x.p95)})`;
  const tabela = (cabecalhos, linhas) => {
    const caixa = el("div", null, "tabela-scroll");
    const t = el("table");
    const cab = el("thead");
    const tr = el("tr");
    for (const texto of cabecalhos) {
      const th = el("th", texto);
      th.scope = "col";
      tr.append(th);
    }
    cab.append(tr);
    const corpo = el("tbody");
    for (const linha of linhas) {
      const r = el("tr");
      for (const texto of linha) r.append(el("td", texto));
      corpo.append(r);
    }
    t.append(cab, corpo);
    caixa.append(t);
    return caixa;
  };
  const numero = (titulo, p) => {
    const bloco = el("p", titulo);
    const ic = p && Number.isFinite(p.lo) && Number.isFinite(p.hi)
      ? `IC Monte Carlo 95%: ${pctPrecisao(p.lo)}–${pctPrecisao(p.hi)}`
      : p ? L.chance(p.valor) : "ainda não simulado";
    bloco.append(el("strong", p ? `${(p.valor * 100).toFixed(0)}%` : "–"), el("small", ic));
    return bloco;
  };
  $("placar").replaceChildren(numero("Chance de bater a meta", u?.p_meta), numero("Risco de ruína", u?.p_ruina));
  $("detalhe").replaceChildren();
  if (!u) return;
  if (u.versaoCfg !== (await versaoDe(estado.cfg)) ||
      (u.versaoExec && u.versaoExec !== (await versaoDe(estado.execucao)))) {
    $("detalhe").append(el("p", "Você mudou algo desde este cálculo. Simule de novo.", "erro"));
  }
  if (u.nenhuma) $("detalhe").append(el("p", "Nenhum plano fica dentro do risco que você aceita. Este é o de menor risco.", "erro"));
  const lista = el("ul");
  lista.append(...u.acoes.map((a) => el("li", a)));
  $("detalhe").append(el("h3", "O que fazer"), lista,
    el("p", `${u.opcoes.horizonte} meses, N* ${u.n}, modo ${u.opcoes.qualidade}, semente ${u.opcoes.semente}, ${u.segundos} s${u.convergiu === false ? " · convergência não atingida" : ""}.`, "nota"));

  if (u.estabilidade) {
    const variacoes = Object.values(u.estabilidade.variacao || {}).filter(Number.isFinite);
    const maior = variacoes.length ? Math.max(...variacoes) : null;
    const aceito = maior != null && maior < u.estabilidade.tol_prob;
    const prova = el("details");
    const listaProva = el("ul");
    listaProva.append(
      el("li", `Convergência adaptativa: ${u.convergiu ? "atingida" : "não atingida"} em N*=${u.n}.`),
      el("li", `Prova de estabilidade continuou até N=${u.estabilidade.n_final}; maior variação observada nas probabilidades: ${pctPrecisao(maior)}; tolerância: ${pctPrecisao(u.estabilidade.tol_prob)} (${aceito ? "dentro" : "fora"}).`),
      el("li", `Amostras: triagem ${u.amostragem?.n_triagem ?? "–"}, sensibilidade ${u.amostragem?.n_ese ?? "–"}, crédito ${u.amostragem?.n_credito ?? "–"}.`),
    );
    prova.append(el("summary", "Precisão e estabilidade do cálculo"), listaProva,
      el("p", "Essas verificações medem erro e estabilidade das simulações sob as premissas escolhidas. Não demonstram que as premissas ou previsões correspondem ao mundo real.", "nota"));
    $("detalhe").append(prova);
  }

  if (u.marcos?.length) {
    const plano = el("details");
    const resumo = el("summary", "Plano de acompanhamento e projeções");
    const alocacao = Object.entries(u.investimento?.fracoes || {})
      .map(([fonte, parte]) => `${L.FONTES[fonte] || fonte}: ${Math.round(parte * 100)}%`)
      .join("; ");
    plano.append(resumo,
      el("p", `Repita a divisão do tempo de projeto (${alocacao || "sem novas fontes"}) e as ações acima. No fechamento de cada semana, compare caixa e dívida reais com a faixa simulada; se sair dela ou mudar uma premissa, atualize os dados e simule novamente. O motor mantém a política escolhida durante o horizonte; não otimiza uma ação diferente para cada semana.`),
      tabela(["Marco", "Caixa P50 (P5–P95)", "Dívida P50 (P5–P95)"],
        u.marcos.map((m) => [
          m.data ? `${m.periodo} · ${m.data}` : m.periodo,
          faixa(m.caixa), faixa(m.divida),
        ])),
      el("p", "P50 é mediana das trajetórias; P5–P95 mostra a variação simulada, não intervalo de confiança. Chance de meta continua sendo a do horizonte total, não de cada semana.", "nota"));
    $("detalhe").append(plano);
  }

  const marketing = u.marketing?.linhas || [];
  if (marketing.length || u.credito?.opcoes?.length) {
    const investimentos = el("details");
    investimentos.append(el("summary", "Onde pôr esforço/verba e o que evitar"),
      el("p", "“Investir” aqui significa tempo de projeto, divulgação e opções de crédito testadas pelo simulador; não inclui carteira de investimentos financeiros."));
    if (marketing.length) {
      investimentos.append(el("h4", "Divulgação"));
      if (u.marketing.mix_trocado) {
        investimentos.append(el("p", "A comparação de marketing usou outro mix de trabalho, pois o mix recomendado não aceita divulgação. Compare como cenário, não como previsão direta da política escolhida.", "nota"));
      } else {
        const semVerba = u.investimento?.marketing_total === 0
          ? " O modelo não apoia ampliar a verba dentro desta grade."
          : "";
        investimentos.append(el("p", `A linha marcada é a verba da política recomendada (${L.reais(u.investimento?.marketing_total)}). As demais linhas variam só essa verba; restante fica fixo.${semVerba}`, "nota"));
      }
      investimentos.append(tabela(["Verba total", "P(meta)", "P(ruína)", "Gasto médio"],
        marketing.map((m) => [
          `${L.reais(m.marketing_total)}${m.marketing_total === u.investimento?.marketing_total ? " · escolhida" : ""}`,
          percentual(m.p_meta), percentual(m.p_ruina), L.reais(m.gasto_medio),
        ])));
    }
    if (u.credito?.opcoes?.length) {
      investimentos.append(el("h4", "Falta de caixa no vencimento"));
      investimentos.append(el("p", "Comparação troca apenas o tipo de crédito, mantendo o restante do plano. Não é recomendação de investimento.", "nota"));
      investimentos.append(tabela(["Opção", "Juros P50", "CET/mês", "P(meta)", "P(ruína)"],
        u.credito.opcoes.map((c) => [
          `${L.CREDITOS[c.credito] || c.credito}${c.credito === u.investimento?.credito_dia25 ? " · escolhida" : ""}`,
          L.reais(c.custo_juros?.p50),
          c.cet_am == null ? "–" : `${(c.cet_am * 100).toFixed(1)}%`,
          percentual(c.p_meta), percentual(c.p_ruina),
        ])));
    }
    $("detalhe").append(investimentos);
  }

  if (u.cauteloso) {
    const prudente = el("details");
    const cab = el("summary", `Melhor opção prudente: meta ${percentual(u.cauteloso.p_meta)}, ruína ${percentual(u.cauteloso.p_ruina)}`);
    const acoes = el("ul");
    acoes.append(...u.cauteloso.acoes.map((a) => el("li", a)));
    prudente.append(cab, acoes);
    $("detalhe").append(prudente);
  }

  if (u.incertezas?.length) {
    const incertezas = el("details");
    const itens = el("ul");
    for (const x of u.incertezas) {
      const pMeta = Number.isFinite(x.dif_p_meta) ? `${x.dif_p_meta >= 0 ? "+" : ""}${(x.dif_p_meta * 100).toFixed(1)} p.p. em P(meta)` : "";
      const pRuina = Number.isFinite(x.dif_p_ruina) ? `${x.dif_p_ruina >= 0 ? "+" : ""}${(x.dif_p_ruina * 100).toFixed(1)} p.p. em P(ruína)` : "";
      const divida = Number.isFinite(x.dif_divida_max_p50)
        ? `${x.dif_divida_max_p50 >= 0 ? "+" : ""}${L.reais(x.dif_divida_max_p50)} em dívida máx. P50` : "";
      const detectaveis = [
        x.detectavel_p_meta && "P(meta)",
        x.detectavel_p_ruina && "P(ruína)",
        x.detectavel_divida_max_p50 && "dívida máxima",
      ].filter(Boolean);
      const detectabilidade = detectaveis.length
        ? `diferença detectável em ${detectaveis.join(", ")}`
        : "diferenças não separadas do ruído da simulação";
      itens.append(el("li", `${nomeDe(x.parametro)}: ${[pMeta, pRuina, divida, detectabilidade].filter(Boolean).join("; ")}.`));
    }
    incertezas.append(el("summary", "Premissas que mais alteram o resultado"), itens,
      el("p", "Diferenças comparam valores baixos e altos da premissa dentro do modelo; não medem a probabilidade de a premissa estar correta.", "nota"));
    $("detalhe").append(incertezas);
  }

  const anterior = estado.historico.at(-2);
  if (anterior) {
    $("detalhe").append(el("p", `Antes: meta ${(anterior.p_meta.valor * 100).toFixed(0)}%, ruína ${(anterior.p_ruina.valor * 100).toFixed(0)}% (${anterior.opcoes.horizonte} meses).`, "nota"));
  }
}

// ---------- conversa ----------
const textos = {};
const arquivo = async (n) => (textos[n] ||= await (await fetch(n)).text());

async function contexto() {
  return [
    await arquivo("conhecimento.md"),
    $("com-codigo").checked ? `\n# Código-fonte do modelo\n${await arquivo("codigo.txt")}` : "",
    ...Object.entries(base.docs).map(([n, t]) => `\n# Documento do usuário: ${n}\n${t}`),
    `\n# Nomes em português\n${JSON.stringify(Object.fromEntries(nomes))}`,
    `\n# Estado atual\n${L.listar(estado.cfg, estado.execucao)}`,
    `\n# Último resultado\n${estado.ultimo ? JSON.stringify(estado.ultimo) : "nenhum"}`,
  ].join("\n");
}

function falar(quem, conteudo) {
  const d = el("div", conteudo, quem);
  $("falas").append(d);
  d.scrollIntoView({ block: "nearest" });
  return d;
}

function mostrarProposta(ops) {
  const caixa = falar("proposta", null);
  let previa;
  try {
    previa = L.aplicarOps(estado.cfg, estado.execucao, ops);
  } catch (e) {
    caixa.append(el("strong", "Proposta recusada"), el("p", `${e.message} Nada mudou.`));
    return;
  }
  const lista = el("dl");
  for (const l of previa.linhas) {
    const rotulo = l.embutido ? nomeDe(l.embutido) : l.chave && l.antes !== "(não existia)" ? nomeDe(l.chave) : l.rotulo;
    lista.append(el("dt", rotulo), el("dd", l.antes, "antes"), el("dd", l.depois, "depois"));
  }
  if (previa.simular) lista.append(el("dt", "Rodar a simulação"));
  const botao = el("button", !previa.linhas.length ? "Simular" : previa.simular ? "Aplicar e simular" : "Aplicar");
  botao.type = "button";
  const situacao = el("p", "Nada muda até você tocar no botão.", "nota");
  botao.addEventListener("click", () => {
    botao.disabled = true;
    try {
      const r = operar(ops);
      desenhar();
      situacao.textContent = r.linhas.length ? "Aplicado." : "Simulando.";
      if (r.simular) { mostrarAba("painel"); rodar(); }
    } catch (e) {
      situacao.textContent = `Não apliquei: ${e.message}`;
    }
  });
  caixa.append(el("strong", "Mudanças propostas"), lista, botao, situacao);
  caixa.scrollIntoView({ block: "nearest" });
}

const REVISAO_INTERNA = new Set([
  "mixes", "grade_politicas", "estudo", "passo_demanda_dias", "fase_mensal",
]);
const ROTULOS_ITEM = {
  nome: "Nome", ativo: "Ativo", min: "Valor mínimo (R$)", moda: "Valor provável (R$)",
  max: "Valor máximo (R$)", prob: "Chance (fração 0–1)", inicio: "Mês de início",
  duracao: "Duração (meses; 0 = até o fim)", rampa: "Meses até valor cheio",
  horas: "Horas por semana", juros: "Juros ao mês (fração)", meta: "Conta para a meta",
};

function camposItemRevisao(item) {
  const campos = ["nome", "ativo", "min", "moda", "max", "inicio", "duracao"];
  if (item.tipo === "renda") campos.push("prob", "rampa", "horas", "meta");
  if (item.tipo === "despesa") campos.push("prob", "rampa", "horas");
  if (item.tipo === "divida") campos.push("prob", "horas", "juros");
  if (item.tipo === "imprevisto") campos.push("prob");
  return campos;
}

function filaRevisao() {
  const fila = [];
  const vistos = new Set();
  for (const grupo of base.rotulos.grupos) {
    for (const [chave, rotulo] of grupo.campos) {
      const raiz = chave.replace(/^(param|duvida):/, "").split(".")[0];
      if (REVISAO_INTERNA.has(raiz)) continue;
      const campos = L.camposConfig(estado.cfg, chave).filter((f) => !vistos.has(f.chave));
      if (!campos.length) continue;
      campos.forEach((f) => vistos.add(f.chave));
      fila.push({
        tipo: "premissa", grupo: grupo.nome, rotulo,
        chaves: campos.map((f) => f.chave),
      });
    }
  }
  for (const item of base.rotulos.itens) {
    fila.push({ tipo: "embutido", id: item.id, rotulo: item.nome });
  }
  for (const item of estado.cfg.blocos || []) {
    fila.push({ tipo: "item", id: item.id, rotulo: item.nome, categoria: L.TIPOS[item.tipo] });
  }
  fila.push({ tipo: "execucao", rotulo: "Opções da simulação" });
  return fila;
}

function campoDeRevisao(form, f, rotulo) {
  const linha = entradaDe(f, rotulo);
  form.append(linha);
  return linha.querySelector("[data-chave]");
}

function itensDaPergunta(pergunta) {
  if (pergunta.tipo !== "premissa" || !pergunta.chaves.length) return [];
  const itens = pergunta.chaves.map((chave) => L.itemDaChave(base.rotulos, chave)).filter(Boolean);
  return [...new Map(itens.map((item) => [item.id, item])).values()];
}

function cancelarRevisao() {
  if (!revisao) return;
  revisao = null;
  $("perguntar").hidden = false;
  $("revisar-premissas").disabled = false;
  falar("modelo", "Revisão cancelada. Alterações já confirmadas continuam salvas; nenhuma simulação foi iniciada.");
}

function concluirRevisao() {
  revisao = null;
  $("perguntar").hidden = false;
  $("revisar-premissas").disabled = false;
  falar("modelo", "Revisão concluída. Vou simular com os valores confirmados.");
  mostrarAba("painel");
  rodar();
}

function pularRevisao() {
  falar("modelo", "Valores já salvos mantidos; ajustes ainda não confirmados descartados. Iniciando simulação.");
  concluirRevisao();
}

function renderizarPerguntaRevisao() {
  if (!revisao) return;
  const { fila, indice } = revisao;
  const pergunta = fila[indice];
  if (!pergunta) return concluirRevisao();
  const itensRelacionados = itensDaPergunta(pergunta);
  const card = falar("revisao", null);
  card.append(
    el("strong", `Revisão ${indice + 1} de ${fila.length} · ${pergunta.grupo || pergunta.categoria || "Dados do plano"}`),
    el("p", `Vamos confirmar “${pergunta.rotulo}”. Confira os valores abaixo; ajuste o que mudou e avance. Essa revisão é local e não envia seus dados à IA.`),
  );
  const form = el("form");
  const controles = [];
  if (itensRelacionados.length) {
    form.append(el("p", "Retirar variável! desliga o item relacionado inteiro, não só este campo. Os valores ficam guardados para reativar depois.", "nota"));
    const retirados = itensRelacionados.filter((item) => estado.cfg.desligados.includes(item.id));
    if (retirados.length) {
      form.append(el("p", `Já retirado: ${retirados.map((item) => item.nome).join(", ")}.`, "nota"));
    }
  }
  if (pergunta.tipo === "premissa") {
    for (const chave of pergunta.chaves) {
      const f = L.camposConfig(estado.cfg, chave)[0];
      if (!f) continue;
      const rotulo = [nomeDe(f.chave), unidadeDe(f.chave)].filter(Boolean).join(" · ");
      controles.push(campoDeRevisao(form, f, rotulo));
    }
    if (pergunta.chaves.some((chave) => Array.isArray(L.camposConfig(estado.cfg, chave)[0]?.valor))) {
      form.append(el("p", "Listas aparecem em JSON; pode mantê-las como estão.", "nota"));
    }
  } else if (pergunta.tipo === "embutido") {
    const ativo = !estado.cfg.desligados.includes(pergunta.id);
    const rotulo = el("label", `${pergunta.rotulo}: usar neste cenário`);
    const controle = el("input");
    controle.type = "checkbox";
    controle.checked = ativo;
    controle.dataset.embutido = pergunta.id;
    rotulo.className = "caixa";
    rotulo.prepend(controle);
    form.append(rotulo);
    controles.push(controle);
  } else if (pergunta.tipo === "item") {
    const item = estado.cfg.blocos.find((x) => x.id === pergunta.id);
    if (!item) return cancelarRevisao();
    for (const campo of camposItemRevisao(item)) {
      const fake = { chave: `item:${item.id}:${campo}`, valor: item[campo], spec: null };
      const controle = campoDeRevisao(form, fake, ROTULOS_ITEM[campo]);
      controle.dataset.itemId = item.id;
      controle.dataset.itemCampo = campo;
      controles.push(controle);
    }
    if (item.tipo === "divida") {
      form.append(el("p", "Em dívida, mínimo/provável/máximo representam saldo devedor; juros são fração ao mês.", "nota"));
    }
  } else {
    const entrada = (campo, titulo, valor, tipo = "number") => {
      const rotulo = el("label", titulo);
      const controle = el("input");
      controle.type = tipo;
      controle.dataset.execucao = campo;
      if (tipo === "number") {
        controle.step = "any";
        controle.inputMode = "decimal";
      }
      controle.value = valor == null ? "" : valor;
      rotulo.append(controle);
      form.append(rotulo);
      controles.push(controle);
    };
    entrada("horizonte", "Horizonte (meses)", estado.execucao.horizonte);
    entrada("semente", "Semente da simulação", estado.execucao.semente);
    entrada("n", "Número fixo de simulações (vazio = automático)", estado.execucao.n);
    const modo = estado.execucao.qualidade || (estado.execucao.rapido ? "rapida" : "padrao");
    const linha = el("label", "Precisão");
    const controle = el("select");
    controle.dataset.execucao = "qualidade";
    controle.append(
      new Option("Rápida — exploração", "rapida"),
      new Option("Padrão — adaptativa até 20 mil", "padrao"),
      new Option("Reforçada — amostras maiores, mais demorada", "reforcada"),
    );
    controle.value = modo;
    linha.append(controle);
    form.append(linha);
    controles.push(...form.querySelectorAll("[data-execucao]"));
    form.append(el("p", "A precisão reforçada aumenta triagem, análises e teto adaptativo para 50 mil; só reduz erro Monte Carlo, não incerteza das premissas.", "nota"));
  }

  const erro = el("p", "", "erro");
  erro.setAttribute("role", "alert");
  const avancar = el("button", indice + 1 === fila.length ? "Confirmar e simular" : "Confirmar e próxima");
  avancar.type = "submit";
  const sair = el("button", "Sair sem simular", "secundario");
  sair.type = "button";
  sair.addEventListener("click", cancelarRevisao);
  const retirar = itensRelacionados
    .filter((item) => !estado.cfg.desligados.includes(item.id))
    .map((item) => {
      const botao = el("button", `Retirar variável! · ${item.nome}`, "secundario");
      botao.type = "button";
      botao.addEventListener("click", () => {
        try {
          const ops = controles.filter((c) => c.dataset.chave && c.mudou()).map((c) => ({
            op: "parametro", chave: c.dataset.chave, valor: c.ler(),
          }));
          operar([...ops, { op: "ativar", id: item.id, ativo: false }]);
          desenhar();
          falar("modelo", `Retirei “${item.nome}” da simulação. Os valores ficam guardados e podem ser reativados na etapa de itens.`);
          revisao.indice++;
          renderizarPerguntaRevisao();
        } catch (e) {
          erro.textContent = `Não retirei. ${e.message}`;
        }
      });
      return botao;
    });
  const botoes = el("div", null, "linha");
  botoes.append(avancar, ...retirar, sair);
  form.append(erro, botoes);
  form.addEventListener("submit", (evento) => {
    evento.preventDefault();
    try {
      if (pergunta.tipo === "premissa") {
        const ops = controles.filter((c) => c.mudou()).map((c) => ({
          op: "parametro", chave: c.dataset.chave, valor: c.ler(),
        }));
        if (ops.length) operar(ops);
      } else if (pergunta.tipo === "embutido") {
        const controle = controles[0];
        const ativo = !estado.cfg.desligados.includes(pergunta.id);
        if (controle.checked !== ativo) operar([{ op: "ativar", id: pergunta.id, ativo: controle.checked }]);
      } else if (pergunta.tipo === "item") {
        const campos = Object.fromEntries(controles
          .filter((c) => c.mudou())
          .map((c) => [c.dataset.itemCampo, c.ler()]));
        if (Object.keys(campos).length) operar([{ op: "editar", id: pergunta.id, campos }]);
      } else {
        const dados = Object.fromEntries(controles.map((c) => [c.dataset.execucao, c.value]));
        const qualidade = dados.qualidade;
        const n = dados.n.trim() === "" ? null : Number(dados.n);
        operar([{
          op: "execucao",
          campos: {
            horizonte: Number(dados.horizonte), semente: Number(dados.semente),
            n, qualidade, rapido: qualidade === "rapida",
          },
        }]);
      }
      desenhar();
      falar("modelo", `Anotado: ${pergunta.rotulo}.`);
      revisao.indice++;
      renderizarPerguntaRevisao();
    } catch (e) {
      erro.textContent = `Não salvei. ${e.message}`;
    }
  });
  card.append(form);
}

function iniciarRevisao() {
  if (revisao) return;
  const fila = filaRevisao();
  revisao = { fila, indice: 0 };
  $("perguntar").hidden = true;
  $("revisar-premissas").disabled = true;
  mostrarAba("conversa");
  const totalCampos = fila.reduce((n, q) => {
    if (q.chaves) return n + q.chaves.length;
    if (q.tipo === "item") {
      const item = estado.cfg.blocos.find((x) => x.id === q.id);
      return n + (item ? camposItemRevisao(item).length : 0);
    }
    return n + (q.tipo === "execucao" ? 4 : 1);
  }, 0);
  const intro = falar("modelo", null);
  intro.append(
    el("strong", "Revisão antes da simulação"),
    el("p", `Vou percorrer ${fila.length} tópicos e até ${totalCampos} valores de renda, custos, prazos, riscos, itens ativos e opções do cálculo. Ajustes ficam salvos neste aparelho. Grade interna de políticas não entra na revisão.`),
  );
  const pular = el("button", "Manter valores salvos e simular");
  pular.type = "button";
  pular.addEventListener("click", pularRevisao);
  intro.append(pular);
  renderizarPerguntaRevisao();
}

async function chamarModelo(mensagens) {
  const resp = await fetch("https://openrouter.ai/api/v1/chat/completions", {
    method: "POST",
    headers: { Authorization: `Bearer ${estado.chave}`, "Content-Type": "application/json" },
    body: JSON.stringify(L.montarRequisicao($("modelo").value.trim() || L.MODELO_PADRAO, mensagens, $("max-tokens").value)),
  });
  const json = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(json.error?.message || `erro ${resp.status}`);
  return L.lerResposta(json);
}

async function perguntar(evento) {
  evento.preventDefault();
  const pergunta = $("pergunta").value.trim();
  if (!estado.chave) {
    mostrarAba("conta");
    $("estado-chave").textContent = "Informe sua chave do OpenRouter para conversar.";
    return;
  }
  if (!pergunta) return;
  $("enviar").disabled = true;
  $("uso").textContent = "Pensando…";
  falar("eu", pergunta);
  let custo = 0;
  try {
    const mensagens = [{ role: "system", content: await contexto() }, ...conversa.slice(-8), { role: "user", content: pergunta }];
    let r;
    for (let volta = 0; volta < 3; volta++) {
      r = await chamarModelo(mensagens);
      custo += r.uso?.cost || 0;
      if (!r.listar || r.ops.length) break;
      mensagens.push(r.mensagem, ...r.mensagem.tool_calls.map((c) => ({
        role: "tool", tool_call_id: c.id, content: L.listar(estado.cfg, estado.execucao),
      })));
    }
    if (r.texto) falar("modelo", r.texto);
    conversa.push({ role: "user", content: pergunta }, { role: "assistant", content: r.texto || `Propus: ${JSON.stringify(r.ops)}` });
    if (r.ops.length) mostrarProposta(r.ops);
    $("pergunta").value = "";
    $("uso").textContent = custo ? `Custo desta resposta: US$ ${custo.toFixed(4)}.` : "";
  } catch (e) {
    $("uso").textContent = "";
    falar("modelo", `Falha: ${e.message}`);
  }
  $("enviar").disabled = false;
}

// ---------- geral ----------
const lerN = () => ($("n").value === "" ? null : Number($("n").value));

function aconselharN() {
  const qualidade = estado.execucao.qualidade || (estado.execucao.rapido ? "rapida" : "padrao");
  const baseN = L.conselhoN(lerN(), estado.ultimo?.p_meta?.valor ?? 0.5);
  $("conselho-n").textContent = qualidade !== "reforcada" ? baseN
    : `${lerN() === null
      ? "N automático: convergência até 50.000."
      : baseN} Triagem 5.000, análises maiores e checagem de estabilidade ampliada; demora mais.`;
}
function desenhar() {
  desenharNumeros();
  desenharItens();
  desenharPremissas();
  $("horizonte").value = estado.execucao.horizonte;
  $("precisao").value = estado.execucao.qualidade || (estado.execucao.rapido ? "rapida" : "padrao");
  $("n").value = estado.execucao.n ?? "";
  aconselharN();
  desenharResultado();
}

function mostrarAba(nome) {
  for (const b of document.querySelectorAll("nav button")) {
    if (b.dataset.aba === nome) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
    $(`aba-${b.dataset.aba}`).hidden = b.dataset.aba !== nome;
  }
  if (nome === "premissas") desenharPremissas();
  if (nome === "painel") desenhar();
  window.scrollTo(0, 0);
}

const estadoChave = () => ($("estado-chave").textContent = estado.chave ? "Há uma chave guardada (cifrada)." : "Nenhuma chave guardada.");

function exportar() {
  if (!confirm("O arquivo exportado fica em texto aberto, sem senha, com seus dados. Guarde em lugar seguro. Exportar?")) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify({ cfg: estado.cfg, execucao: estado.execucao }, null, 1)], { type: "application/json" }));
  const a = el("a");
  a.href = url;
  a.download = "meu-plano.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

$("abrir").addEventListener("submit", abrirPorSenha);
document.querySelector("nav").addEventListener("click", (e) => e.target.dataset.aba && mostrarAba(e.target.dataset.aba));
$("rodar").addEventListener("click", rodar);
$("cancelar").addEventListener("click", () => {
  trabalhador?.terminate();
  trabalhador = null;
  ocupado?.();
});
$("horizonte").addEventListener("change", () => operar([{ op: "execucao", campos: { horizonte: Number($("horizonte").value) } }]));
$("precisao").addEventListener("change", () => {
  const qualidade = $("precisao").value;
  operar([{ op: "execucao", campos: { qualidade, rapido: qualidade === "rapida" } }]);
  aconselharN();
});
$("n").addEventListener("input", aconselharN);
$("n").addEventListener("change", () => {
  const n = lerN();
  if (n === null || (Number.isInteger(n) && n >= 200 && n <= 100000)) operar([{ op: "execucao", campos: { n } }]);
});
$("revisar-premissas").addEventListener("click", iniciarRevisao);
$("novo").addEventListener("click", () => editar(null));
$("form-item").addEventListener("submit", salvarItem);
campo("tipo").addEventListener("change", ajustarEditor);
$("fechar").addEventListener("click", () => $("editor").close());
$("duplicar").addEventListener("click", () => tentarNoEditor([{ op: "duplicar", id: editando }]));
$("excluir").addEventListener("click", () => confirm("Excluir este item?") && tentarNoEditor([{ op: "remover", id: editando }]));
$("busca").addEventListener("input", desenharPremissas);
$("perguntar").addEventListener("submit", perguntar);
$("modelo").addEventListener("change", () => { estado = { ...estado, modelo: $("modelo").value }; gravar(); });
$("salvar-chave").addEventListener("click", () => {
  const chave = $("chave").value.trim();
  if (chave) { estado = { ...estado, chave }; gravar(); }
  $("chave").value = "";
  estadoChave();
});
$("remover-chave").addEventListener("click", () => { estado = { ...estado, chave: "" }; gravar(); estadoChave(); });
$("exportar").addEventListener("click", exportar);
$("reverter").addEventListener("click", async () => {
  if (!confirm("Descartar todas as suas mudanças e voltar à base publicada?")) return;
  estado = await estadoNovo(estado);
  gravar();
  avisar("");
  mostrarAba("painel");
});
$("travar").addEventListener("click", async () => { await gravacao; await esquecer(); location.reload(); });
$("apagar").addEventListener("click", async () => {
  if (!confirm("Apagar deste aparelho suas mudanças, a chave da IA e o acesso lembrado? Isso não pode ser desfeito.")) return;
  await gravacao;
  // inclui o que a versão anterior guardava em texto aberto
  Object.keys(localStorage).filter((k) => /^sim(2|web)\./.test(k)).forEach((k) => localStorage.removeItem(k));
  await esquecer();
  location.reload();
});
$("tema").addEventListener("click", () => {
  const escuro = (document.documentElement.dataset.tema || (matchMedia("(prefers-color-scheme: dark)").matches ? "escuro" : "claro")) === "escuro";
  document.documentElement.dataset.tema = escuro ? "claro" : "escuro";
  localStorage.setItem("simweb.tema", document.documentElement.dataset.tema);
});
tentarLembrado();
