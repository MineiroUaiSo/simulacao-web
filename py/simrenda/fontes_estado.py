from dataclasses import dataclass
from datetime import date, timedelta
import numpy as np
from .distribuicoes import poisson_inversa
from .parametros import estrutura, valor_fixo
SEMANAS_MES = 4.345
DIAS_SEMANA = 7
DIAS_MES = SEMANAS_MES * DIAS_SEMANA
FONTES = ('tele', 'outro_tele', 'extra', 'pericia', 'viab', 'at', 'dev', 'prod', 'prep')
FONTES_META = ('tele', 'dev', 'at', 'viab')
FONTE_ORIGEM = {'tele': 'servico', 'outro_tele': 'servico', 'extra': 'servico', 'pericia': 'servico', 'viab': 'servico', 'at': 'servico', 'dev': 'dev', 'prod': 'assinatura', 'prep': 'assinatura'}
FONTES_FILA = ('pericia', 'viab', 'at', 'dev')
_K_MAX = 200
_EPS = 1e-06

class Agenda:

    def __init__(self, n: int):
        self.n = n
        self.dias: dict = {}

    def agendar(self, dia, valor, minimo: float=0) -> None:
        valor = np.broadcast_to(np.asarray(valor, dtype=float), (self.n,))
        idx = np.flatnonzero(valor)
        if not idx.size:
            return
        dia = np.broadcast_to(np.asarray(dia, dtype=float), (self.n,))
        alvo = np.ceil(np.maximum(dia[idx], minimo) - _EPS).astype(int)
        unicos, inverso = np.unique(alvo, return_inverse=True)
        blocos = np.zeros((unicos.size, self.n))
        blocos[inverso, idx] = valor[idx]
        for d, bloco in zip(unicos.tolist(), blocos):
            self.dias[d] = self.dias.get(d, 0) + bloco

    def retirar(self, ate: float) -> list:
        vencidos = sorted((d for d in self.dias if d <= ate + _EPS))
        return [(d, self.dias.pop(d)) for d in vencidos]

    def pendente(self) -> np.ndarray:
        return sum(self.dias.values(), np.zeros(self.n))

@dataclass
class Fila:
    horas_contrato: np.ndarray
    assinados: np.ndarray
    entregues_h: np.ndarray

    def concluidos(self) -> np.ndarray:
        feitos = np.floor(self.entregues_h / self.horas_contrato + _EPS)
        return np.minimum(feitos, self.assinados)

    def horas_pendentes(self) -> np.ndarray:
        total = self.assinados * self.horas_contrato
        return np.maximum(total - self.entregues_h, 0.0)

@dataclass
class EstadoFontes:
    n: int
    deterministico: bool
    cte: dict
    aceite: dict
    inicio_dia: dict
    filas: dict
    receitas: dict
    fechamentos: dict
    contratado: dict
    assinantes: dict
    horas_lancamento: dict
    pronto_dia: dict
    receita_zero: dict
    primeiro_real_dia: dict
    leads_pagos: dict
    gasto_marketing: dict
    parada_ate: np.ndarray
    pericia_entregue: np.ndarray
    valor_final: dict

    def data(self, dia: float) -> date:
        return self.cte['data_inicio'] + timedelta(days=int(dia))

@dataclass
class Lancamentos:
    receita_agendada: np.ndarray
    horas_usadas: np.ndarray
    custo: np.ndarray
    leads_pagos: np.ndarray

def contagem(estado: EstadoFontes, u: np.ndarray, taxa) -> np.ndarray:
    if estado.deterministico:
        return np.broadcast_to(taxa, (estado.n,)).astype(float)
    maior = float(np.max(taxa, initial=0.0))
    k_max = min(int(maior + 8 * np.sqrt(maior)) + 10, _K_MAX)
    return poisson_inversa(u, taxa, k_max).astype(float)

def _constantes(cfg: dict) -> dict:
    return {'data_inicio': date.fromisoformat(cfg['meta']['data_inicio']), 'at_parcelas': estrutura(cfg, 'at_parcelas'), 'dev_parcelas': estrutura(cfg, 'dev_parcelas'), 'pericia': estrutura(cfg, 'pericia_nomeacoes_iniciais'), 'pericia_parada_p': cfg['parametros']['pericia_parada_prob_aa']['valores']['p'], 'plantao': estrutura(cfg, 'extra_plantao'), 'prod_preco': estrutura(cfg, 'prod_preco'), 'prep_preco': valor_fixo(cfg, 'prep_preco'), 'outro_h_max': valor_fixo(cfg, 'outro_tele_horas_semana_max'), 'tele_aceite_p': cfg['parametros']['tele_aceite']['valores']['p']}

def _valor_final(par: dict, cte: dict) -> dict:
    return {'viab': par['viab_preco'], 'at': par['at_ticket'] * cte['at_parcelas']['entrega'], 'dev': par['dev_ticket'] * cte['dev_parcelas']['entrega']}

def _filas(par: dict, n: int, iniciais: float) -> dict:
    horas = {'pericia': par['pericia_horas'], 'viab': par['viab_horas'], 'at': par['at_horas'], 'dev': par['dev_ticket'] / par['dev_hora_efetiva']}
    return {k: Fila(np.maximum(h, _EPS), np.full(n, float(iniciais) if k == 'pericia' else 0.0), np.zeros(n)) for k, h in horas.items()}

def criar_estado(cfg: dict, par: dict, n: int, rngs: dict, deterministico: bool=False) -> EstadoFontes:
    cte = _constantes(cfg)
    u_outro = rngs['outro_tele'].random(n)
    zero = {k: rngs[k].random(n) < par[f'{k}_receita_zero'] for k in ('prod', 'prep')}
    if deterministico:
        u_outro = np.zeros(n)
        zero = {k: np.zeros(n, dtype=bool) for k in zero}
    iniciais = cte['pericia']['quantidade']

    def vetores(chaves, valor=0.0):
        return {k: np.full(n, valor) for k in chaves}
    estado = EstadoFontes(n=n, deterministico=deterministico, cte=cte, aceite={'tele': np.asarray(par['tele_aceite']) > 0.5, 'outro_tele': u_outro < cte['tele_aceite_p']}, inicio_dia=vetores(('tele', 'outro_tele'), np.inf), filas=_filas(par, n, iniciais), receitas={k: Agenda(n) for k in FONTES}, fechamentos={k: Agenda(n) for k in ('at', 'dev')}, contratado=vetores(FONTES_FILA), assinantes=vetores(('prod', 'prep')), horas_lancamento=vetores(('prod', 'prep')), pronto_dia=vetores(('prod', 'prep'), np.inf), receita_zero=zero, primeiro_real_dia=vetores(FONTES, np.inf), leads_pagos=vetores(FONTES), gasto_marketing=vetores(FONTES), parada_ate=np.zeros(n), pericia_entregue=np.zeros(n), valor_final=_valor_final(par, cte))
    estado.contratado['pericia'] += iniciais * cte['pericia']['honorario']
    return estado

def receitas_ate(estado: EstadoFontes, dia_fim: float) -> dict:
    saida = {}
    for fonte, agenda in estado.receitas.items():
        total = np.zeros(estado.n)
        for dia, valor in agenda.retirar(dia_fim):
            if fonte == 'pericia':
                retido = dia < estado.parada_ate
                retido &= dia_fim < estado.parada_ate
                agenda.agendar(estado.parada_ate, valor * retido)
                valor = valor * ~retido
            primeiro = estado.primeiro_real_dia[fonte]
            primeiro[:] = np.where(valor > 0, np.minimum(primeiro, dia), primeiro)
            total += valor
        saida[fonte] = total
    return saida

def receitas_do_dia(estado: EstadoFontes, dia: int) -> dict:
    return receitas_ate(estado, dia)
