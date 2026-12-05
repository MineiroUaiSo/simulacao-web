import numpy as np
from simrenda.fontes import FONTES
from simrenda.parametros import duvida
_CENTAVO = 0.005
_INCLUSOES = (('meta_inclui_plantao_extra', 'extra'), ('meta_inclui_outro', 'outro_tele'))

def fontes_da_meta(cfg):
    fontes = list(duvida(cfg, 'meta_fontes'))
    fontes += [f for chave, f in _INCLUSOES if duvida(cfg, chave)]
    desconhecidas = set(fontes) - set(FONTES)
    if desconhecidas:
        raise ValueError(f'meta_fontes desconhecidas: {desconhecidas}')
    return tuple(dict.fromkeys(fontes))

def _soma(series, chaves, janela):
    return sum((series[k][:, janela].sum(axis=1) for k in chaves))

def renda_extra(integ, par):
    dia = int(par['meta_dia'][0])
    janela = slice(dia - int(par['meta_janela_dias'][0]) + 1, dia + 1)
    ate = slice(0, dia + 1)
    marketing = integ.marketing[:, janela].sum(axis=1)
    custos = integ.custos[:, janela].sum(axis=1)

    def liquida(chaves, bruto):
        return _soma(bruto, chaves, janela) - _soma(integ.tributos, chaves, janela) - marketing
    dos_itens = integ.blocos_meta[:, janela].sum(axis=1)
    meta = liquida(integ.fontes_meta, integ.receitas) + dos_itens
    return {'renda_extra_30d_dia90': meta, 'meta_atingida': meta >= par['meta_valor'], 'renda_extra_30d_dia90_ampla': liquida(FONTES, integ.receitas) - custos + dos_itens, 'renda_por_fonte': {k: integ.receitas[k][:, janela].sum(axis=1) for k in FONTES}, 'renda_extra_competencia_dia90': _soma(integ.competencia, integ.fontes_meta, janela) - marketing + dos_itens, 'saldo_90d': _soma(integ.receitas, FONTES, ate) - integ.marketing[:, ate].sum(axis=1), 'primeiro_real_por_fonte': integ.fontes.primeiro_real_dia, 'horas_max_semana': integ.horas_max, 'horas_projeto': integ.horas_projeto, 'marketing_gasto': integ.marketing.sum(axis=1), 'leads_pagos': sum(integ.fontes.leads_pagos.values())}

def _mes_quitacao(divida, meses):
    pico = divida.argmax(axis=1)
    depois = np.arange(divida.shape[1]) > pico[:, None]
    zerada = depois & (divida <= _CENTAVO)
    mes = np.where(zerada.any(axis=1), meses[zerada.argmax(axis=1)], np.inf)
    return np.where(divida.max(axis=1) <= _CENTAVO, 0.0, mes)

def _renda_do_mes(integ, quais):
    return _soma(integ.receitas, integ.fontes_meta, quais) - _soma(integ.tributos, integ.fontes_meta, quais) - integ.marketing[:, quais].sum(axis=1) + integ.blocos_meta[:, quais].sum(axis=1)

def longo_prazo(ctx, integ, caixa, divida, horizonte, series):
    meses = ctx.passos.indice_mes[ctx.grade.passo]
    saida = {'mes_quitacao': _mes_quitacao(divida, meses)}
    if not series:
        return saida
    quais = [np.flatnonzero(meses == m) for m in range(1, horizonte + 1)]
    fim = [q[-1] for q in quais]
    saida['caixa_mensal'] = caixa[:, fim]
    saida['divida_mensal'] = divida[:, fim]
    if integ:
        saida['renda_extra_mensal'] = np.column_stack([_renda_do_mes(integ, q) for q in quais])
    return saida
