from dataclasses import dataclass
import numpy as np
from simrenda.distribuicoes import amostrar_u, bernoulli, poisson_inversa
_DIAS_ANO = 365.0
_DIAS_MES = _DIAS_ANO / 12
_HORAS_REFERENCIA = 42.0
_HORAS_POR_UNIDADE_K = 10.0
_MAX_EVENTOS_PASSO = 3
_TOLERANCIA_MESES = 1e-09

@dataclass
class EstadoChoques:
    fator_saude: np.ndarray
    em_burnout_ate: np.ndarray
    afastado_ate: np.ndarray
    meses_no_ritmo: np.ndarray
    pagador_atraso_ate: np.ndarray
    pagador_calote: np.ndarray
    escala_fator: np.ndarray
    escala_reposicao_ate: np.ndarray
    n_burnout: np.ndarray
    n_afastamento: np.ndarray
    n_atraso: np.ndarray
    n_perda_escala: np.ndarray

    @classmethod
    def criar(cls, n):
        zeros = {nome: np.zeros(n) for nome in cls.__dataclass_fields__}
        zeros['fator_saude'] = np.ones(n)
        zeros['escala_fator'] = np.ones(n)
        for nome in ('n_burnout', 'n_afastamento', 'n_atraso', 'n_perda_escala'):
            zeros[nome] = np.zeros(n, dtype=int)
        return cls(**zeros)

def horas_semana_total(plantao_h, extra_h, projeto_h):
    return np.asarray(plantao_h, dtype=float) + extra_h + projeto_h

def risco_burnout_mensal(horas_semana, meses_no_ritmo, par):
    excesso = np.asarray(horas_semana, dtype=float) - _HORAS_REFERENCIA
    risco = par['burnout_prob_aa'] / 12 * np.exp(par['burnout_k'] * excesso / _HORAS_POR_UNIDADE_K)
    cansado = np.asarray(meses_no_ritmo) >= par['T_fadiga'] - _TOLERANCIA_MESES
    return risco * np.where(cansado, par['m_fadiga'], 1.0)

def _prob_passo(prob_periodo, dias_periodo, dt_dias):
    prob = np.clip(prob_periodo, 0.0, 1.0)
    return 1 - (1 - prob) ** (dt_dias / dias_periodo)

def _disparar(ate, contador, u, prob, dia, duracao_meses):
    novo = bernoulli(u, prob) & (ate <= dia)
    ate[:] = np.where(novo, dia + np.multiply(duracao_meses, _DIAS_MES), ate)
    contador += novo

def atualizar_saude(estado, horas_semana, dia, dt_dias, par, rng):
    u_burnout, u_afastamento = rng.random((2, estado.fator_saude.size))
    risco = risco_burnout_mensal(horas_semana, estado.meses_no_ritmo, par)
    _disparar(estado.em_burnout_ate, estado.n_burnout, u_burnout, _prob_passo(risco, _DIAS_MES, dt_dias), dia, par['burnout_duracao_meses'])
    _disparar(estado.afastado_ate, estado.n_afastamento, u_afastamento, _prob_passo(par['afastamento_prob_aa'], _DIAS_ANO, dt_dias), dia, par['afastamento_duracao_meses'])
    no_ritmo = np.asarray(horas_semana) >= _HORAS_REFERENCIA
    estado.meses_no_ritmo[:] = np.where(no_ritmo, estado.meses_no_ritmo + dt_dias / _DIAS_MES, 0.0)
    capacidade = np.where(estado.em_burnout_ate > dia, 1 - np.asarray(par['burnout_reducao']), 1.0)
    estado.fator_saude[:] = np.where(estado.afastado_ate > dia, 0.0, np.clip(capacidade, 0.0, 1.0))

def atualizar_pagador(estado, dia, dt_dias, par, rng):
    u_atraso, u_escala = rng.random((2, estado.fator_saude.size))
    _disparar(estado.pagador_atraso_ate, estado.n_atraso, u_atraso, _prob_passo(par['atraso_pagador_prob_aa'], _DIAS_ANO, dt_dias), dia, par['atraso_pagador_duracao_meses'])
    _disparar(estado.escala_reposicao_ate, estado.n_perda_escala, u_escala, _prob_passo(par['perda_escala_prob_aa'], _DIAS_ANO, dt_dias), dia, par['perda_escala_reposicao_meses'])
    estado.pagador_calote[:] = np.where(estado.pagador_atraso_ate > dia, par['calote_frac'], 0.0)
    estado.escala_fator[:] = np.where(estado.escala_reposicao_ate > dia, 1 - np.asarray(par['perda_escala_reducao']), 1.0)

def _soma_eventos(u, taxa_aa, spec_valor, dt_dias):
    taxa = np.asarray(taxa_aa, dtype=float) * dt_dias / _DIAS_ANO
    contagem = poisson_inversa(u[0], taxa)
    valores = amostrar_u(spec_valor, u[1:])
    ordem = np.arange(_MAX_EVENTOS_PASSO)[:, None]
    return np.where(ordem < contagem, valores, 0.0).sum(axis=0)

def despesas_e_entradas_inesperadas(dt_dias, par, rng, n):
    u = rng.random((2, 1 + _MAX_EVENTOS_PASSO, n))
    despesa, entrada = (_soma_eventos(u[i], par[nome + '_taxa_aa'], par[nome + '_valor'], dt_dias) for i, nome in enumerate(('despesa_inesperada', 'entrada_inesperada')))
    return (despesa, entrada)
