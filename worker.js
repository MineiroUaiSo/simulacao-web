// Import dinâmico: o estático seria barrado pelo worker-src da página.
const BASE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";

let pronto;

async function iniciar() {
  postMessage({ tipo: "fase", texto: "Baixando o Python (só na primeira vez demora)…" });
  const { loadPyodide } = await import(BASE + "pyodide.mjs");
  const py = await loadPyodide({ indexURL: BASE });
  await py.loadPackage("numpy");
  const lista = await (await fetch("py/manifesto.json")).json();
  py.FS.mkdirTree("/app/simrenda");
  for (const nome of lista) {
    const codigo = await (await fetch("py/" + nome)).text();
    py.FS.writeFile("/app/" + nome, codigo);
  }
  py.runPython("import os, sys; os.chdir('/app'); sys.path.insert(0, '/app')");
  return py.pyimport("ponte");
}

onmessage = async ({ data }) => {
  const { id, acao, cfg, sets, opcoes } = data;
  try {
    pronto ||= iniciar();
    const ponte = await pronto;
    const avisar = (tipo, texto) => postMessage({ id, tipo, texto });
    const saida = acao === "validar"
      ? ponte.validar(cfg, JSON.stringify(sets))
      : ponte.executar(cfg, JSON.stringify(sets), JSON.stringify(opcoes), avisar);
    postMessage({ id, tipo: "fim", dados: JSON.parse(saida) });
  } catch (erro) {
    const linhas = String(erro.message || erro).trim().split("\n");
    postMessage({ id, tipo: "erro", texto: linhas.at(-1) });
  }
};
