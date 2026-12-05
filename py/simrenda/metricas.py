from types import SimpleNamespace
import numpy as np
Z95 = 1.96
N_MIN = 2000
N_MAX = 200000
LOTE = 1000
TOL_PROB = 0.01
TOL_REAIS = 250.0
RUINA_MAXIMA = 0.3
ALVO_PROVA = 20000
LOTES_DENTRO = 2
LOTES_MESMA_ESCOLHA = 3
CAMPOS = ('meta_atingida', 'ruina', 'divida_max', 'posicao_dia90', 'posicao_final', 'renda_extra_30d_dia90')
OPCIONAIS = ('horas_max_semana', 'primeiro_real_por_fonte')
PERCENTIS = {'renda_extra_30d_dia90': (10, 50, 90), 'divida_max': (50, 95), 'posicao_dia90': (5, 50, 95), 'posicao_final': (5, 50, 95)}
VIGIADOS = (('posicao_dia90', (5, 50, 95)), ('posicao_final', (5, 50, 95)), ('divida_max', (95,)))

def ic_proporcao(k: int, n: int) -> tuple[float, float, float]:
    if n <= 0:
        raise ValueError('n deve ser positivo')
    p = k / n
    z2 = Z95 * Z95
    centro = (p + z2 / (2 * n)) / (1 + z2 / n)
    meia = Z95 * np.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return (float(p), float(max(0.0, centro - meia)), float(min(1.0, centro + meia)))

def ic_percentil(x: np.ndarray, q: float) -> tuple[float, float, float]:
    ordenado = np.sort(np.asarray(x, dtype=float))
    n = ordenado.size
    if n == 0:
        raise ValueError('amostra vazia')
    meia = Z95 * np.sqrt(n * q * (1 - q))
    posto_lo = int(np.clip(np.floor(n * q - meia), 1, n))
    posto_hi = int(np.clip(np.ceil(n * q + meia), 1, n))
    return (float(np.quantile(ordenado, q)), float(ordenado[posto_lo - 1]), float(ordenado[posto_hi - 1]))

def ic_diferenca_pareada(a: np.ndarray, b: np.ndarray) -> tuple[float, float, float]:
    dif = np.asarray(a, dtype=float) - np.asarray(b, dtype=float)
    if dif.size < 2:
        raise ValueError('são necessárias ao menos 2 trajetórias')
    media = float(dif.mean())
    meia = float(Z95 * dif.std(ddof=1) / np.sqrt(dif.size))
    return (media, media - meia, media + meia)

def _proporcao(marcas) -> dict:
    p, lo, hi = ic_proporcao(int(np.count_nonzero(marcas)), len(marcas))
    return {'valor': p, 'lo': lo, 'hi': hi}

def _percentis(x, percentis) -> dict:
    saida = {}
    for pct in percentis:
        valor, lo, hi = ic_percentil(x, pct / 100)
        saida[f'p{pct}'] = valor
        saida[f'p{pct}_ic'] = [lo, hi]
    return saida

def _primeiro_real(dias) -> dict:
    dias = np.asarray(dias, dtype=float)
    finitos = dias[np.isfinite(dias)]
    p50, p90 = (float(v) for v in np.percentile(finitos, (50, 90))) if finitos.size else (None, None)
    return {'p50': p50, 'p90': p90, 'fracao_nunca': float(1 - finitos.size / dias.size)}

def resumir(res) -> dict:
    resumo = {'n': int(len(res.ruina)), 'p_meta': _proporcao(res.meta_atingida), 'p_ruina': _proporcao(res.ruina)}
    for campo, percentis in PERCENTIS.items():
        resumo[campo] = _percentis(getattr(res, campo), percentis)
    horas = getattr(res, 'horas_max_semana', None)
    if horas is not None:
        resumo['horas_max_semana'] = _percentis(horas, (50, 95))
    primeiro = getattr(res, 'primeiro_real_por_fonte', None)
    if primeiro:
        resumo['primeiro_real_por_fonte'] = {fonte: _primeiro_real(dias) for fonte, dias in primeiro.items()}
    return resumo

def meias_larguras(resumo: dict, tol_prob: float=TOL_PROB, tol_reais: float=TOL_REAIS) -> dict:
    saida = {}
    for nome in ('p_meta', 'p_ruina'):
        ic = resumo[nome]
        saida[nome] = ((ic['hi'] - ic['lo']) / 2, tol_prob)
    for campo, percentis in VIGIADOS:
        for pct in percentis:
            lo, hi = resumo[campo][f'p{pct}_ic']
            saida[f'{campo}_p{pct}'] = ((hi - lo) / 2, tol_reais)
    return saida

def escolher_padrao(resumos: dict, ruina_maxima: float=RUINA_MAXIMA) -> str:
    seguras = [k for k, r in resumos.items() if r['p_ruina']['hi'] <= ruina_maxima]
    if seguras:
        return max(seguras, key=lambda k: resumos[k]['p_meta']['valor'])
    return min(resumos, key=lambda k: resumos[k]['p_ruina']['valor'])

def _nomear(politicas) -> dict:
    if isinstance(politicas, dict):
        return dict(politicas)
    return {getattr(p, 'nome', str(p)): p for p in politicas}

def _semente_lote(semente: int, indice: int) -> int:
    return int(np.random.SeedSequence([semente, indice]).generate_state(1)[0])

def _extrair(res) -> dict:
    amostra = {c: np.asarray(getattr(res, c)) for c in CAMPOS}
    for campo in OPCIONAIS:
        if getattr(res, campo, None) is not None:
            amostra[campo] = getattr(res, campo)
    amostra['par'] = dict(getattr(res, 'par', {}))
    return amostra

def _juntar(partes: list):
    if isinstance(partes[0], dict):
        return {k: _juntar([p[k] for p in partes]) for k in partes[0]}
    if np.ndim(partes[0]) == 0:
        return partes[0]
    return np.concatenate(partes)

def _rodar_lote(cfg, politicas, nomes, semente, indice, horizonte_meses, lote, simulador, sobrescrever) -> dict:
    if simulador is None:
        from simrenda.motor import simular as simulador
    semente_lote = _semente_lote(semente, indice)
    return {nome: _extrair(simulador(cfg, politicas[nome], lote, semente_lote, horizonte_meses, sobrescrever=sobrescrever)) for nome in nomes}

def _registro(resumos, n, recomendada, tol_prob, tol_reais) -> dict:
    registro = {'n': n, 'recomendada': recomendada, 'politicas': {}}
    for nome, resumo in resumos.items():
        larguras = meias_larguras(resumo, tol_prob, tol_reais)
        estimativas = {'p_meta': resumo['p_meta']['valor'], 'p_ruina': resumo['p_ruina']['valor']}
        for campo, percentis in VIGIADOS:
            for pct in percentis:
                estimativas[f'{campo}_p{pct}'] = resumo[campo][f'p{pct}']
        registro['politicas'][nome] = {'estimativas': estimativas, 'meias_larguras': {k: hw for k, (hw, _) in larguras.items()}}
    registro['dentro'] = all((hw <= tol for r in resumos.values() for hw, tol in meias_larguras(r, tol_prob, tol_reais).values()))
    return registro

def _parou(historico: list, n_min: int) -> bool:
    if historico[-1]['n'] < n_min or len(historico) < LOTES_MESMA_ESCOLHA:
        return False
    dentro = all((h['dentro'] for h in historico[-LOTES_DENTRO:]))
    escolhas = {h['recomendada'] for h in historico[-LOTES_MESMA_ESCOLHA:]}
    return dentro and len(escolhas) == 1

def rodar_ate_convergir(cfg, politicas, semente, horizonte_meses, n_min=N_MIN, n_max=N_MAX, lote=LOTE, tol_prob=TOL_PROB, tol_reais=TOL_REAIS, escolher=None, sobrescrever=None, simulador=None) -> dict:
    if lote <= 0 or n_max < lote:
        raise ValueError('exige 0 < lote <= n_max')
    politicas = _nomear(politicas)
    escolher = escolher or escolher_padrao
    partes = {nome: [] for nome in politicas}
    historico, convergiu = ([], False)
    for indice in range(n_max // lote):
        novos = _rodar_lote(cfg, politicas, politicas, semente, indice, horizonte_meses, lote, simulador, sobrescrever)
        for nome, amostra in novos.items():
            partes[nome] = [_juntar(partes[nome] + [amostra])]
        amostras = {nome: p[0] for nome, p in partes.items()}
        resumos = {nome: resumir(SimpleNamespace(**a)) for nome, a in amostras.items()}
        historico.append(_registro(resumos, (indice + 1) * lote, escolher(resumos), tol_prob, tol_reais))
        convergiu = _parou(historico, n_min)
        if convergiu:
            break
    return {'n_estrela': historico[-1]['n'], 'convergiu': convergiu, 'recomendada': historico[-1]['recomendada'], 'historico': historico, 'resumos': resumos, 'amostras': amostras}

def _estimativas_prova(amostra: dict) -> dict:
    return {'p_meta': _proporcao(amostra['meta_atingida']), 'p_ruina': _proporcao(amostra['ruina'])}

def prova_estabilidade(cfg, politicas, resultado, semente, horizonte_meses, lote=LOTE, alvo_min=ALVO_PROVA, escolher=None, sobrescrever=None, simulador=None) -> dict:
    politicas = _nomear(politicas)
    escolher = escolher or escolher_padrao
    nomes = [resultado['recomendada']]
    outras = {k: v for k, v in resultado['resumos'].items() if k != nomes[0]}
    if outras:
        nomes.append(escolher(outras))
    n_estrela = resultado['n_estrela']
    alvo = max(2 * n_estrela, alvo_min)
    amostras = {k: resultado['amostras'][k] for k in nomes}
    base = {k: _estimativas_prova(a) for k, a in amostras.items()}
    curva = [{'n': n_estrela, 'politicas': base}]
    variacao = {k: {'p_meta': 0.0, 'p_ruina': 0.0} for k in nomes}
    for indice in range(n_estrela // lote, -(-alvo // lote)):
        novos = _rodar_lote(cfg, politicas, nomes, semente, indice, horizonte_meses, lote, simulador, sobrescrever)
        amostras = {k: _juntar([amostras[k], novos[k]]) for k in nomes}
        atual = {k: _estimativas_prova(a) for k, a in amostras.items()}
        curva.append({'n': (indice + 1) * lote, 'politicas': atual})
        for k in nomes:
            for metrica in variacao[k]:
                delta = abs(atual[k][metrica]['valor'] - base[k][metrica]['valor'])
                variacao[k][metrica] = max(variacao[k][metrica], delta)
    return {'n_estrela': n_estrela, 'n_final': curva[-1]['n'], 'politicas': nomes, 'curva': curva, 'variacao_max': variacao}

def _comparar(baixo, alto, estimar) -> tuple[float, bool]:
    va, lo_a, hi_a = estimar(baixo)
    vb, lo_b, hi_b = estimar(alto)
    combinada = np.hypot((hi_a - lo_a) / 2, (hi_b - lo_b) / 2)
    return (float(vb - va), bool(abs(vb - va) > 2 * combinada))

def _linha_tornado(nome, valores, metricas) -> dict:
    ordem = np.argsort(valores, kind='stable')
    k = len(ordem) // 5
    baixo, alto = (ordem[:k], ordem[-k:])

    def proporcao(x):
        return ic_proporcao(int(np.count_nonzero(x)), len(x))
    linha = {'parametro': nome}
    detectavel = False
    for chave, metrica, estimar in (('p_meta', 'meta', proporcao), ('p_ruina', 'ruina', proporcao), ('divida_max_p50', 'divida_max', lambda x: ic_percentil(x, 0.5))):
        x = np.asarray(metricas[metrica])
        linha[f'dif_{chave}'], passou = _comparar(x[baixo], x[alto], estimar)
        linha[f'detectavel_{chave}'] = passou
        detectavel = detectavel or passou
    linha['detectavel'] = detectavel
    return linha

def tornado(par: dict, metricas: dict, top: int=15) -> list[dict]:
    linhas = []
    for nome, valores in par.items():
        valores = np.asarray(valores)
        if valores.ndim != 1 or len(valores) < 5 or np.all(valores == valores[0]):
            continue
        linhas.append(_linha_tornado(nome, valores, metricas))
    linhas.sort(key=lambda x: (-abs(x['dif_p_meta']), -abs(x['dif_p_ruina']), x['parametro']))
    return linhas[:top]
