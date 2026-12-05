import math
import numpy as np
_Z90 = 1.2815515655446004
_Z95 = 1.6448536269514722
_EPS = 1e-12
_PONTOS_BETA = 4001
_LAMBDA_PERT = 4.0
_A = (-39.69683028665376, 220.9460984245205, -275.9285104469687, 138.357751867269, -30.66479806614716, 2.506628277459239)
_B = (-54.47609879822406, 161.5858368580409, -155.6989798598866, 66.80131188771972, -13.28068155288572, 1.0)
_C = (-0.007784894002430293, -0.3223964580411365, -2.400758277161838, -2.549732539343734, 4.374664141464968, 2.938163982698783)
_D = (0.007784695709041462, 0.3224671290700398, 2.445134137142996, 3.754408661907416, 1.0)
_CORTE = 0.02425

def _normal_ppf(p):
    p = np.clip(p, _EPS, 1 - _EPS)
    q = p - 0.5
    r = q * q
    centro = np.polyval(_A, r) * q / np.polyval(_B, r)
    t = np.sqrt(-2 * np.log(np.minimum(p, 1 - p)))
    cauda = np.polyval(_C, t) / np.polyval(_D, t)
    return np.where(np.abs(q) <= 0.5 - _CORTE, centro, np.where(q < 0, cauda, -cauda))

def _normal_cdf(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))

def _normal_truncada(u, media, dp, z_min, z_max):
    baixo, alto = (_normal_cdf(z_min), _normal_cdf(z_max))
    return media + dp * _normal_ppf(baixo + u * (alto - baixo))

def _fixo(v, u):
    return np.full(u.shape, float(v['valor']))

def _uniforme(v, u):
    return v['min'] + u * (v['max'] - v['min'])

def _bern(v, u):
    return (u < v['p']).astype(float)

def _tri(v, u):
    a, m, b = (v['min'], v['moda'], v['max'])
    if b == a:
        return np.full(u.shape, float(a))
    corte = (m - a) / (b - a)
    esquerda = a + np.sqrt(u * (b - a) * (m - a))
    direita = b - np.sqrt((1 - u) * (b - a) * (b - m))
    return np.where(u < corte, esquerda, direita)

def _pert(v, u):
    a, m, b = (v['min'], v['moda'], v['max'])
    if b == a:
        return np.full(u.shape, float(a))
    alfa = 1 + _LAMBDA_PERT * (m - a) / (b - a)
    beta = 1 + _LAMBDA_PERT * (b - m) / (b - a)
    x = np.linspace(0.0, 1.0, _PONTOS_BETA)
    densidade = x ** (alfa - 1) * (1 - x) ** (beta - 1)
    area = np.cumsum((densidade[1:] + densidade[:-1]) / 2)
    cdf = np.concatenate(([0.0], area / area[-1]))
    return a + (b - a) * np.interp(u, cdf, x)

def _ln_quantis(v, u):
    sigma = (math.log(v['p90']) - math.log(v['p10'])) / (2 * _Z90)
    return np.exp(math.log(v['p50']) + sigma * _normal_ppf(u))

def _ln_trunc(v, u):
    minimo, moda_, maximo = (v['min'], v['moda'], v['max'])
    s = (-_Z95 + math.sqrt(_Z95 ** 2 + 4 * math.log(maximo / moda_))) / 2
    mu = math.log(moda_) + s * s
    z_min = (math.log(minimo) - mu) / s if minimo > 0 else -math.inf
    z_max = (math.log(maximo) - mu) / s
    x = np.exp(_normal_truncada(u, mu, s, z_min, z_max))
    return np.clip(x, minimo, maximo)

def _normal_trunc(v, u):
    media, dp = (v['mediana'], v['dp'])
    x = _normal_truncada(u, media, dp, (v['min'] - media) / dp, (v['max'] - media) / dp)
    return np.clip(x, v['min'], v['max'])
_TIPOS = {'fixo': (_fixo, lambda v: v['valor']), 'tri': (_tri, lambda v: v['moda']), 'pert': (_pert, lambda v: v['moda']), 'ln_quantis': (_ln_quantis, lambda v: v['p50']), 'ln_trunc': (_ln_trunc, lambda v: v['moda']), 'normal_trunc': (_normal_trunc, lambda v: v['mediana']), 'bern': (_bern, lambda v: v['p']), 'uniforme': (_uniforme, lambda v: (v['min'] + v['max']) / 2)}

def _tipo(spec):
    if spec['dist'] not in _TIPOS:
        raise ValueError(f"distribuição não amostrável: {spec['dist']!r}")
    return _TIPOS[spec['dist']]

def amostrar_u(spec, u):
    amostrador, _ = _tipo(spec)
    u = np.asarray(u, dtype=float)
    return np.asarray(amostrador(spec['valores'], u), dtype=float)

def amostrar(spec, n, rng):
    return amostrar_u(spec, rng.random(n))

def moda(spec):
    _, central = _tipo(spec)
    return float(central(spec['valores']))

def _escore(carga, fatores, ruido):
    soma_quadrados = sum((c * c for c in carga.values()))
    if soma_quadrados > 1 + _EPS:
        raise ValueError(f'soma dos quadrados das cargas > 1: {carga}')
    comum = sum((c * fatores[nome] for nome, c in carga.items()))
    return comum + math.sqrt(max(0.0, 1 - soma_quadrados)) * ruido

def correlacionar(amostras, cargas, rng):
    com_carga = sorted((k for k in amostras if cargas.get(k)))
    saida = {k: v.copy() for k, v in amostras.items()}
    if not com_carga:
        return saida
    n = len(amostras[com_carga[0]])
    nomes = sorted({f for carga in cargas.values() for f in carga})
    fatores = {f: rng.standard_normal(n) for f in nomes}
    for chave in com_carga:
        escore = _escore(cargas[chave], fatores, rng.standard_normal(n))
        ordenado = np.sort(amostras[chave])
        saida[chave][np.argsort(escore, kind='stable')] = ordenado
    return saida

def poisson_inversa(u, taxa, k_max=60):
    u, taxa = np.broadcast_arrays(np.asarray(u, dtype=float), np.asarray(taxa, dtype=float))
    pmf = np.exp(-taxa)
    cdf = pmf.copy()
    contagem = np.zeros(u.shape, dtype=int)
    for k in range(1, k_max + 1):
        contagem += cdf < u
        pmf = pmf * taxa / k
        cdf = cdf + pmf
    return np.where(taxa > 0, contagem, 0)

def bernoulli(u, p):
    return np.asarray(u) < p
