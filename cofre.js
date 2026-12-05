// AES-256-GCM com chave PBKDF2-SHA256. O mesmo módulo roda no navegador e no node.
export const ITERACOES = 600000;
const sub = globalThis.crypto.subtle;
const cod = new TextEncoder();

function paraB64(bytes) {
  let s = "";
  for (let i = 0; i < bytes.length; i += 32768) s += String.fromCharCode(...bytes.subarray(i, i + 32768));
  return btoa(s);
}
const deB64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
const aleatorio = (n) => globalThis.crypto.getRandomValues(new Uint8Array(n));

export const novoCabecalho = () => ({ v: 1, kdf: "PBKDF2-SHA256", iter: ITERACOES, salt: paraB64(aleatorio(16)) });

export async function derivar(senha, { salt, iter }) {
  if (!(iter >= ITERACOES)) throw new Error("Arquivo cifrado com proteção fraca.");
  const base = await sub.importKey("raw", cod.encode(senha.normalize("NFC")), "PBKDF2", false, ["deriveKey"]);
  return sub.deriveKey(
    { name: "PBKDF2", hash: "SHA-256", salt: deB64(salt), iterations: iter },
    base, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
}

export async function cifrar(chave, cabecalho, objeto) {
  const iv = aleatorio(12);
  const claro = cod.encode(JSON.stringify(objeto));
  const data = new Uint8Array(await sub.encrypt({ name: "AES-GCM", iv }, chave, claro));
  const { v, kdf, iter, salt } = cabecalho;
  return { v, kdf, iter, salt, iv: paraB64(iv), data: paraB64(data) };
}

export async function abrir(chave, caixa) {
  const claro = await sub.decrypt({ name: "AES-GCM", iv: deB64(caixa.iv) }, chave, deB64(caixa.data));
  return JSON.parse(new TextDecoder().decode(claro));
}

export async function fechar(senha, objeto) {
  const cabecalho = novoCabecalho();
  return cifrar(await derivar(senha, cabecalho), cabecalho, objeto);
}
