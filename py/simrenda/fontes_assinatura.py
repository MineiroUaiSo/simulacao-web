import numpy as np
from .fontes_estado import DIAS_MES, SEMANAS_MES, EstadoFontes, Lancamentos, contagem
from .tributos import custo_gateway

def _lancar(estado: EstadoFontes, fonte: str, dia: float, horas: np.ndarray, par: dict) -> np.ndarray:
    falta = np.maximum(par[f'{fonte}_horas_lancamento'] - estado.horas_lancamento[fonte], 0.0)
    usadas = np.minimum(horas, falta)
    estado.horas_lancamento[fonte] += usadas
    meses = par[f'{fonte}_pronto_meses']
    if fonte == 'prod':
        meses = meses + par['prod_atraso_regulatorio'] * par['prod_atraso_regulatorio_meses']
    pronto = np.isinf(estado.pronto_dia[fonte])
    pronto &= dia + 1e-06 >= meses * DIAS_MES
    pronto &= estado.horas_lancamento[fonte] + 1e-06 >= par[f'{fonte}_horas_lancamento']
    estado.pronto_dia[fonte] = np.where(pronto, dia, estado.pronto_dia[fonte])
    return usadas

def _preco(estado: EstadoFontes, fonte: str, meses: np.ndarray):
    if fonte == 'prep':
        return estado.cte['prep_preco']
    tabela = estado.cte['prod_preco']
    inicial = meses < tabela['meses_iniciais'] - 1e-06
    return np.where(inicial, tabela['valor_inicial'], tabela['valor'])

def passo_assinatura(estado: EstadoFontes, fonte: str, dia: float, semanas: float, horas: np.ndarray, verba: float, par: dict, rng: np.random.Generator) -> Lancamentos:
    u = rng.random((estado.n, 2))
    usadas = _lancar(estado, fonte, dia, horas, par)
    ativo = estado.pronto_dia[fonte] <= dia
    fracao = semanas / SEMANAS_MES
    meses = np.where(ativo, dia - estado.pronto_dia[fonte], 0.0) / DIAS_MES
    rampa = np.minimum((meses + fracao) / par[f'{fonte}_rampa_meses'], 1.0)
    gasto = verba * ativo
    vende = ativo & ~estado.receita_zero[fonte]
    organicos = contagem(estado, u[:, 0], par[f'{fonte}_organicos_mes'] * rampa * fracao * vende)
    pagos = contagem(estado, u[:, 1], gasto / par[f'{fonte}_cac'] * vende)
    sobram = (1.0 - par[f'{fonte}_churn_mes']) ** fracao
    estado.assinantes[fonte] = estado.assinantes[fonte] * sobram + organicos + pagos
    receita = estado.assinantes[fonte] * _preco(estado, fonte, meses) * fracao
    estado.receitas[fonte].agendar(np.floor(dia), receita)
    estado.leads_pagos[fonte] += pagos
    estado.gasto_marketing[fonte] += gasto
    return Lancamentos(receita, usadas, gasto + custo_gateway(receita, par), pagos)
