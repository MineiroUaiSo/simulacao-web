from dataclasses import dataclass
from datetime import date
import numpy as np
from simrenda import agenda as agenda_mod
from simrenda import blocos as blocos_mod
from simrenda import macro as macro_mod
from simrenda import razao as razao_mod
from simrenda.fase_mensal import Grade, fator_aluguel, par_credito
from simrenda.integracao import Integracao
from simrenda.metricas_motor import longo_prazo, renda_extra
from simrenda.calendario import construir_passos
from simrenda.credito import divida_total
from simrenda.parametros import aplicar_duvida, aplicar_duvidas_numericas, duvida, sortear_parametros, valor_fixo
FLUXOS = ('parametros', 'macro', 'saude', 'pagador', 'despesas', 'tele', 'outro_tele', 'at', 'viab', 'dev', 'pericia', 'prod', 'prep', 'extra', 'inesperados')
_OPCOES = ('sem_outro', 'sem_renda_plantao', 'sem_despesas_fixas', 'desde', 'eventos_extra', 'renda_plantao_base_fixa')

@dataclass
class Resultado:
    ruina: np.ndarray
    divida_max: np.ndarray
    posicao_dia90: np.ndarray
    posicao_final: np.ndarray
    caixa_inicial: np.ndarray
    caixa_final: np.ndarray
    divida_final: np.ndarray
    entradas: np.ndarray
    saidas: np.ndarray
    credito_tomado: np.ndarray
    credito_pago: np.ndarray
    juros: np.ndarray
    inadimplencia_max: np.ndarray
    renda_extra_30d_dia90: np.ndarray
    meta_atingida: np.ndarray
    renda_extra_30d_dia90_ampla: np.ndarray
    renda_por_fonte: dict
    renda_extra_competencia_dia90: np.ndarray
    saldo_90d: np.ndarray
    primeiro_real_por_fonte: dict
    horas_max_semana: np.ndarray
    horas_projeto: np.ndarray
    marketing_gasto: np.ndarray
    leads_pagos: np.ndarray
    par: dict
    mes_quitacao: np.ndarray
    caixa: np.ndarray = None
    divida: np.ndarray = None
    caixa_mensal: np.ndarray = None
    divida_mensal: np.ndarray = None
    renda_extra_mensal: np.ndarray = None

@dataclass
class Contexto:
    cfg: dict
    politica: object
    par: dict
    passos: object
    macro: object
    agenda: agenda_mod.Agenda
    razao: razao_mod.Razao
    rng: dict
    faturas: np.ndarray
    grade: Grade
    fator_aluguel: np.ndarray
    blocos: blocos_mod.Efeitos

def _separar(cfg, sobrescrever):
    parametros, opcoes = ({}, {})
    for chave, valor in (sobrescrever or {}).items():
        if chave in _OPCOES:
            opcoes[chave] = valor
        elif chave in cfg['duvidas']:
            cfg = aplicar_duvida(cfg, chave, valor)
        elif chave in cfg['parametros']:
            parametros[chave] = valor
        else:
            raise KeyError(f"sobrescrever: chave desconhecida '{chave}'")
    return (cfg, parametros, opcoes)

def _preparar(cfg, politica, n, semente, horizonte, deterministico, extra):
    cfg, trocas, opcoes = _separar(cfg, extra)
    inicio = date.fromisoformat(valor_fixo(cfg, 'data_inicio'))
    passos = construir_passos(inicio, horizonte)
    filhos = np.random.SeedSequence(semente).spawn(len(FLUXOS))
    rng = {nome: np.random.default_rng(s) for nome, s in zip(FLUXOS, filhos)}
    par = sortear_parametros(cfg, n, rng['parametros'], deterministico)
    par = aplicar_duvidas_numericas(cfg, par)
    par.update({k: np.full(n, float(v)) for k, v in trocas.items()})
    par = blocos_mod.zerar_choques(cfg, par)
    acaso = (lambda nome: None) if deterministico else rng.get
    macro = macro_mod.trajetorias(cfg, par, passos, acaso('macro'))
    agenda = agenda_mod.montar(cfg, par, passos, macro, politica.corte_cartao_mes, acaso('despesas'), opcoes)
    efeitos = blocos_mod.aplicar(cfg, agenda_mod.construtor(cfg, par, passos, agenda), semente, deterministico)
    razao = razao_mod.Razao.novo(par['caixa_inicial'], duvida(cfg, 'ponte_modo'))
    return Contexto(cfg, politica, par, passos, macro, agenda, razao, rng, agenda_mod.datas_de_fatura(cfg, passos), Grade(cfg, passos), fator_aluguel(cfg, passos, macro), efeitos)

def _passo(ctx, t):
    dias_slot = ctx.grade.dia
    dia = int(dias_slot[t])
    dias = int(dia - dias_slot[t - 1]) if t else 0
    proxima = int(ctx.faturas[np.searchsorted(ctx.faturas, dia, side='right')])
    par = par_credito(ctx.par, ctx.macro, ctx.grade.passo[t])
    return razao_mod.passo(ctx.razao, ctx.agenda, par, t, dias, ctx.politica.credito_dia25, proxima, dia)

def _rodar(ctx, ganchos):
    forma = (len(ctx.razao.caixa), len(ctx.grade))
    caixa, divida, atraso = (np.zeros(forma, order='F') for _ in range(3))
    for t in range(forma[1]):
        for gancho in ganchos:
            gancho(ctx, t)
        atraso[:, t] = _passo(ctx, t)
        caixa[:, t] = ctx.razao.caixa
        divida[:, t] = divida_total(ctx.razao.credito)
    return (caixa, divida, atraso)

def _sem_renda(n):
    zeros = np.zeros(n)
    campos = ('renda_extra_30d_dia90', 'renda_extra_30d_dia90_ampla', 'renda_extra_competencia_dia90', 'saldo_90d', 'horas_max_semana', 'horas_projeto', 'marketing_gasto', 'leads_pagos')
    return {**{c: zeros for c in campos}, 'meta_atingida': zeros > 0, 'renda_por_fonte': {}, 'primeiro_real_por_fonte': {}}

def _resultado(ctx, caixa, divida, atraso, integ, horizonte, series):
    par, razao, estado = (ctx.par, ctx.razao, ctx.razao.credito)
    t90 = min(int(par['meta_dia'][0]), caixa.shape[1] - 1)
    divida_max, atraso_max = (divida.max(axis=1), atraso.max(axis=1))
    return Resultado(ruina=(divida_max > par['perda_maxima']) | (atraso_max > 0.005), divida_max=divida_max, posicao_dia90=caixa[:, t90] - divida[:, t90], posicao_final=caixa[:, -1] - divida[:, -1], caixa_inicial=par['caixa_inicial'].astype(float), caixa_final=caixa[:, -1].copy(), divida_final=divida[:, -1].copy(), entradas=razao.entradas, saidas=razao.saidas, credito_tomado=estado.credito_tomado, credito_pago=estado.credito_pago, juros=estado.juros_e_encargos, inadimplencia_max=atraso_max, **renda_extra(integ, par) if integ else _sem_renda(len(razao.caixa)), par=par, caixa=caixa if series else None, divida=divida if series else None, **longo_prazo(ctx, integ, caixa, divida, horizonte, series))

def simular(cfg, politica, n, semente, horizonte_meses, guardar_series=False, deterministico=False, sobrescrever=None, ganchos=(), integrar=True):
    ctx = _preparar(cfg, politica, n, semente, horizonte_meses, deterministico, sobrescrever)
    integ = None
    if integrar:
        integ = Integracao(ctx, horizonte_meses, deterministico)
        ganchos = (integ, *ganchos)
    return _resultado(ctx, *_rodar(ctx, ganchos), integ, horizonte_meses, guardar_series)
