import math
import re
import zlib
from dataclasses import dataclass
import numpy as np
TIPOS = ('renda', 'despesa', 'divida', 'imprevisto')
CHOQUES = {'saude': ('burnout_prob_aa', 'afastamento_prob_aa'), 'pagador': ('atraso_pagador_prob_aa', 'perda_escala_prob_aa'), 'gasto_inesperado': ('despesa_inesperada_taxa_aa',), 'entrada_inesperada': ('entrada_inesperada_taxa_aa',)}
DESPESAS = ('aluguel', 'parcela_familiar', 'contas', 'gasolina', 'cartao', 'outro_custo')
RENDAS = ('plantao_base', 'outro_renda', 'outro_ajuda', 'tele', 'at', 'viab', 'dev', 'pericia', 'prod', 'prep', 'outro_tele', 'extra')
DESLIGAVEIS = RENDAS + DESPESAS + tuple(CHOQUES)
_FAIXAS = {'min': (0, 1000000000.0), 'moda': (0, 1000000000.0), 'max': (0, 1000000000.0), 'prob': (0, 1), 'inicio': (1, 600), 'duracao': (0, 600), 'rampa': (0, 120), 'horas': (0, 120), 'juros': (0, 1)}
_INTEIROS = ('inicio', 'duracao', 'rampa')
_CAMPOS = ('id', 'tipo', 'nome', 'ativo', 'meta', *_FAIXAS)
_DIA = {'renda': 15, 'despesa': 10, 'divida': 10, 'imprevisto': 10}
_COLUNA = {'renda': 'renda_outras', 'despesa': 'essenciais', 'divida': 'essenciais', 'imprevisto': 'cartao'}

def _exigir(condicao, motivo):
    if not condicao:
        raise ValueError(motivo)

def _validar_item(b):
    _exigir(isinstance(b, dict) and set(b) == set(_CAMPOS), 'item: campos esperados ' + ', '.join(_CAMPOS))
    _exigir(isinstance(b['id'], str) and re.fullmatch('[a-z0-9_-]{1,40}', b['id']), 'item: id inválido')
    nome = b['nome']
    _exigir(isinstance(nome, str) and 0 < len(nome.strip()) <= 60, 'item: nome deve ter de 1 a 60 letras')
    _exigir(b['tipo'] in TIPOS, f"item '{nome}': tipo inválido")
    for campo in ('ativo', 'meta'):
        _exigir(isinstance(b[campo], bool), f"item '{nome}': {campo} inválido")
    for campo, (menor, maior) in _FAIXAS.items():
        v = b[campo]
        _exigir(isinstance(v, (int, float)) and (not isinstance(v, bool)) and math.isfinite(v) and (menor <= v <= maior), f"item '{nome}': {campo} fora de {menor} a {maior}")
        _exigir(campo not in _INTEIROS or v == int(v), f"item '{nome}': {campo} deve ser inteiro")
    _exigir(b['min'] <= b['moda'] <= b['max'], f"item '{nome}': use mínimo ≤ provável ≤ máximo")
    _exigir(b['tipo'] != 'divida' or b['duracao'] >= 1, f"item '{nome}': dívida precisa do número de parcelas")

def validar(cfg):
    itens = cfg.get('blocos', [])
    _exigir(isinstance(itens, list) and len(itens) <= 100, 'itens: lista com até 100')
    for b in itens:
        _validar_item(b)
    _exigir(len({b['id'] for b in itens}) == len(itens), 'itens: id repetido')
    fora = cfg.get('desligados', [])
    _exigir(isinstance(fora, list) and all((x in DESLIGAVEIS for x in fora)), f"desligados: aceitos {', '.join(DESLIGAVEIS)}")

def desligados(cfg) -> frozenset:
    return frozenset(cfg.get('desligados', ()))

def zerar_choques(cfg, par) -> dict:
    fora = desligados(cfg)
    zeros = {chave: np.zeros_like(par[chave], dtype=float) for nome, chaves in CHOQUES.items() if nome in fora for chave in chaves}
    return {**par, **zeros} if zeros else par

@dataclass
class Efeitos:
    horas: np.ndarray
    meta: np.ndarray

def _triangular(u, b):
    a, c, d = (float(b['min']), float(b['moda']), float(b['max']))
    if d <= a:
        return np.full(u.shape, a)
    corte = (c - a) / (d - a)
    return np.where(u < corte, a + np.sqrt(u * (d - a) * (c - a)), d - np.sqrt((1 - u) * (d - a) * (d - c)))

def _parcela(saldo, juros, n):
    return saldo * juros / (1 - (1 + juros) ** (-n)) if juros else saldo / n

def _meses_ativos(b, total):
    inicio = int(b['inicio'])
    fim = total if not b['duracao'] else inicio + int(b['duracao']) - 1
    return range(inicio, min(fim, total) + 1)

def _sorteios(b, n, semente, deterministico):
    g = np.random.default_rng([semente, zlib.crc32(b['id'].encode())])

    def um():
        if deterministico:
            return (None, np.full(n, float(b['moda'])))
        u = g.random(n)
        return (u, _triangular(g.random(n), b))
    if b['tipo'] == 'imprevisto':

        def no_mes(_):
            u, valor = um()
            if u is None:
                return (np.ones(n), valor * b['prob'])
            return ((u < b['prob']).astype(float), valor)
        return no_mes
    u, valor = um()
    existe = np.full(n, float(b['prob'] >= 0.5)) if u is None else (u < b['prob']).astype(float)
    return lambda _: (existe, valor)

def _aplicar(b, construtor, efeitos, semente, deterministico):
    tipo, total = (b['tipo'], len(efeitos.horas))
    sorteio = _sorteios(b, construtor.n, semente, deterministico)
    ativos = _meses_ativos(b, total)
    for m in range(1, total + 1):
        if tipo != 'imprevisto' and m not in ativos:
            continue
        existe, valor = sorteio(m)
        if m not in ativos:
            continue
        ordem = m - int(b['inicio']) + 1
        if tipo == 'divida':
            valor = _parcela(valor, b['juros'], int(b['duracao']))
        elif b['rampa']:
            valor = valor * min(1.0, ordem / b['rampa'])
        valor = existe * valor
        d = max(construtor.data(m, _DIA[tipo]), construtor.inicio)
        construtor.lancar(_COLUNA[tipo], d, valor)
        if tipo != 'imprevisto':
            efeitos.horas[m - 1] += existe * b['horas']
        t = construtor.grade.slot(d, d, False)
        if tipo == 'renda' and b['meta'] and (t is not None):
            efeitos.meta[:, t] += valor

def aplicar(cfg, construtor, semente, deterministico) -> Efeitos:
    meses = int(construtor.passos.indice_mes.max())
    efeitos = Efeitos(np.zeros((meses, construtor.n)), np.zeros((construtor.n, len(construtor.grade))))
    for b in cfg.get('blocos', ()):
        if b['ativo']:
            _aplicar(b, construtor, efeitos, semente, deterministico)
    return efeitos
