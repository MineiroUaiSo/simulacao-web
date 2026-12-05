from datetime import date
import numpy as np
from simrenda import credito
from simrenda.parametros import duvida, estrutura
_MESES_ANO = 12
_UM_DIA = np.timedelta64(1, 'D')

class Grade:

    def __init__(self, cfg, passos):
        self.corte = estrutura(cfg, 'fase_mensal')['dia_corte']
        self.inicio = passos.data_ini[0].astype(date)
        self.diarios = int((passos.tipo == 'dia').sum())
        linhas = [(t, t, passos.data_ini[t].astype(date)) for t in range(self.diarios)]
        self._meses = {}
        for p in range(self.diarios, len(passos.data_ini)):
            primeiro = passos.data_ini[p].astype(date)
            fim = passos.data_fim[p].astype(date)
            self._meses[primeiro.year, primeiro.month] = len(linhas)
            for d in (primeiro.replace(day=self.corte), fim):
                linhas.append((p, (d - self.inicio).days, d))
        passo, dia, datas = zip(*linhas)
        self.passo = np.array(passo)
        self.dia = np.array(dia)
        self.datas = list(datas)

    def __len__(self):
        return len(self.datas)

    def slot(self, d, nominal, obrigacao):
        if (nominal - self.inicio).days < self.diarios:
            t = (d - self.inicio).days
            if t < self.diarios:
                return t if t >= 0 else None
            nominal = d
        base = self._meses.get((nominal.year, nominal.month))
        if base is None:
            return None
        return base + int(not (obrigacao and nominal.day <= self.corte))

    def slot_do_dia(self, dia, obrigacao=False):
        d = date.fromordinal(self.inicio.toordinal() + int(dia))
        return self.slot(d, d, obrigacao)

    def abre_mes(self, t):
        return t >= self.diarios and (t - self.diarios) % 2 == 0

def passo_do_mes(passos, m):
    i = np.searchsorted(passos.indice_mes, m)
    return int(min(i, len(passos.indice_mes) - 1))

def indice_mensal(passos, macro, indice):
    meses = range(1, int(passos.indice_mes[-1]) + 1)
    quais = [passo_do_mes(passos, m) for m in meses]
    if indice == 'ipca':
        return macro.indice_precos[:, quais].T
    if indice != 'igpm':
        raise ValueError(f'aluguel_indice inválido: {indice}')
    fatores = 1 + macro.igpm_m[:, quais].T
    uns = np.ones((1, fatores.shape[1]))
    return np.cumprod(np.vstack([uns, fatores[:-1]]), axis=0)

def fator_aluguel(cfg, passos, macro):
    indice = indice_mensal(passos, macro, duvida(cfg, 'aluguel_indice'))
    inicio = passos.data_ini[0].astype(date)
    aniversario = duvida(cfg, 'aluguel_mes_reajuste')
    fator = np.ones_like(indice)
    atual = fator[0]
    for i in range(len(indice)):
        calendario = (inicio.month - 1 + i) % _MESES_ANO + 1
        if i >= _MESES_ANO and calendario == aniversario:
            atual = indice[i]
        fator[i] = atual
    return fator

def par_credito(par, macro, p):
    delta = par['repasse_selic'] * macro.selic_delta_m[:, p]
    taxas = {k: np.maximum(par[k] + delta, 0) for k in credito.INSTRUMENTOS if k in par}
    return {**par, **taxas}

def dias_de_fatura(grade, nominais, ajustadas):
    saida = []
    for nominal, ajustada in zip(nominais, ajustadas):
        diario = (nominal - grade.inicio).days < grade.diarios
        d = ajustada if diario else nominal.replace(day=grade.corte)
        saida.append((d - grade.inicio).days)
    return np.array(saida)
