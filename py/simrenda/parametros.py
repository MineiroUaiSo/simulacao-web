import copy
import json
import numpy as np
from simrenda import blocos
from simrenda.distribuicoes import amostrar, correlacionar, moda
_TAGS = {'FATO', 'A', 'M', 'B', 'EST', 'VER'}
_CHAVES = {'fixo': ('valor',), 'tri': ('min', 'moda', 'max'), 'pert': ('min', 'moda', 'max'), 'ln_quantis': ('p10', 'p50', 'p90'), 'ln_trunc': ('min', 'moda', 'max'), 'normal_trunc': ('min', 'mediana', 'max', 'dp'), 'bern': ('p',), 'uniforme': ('min', 'max'), 'estrutura': ()}
_ORDEM = {'tri': ('min', 'moda', 'max'), 'pert': ('min', 'moda', 'max'), 'ln_trunc': ('min', 'moda', 'max'), 'normal_trunc': ('min', 'mediana', 'max'), 'ln_quantis': ('p10', 'p50', 'p90'), 'uniforme': ('min', 'max')}
_POSITIVA = {'ln_quantis': 'p10', 'ln_trunc': 'moda'}
_EPS = 1e-12

def _numero(x):
    return isinstance(x, (int, float)) and (not isinstance(x, bool))

def _exigir(condicao, ident, motivo):
    if not condicao:
        raise ValueError(f"parâmetro '{ident}': {motivo}")

def _validar_faixas(ident, dist, valores):
    for chave in _CHAVES[dist]:
        _exigir(chave in valores, ident, f'falta valores.{chave}')
        if dist != 'fixo':
            _exigir(_numero(valores[chave]), ident, f'{chave} não numérico')
    ordem = [valores[c] for c in _ORDEM.get(dist, ())]
    _exigir(ordem == sorted(ordem), ident, f'faixa fora de ordem {_ORDEM.get(dist)}: {ordem}')
    if dist == 'bern':
        _exigir(0 <= valores['p'] <= 1, ident, 'p fora de [0, 1]')
    if dist in _POSITIVA:
        chave = _POSITIVA[dist]
        _exigir(valores[chave] > 0, ident, f'{chave} deve ser positivo')

def _validar_parametro(ident, spec):
    _exigir(spec.get('id') == ident, ident, 'id difere da chave')
    _exigir(spec.get('dist') in _CHAVES, ident, 'dist desconhecida')
    _exigir(spec.get('tag') in _TAGS, ident, 'tag ausente ou inválida')
    fonte = spec.get('fonte')
    _exigir(isinstance(fonte, str) and fonte.strip(), ident, 'fonte vazia')
    valores = spec.get('valores')
    _exigir(isinstance(valores, dict), ident, 'valores ausente')
    _validar_faixas(ident, spec['dist'], valores)
    cargas = spec.get('cargas') or {}
    soma = sum((c * c for c in cargas.values()))
    _exigir(soma <= 1 + _EPS, ident, 'soma dos quadrados das cargas > 1')

def carregar(caminho):
    with open(caminho, encoding='utf-8') as arquivo:
        cfg = json.load(arquivo)
    for ident, spec in cfg['parametros'].items():
        _validar_parametro(ident, spec)
    for chave, item in cfg['duvidas'].items():
        if 'valor' not in item:
            raise ValueError(f"dúvida '{chave}': falta valor")
    blocos.validar(cfg)
    return cfg

def _amostravel(spec):
    if spec['dist'] == 'estrutura':
        return False
    return spec['dist'] != 'fixo' or _numero(spec['valores']['valor'])

def sortear_parametros(cfg, n, rng, deterministico=False):
    specs = {k: v for k, v in sorted(cfg['parametros'].items()) if _amostravel(v)}
    if deterministico:
        return {k: np.full(n, moda(v)) for k, v in specs.items()}
    amostras = {k: amostrar(v, n, rng) for k, v in specs.items()}
    cargas = {k: dict(sorted((v.get('cargas') or {}).items())) for k, v in specs.items()}
    return correlacionar(amostras, cargas, rng)

def duvida(cfg, chave):
    return cfg['duvidas'][chave]['valor']

def aplicar_duvida(cfg, chave, valor):
    if chave not in cfg['duvidas']:
        raise KeyError(chave)
    nova = copy.deepcopy(cfg)
    nova['duvidas'][chave]['valor'] = valor
    return nova

def _pericia(cfg, par):
    escolha = duvida(cfg, 'pericia_honorario_futuro')
    atual = par['pericia_honorario_futuro']
    if escolha == cfg['duvidas']['pericia_honorario_futuro'].get('valor_padrao', 'honorario_faixa'):
        return atual
    alternativas = estrutura(cfg, 'pericia_honorario_alternativas')
    if escolha not in alternativas:
        raise ValueError(f'pericia_honorario_futuro inválido: {escolha}')
    faixa = alternativas[escolha]
    if 'valor' in faixa:
        return np.full_like(atual, float(faixa['valor']))
    origem = cfg['parametros']['pericia_honorario_futuro']['valores']
    posto = (atual - origem['min']) / (origem['max'] - origem['min'])
    return faixa['min'] + posto * (faixa['max'] - faixa['min'])

def _burnout(cfg, par):
    modo = duvida(cfg, 'burnout_modo')
    if modo == 'so_base':
        return np.ones_like(par['m_fadiga'], dtype=float)
    if modo != 'base_mais_fadiga':
        raise ValueError(f'burnout_modo inválido: {modo}')
    return par['m_fadiga']

def aplicar_duvidas_numericas(cfg, par):
    novo = dict(par)
    for chave, item in cfg['duvidas'].items():
        if 'valor_padrao' not in item or chave not in par:
            continue
        if cfg['parametros'][chave]['dist'] == 'fixo':
            novo[chave] = np.full_like(par[chave], item['valor'], dtype=float)
        else:
            novo[chave] = par[chave] * (item['valor'] / item['valor_padrao'])
    if 'pericia_honorario_futuro' in par:
        novo['pericia_honorario_futuro'] = _pericia(cfg, par)
    if 'm_fadiga' in par:
        novo['m_fadiga'] = _burnout(cfg, par)
    return novo

def _valores_de(cfg, ident, dist):
    spec = cfg['parametros'][ident]
    _exigir(spec['dist'] == dist, ident, f'não é do tipo {dist}')
    return copy.deepcopy(spec['valores'])

def estrutura(cfg, ident):
    return _valores_de(cfg, ident, 'estrutura')

def valor_fixo(cfg, ident):
    return _valores_de(cfg, ident, 'fixo')['valor']
