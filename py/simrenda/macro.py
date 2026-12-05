from dataclasses import dataclass
import numpy as np
from simrenda.distribuicoes import _normal_cdf, _normal_ppf, amostrar_u
from simrenda.parametros import valor_fixo
_VARIAVEIS = ('ipca', 'selic', 'cambio', 'igpm')
_ANO_BASE = 2026
_ULTIMO_ANO_FOCUS = 2029
_MES_BASE = np.datetime64(f'{_ANO_BASE}-12')
_N_ANOS = 12
_N_MESES = 12 * (_N_ANOS - 1) + 1
_U_MIN = 1e-12
_cdf = np.vectorize(_normal_cdf, otypes=[float])

@dataclass(frozen=True)
class Macro:
    ipca_m: np.ndarray
    selic_m: np.ndarray
    selic_aa: np.ndarray
    selic_delta_m: np.ndarray
    cambio: np.ndarray
    cambio_tendencia: np.ndarray
    igpm_m: np.ndarray
    indice_precos: np.ndarray

def _spec(cfg, var, ano):
    return cfg['parametros'][f'macro_{var}_{min(ano, _ULTIMO_ANO_FOCUS)}']

def _escore_2026(spec, valor):
    v = spec['valores']
    bordas = (np.array([v['min'], v['max']]) - v['mediana']) / v['dp']
    baixo, alto = _cdf(bordas)
    posto = _cdf((valor - v['mediana']) / v['dp'])
    u = (posto - baixo) / (alto - baixo)
    return _normal_ppf(np.clip(u, _U_MIN, 1 - _U_MIN))

def _inovacoes(cfg, n, rng):
    forma = (_N_ANOS, n)
    if rng is None:
        return {var: np.zeros(forma) for var in _VARIAVEIS}

    def normal():
        return _normal_ppf(np.clip(rng.random(forma), _U_MIN, 1 - _U_MIN))
    fator = normal()
    saida = {}
    for var in _VARIAVEIS:
        carga = _spec(cfg, var, _ANO_BASE)['cargas'].get('macro', 0.0)
        saida[var] = carga * fator + np.sqrt(1 - carga ** 2) * normal()
    return saida

def _anuais(cfg, var, inicial, inovacao, rho):
    valores = np.empty_like(inovacao)
    valores[0] = inicial
    z = _escore_2026(_spec(cfg, var, _ANO_BASE), inicial)
    for i in range(1, _N_ANOS):
        z = rho * z + np.sqrt(1 - rho ** 2) * inovacao[i]
        spec = _spec(cfg, var, _ANO_BASE + i)
        valores[i] = amostrar_u(spec, _cdf(z))
    return valores

def _interpolar(anual, meses):
    ano, resto = np.divmod(meses, 12)
    proximo = np.minimum(ano + 1, len(anual) - 1)
    peso = (resto / 12)[:, None]
    return (anual[ano] * (1 - peso) + anual[proximo] * peso).T

def _por_ano_civil(anual, meses):
    return ((1 + anual[(meses + 11) // 12]) ** (1 / 12) - 1).T

def _ruido_cambio(cfg, n, meses, rng):
    if rng is None:
        return 1.0
    u = np.clip(rng.random((_N_MESES, n)), _U_MIN, 1 - _U_MIN)
    z = _normal_ppf(u)
    z[0] = 0.0
    return np.exp(valor_fixo(cfg, 'macro_cambio_ruido_mensal') * z[meses]).T

def _indice_precos(ipca_m, passos):
    mes = passos.data_ini.astype('datetime64[M]')
    um_dia = np.timedelta64(1, 'D')
    dias_mes = ((mes + 1).astype('datetime64[D]') - mes.astype('datetime64[D]')) / um_dia
    dias_passo = (passos.data_fim - passos.data_ini) / um_dia + 1
    fracao = np.where(passos.tipo == 'mes', 1.0, dias_passo / dias_mes)
    fator = (1 + ipca_m[:, :-1]) ** fracao[:-1]
    uns = np.ones((len(ipca_m), 1))
    return np.cumprod(np.hstack([uns, fator]), axis=1)

def _meses_dos_passos(passos):
    meses = (passos.data_ini.astype('datetime64[M]') - _MES_BASE).astype(int)
    if meses.min() < 0 or meses.max() >= _N_MESES:
        raise ValueError('passos fora do período dez/2026..dez/2037')
    return meses

def trajetorias(cfg, par, passos, rng):
    meses = _meses_dos_passos(passos)
    n = len(par[f'macro_ipca_{_ANO_BASE}'])
    rho = 0.0 if rng is None else valor_fixo(cfg, 'macro_ar1')
    inovacoes = _inovacoes(cfg, n, rng)
    anual = {var: _anuais(cfg, var, par[f'macro_{var}_{_ANO_BASE}'], inovacoes[var], rho) for var in _VARIAVEIS}
    selic_aa = _interpolar(anual['selic'], meses)
    selic_m = (1 + selic_aa) ** (1 / 12) - 1
    tendencia = _interpolar(anual['cambio'], meses)
    ipca_m = _por_ano_civil(anual['ipca'], meses)
    return Macro(ipca_m=ipca_m, selic_m=selic_m, selic_aa=selic_aa, selic_delta_m=selic_m - selic_m[:, :1], cambio=tendencia * _ruido_cambio(cfg, n, meses, rng), cambio_tendencia=tendencia, igpm_m=_por_ano_civil(anual['igpm'], meses), indice_precos=_indice_precos(ipca_m, passos))
