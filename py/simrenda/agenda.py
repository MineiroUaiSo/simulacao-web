from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
import numpy as np
from simrenda import blocos
from simrenda.calendario import ajustar_vencimento, dia_de_pagamento
from simrenda.fase_mensal import Grade, dias_de_fatura, fator_aluguel, indice_mensal, passo_do_mes
from simrenda.parametros import duvida, estrutura
from simrenda.tributos import liquido_plantao_base
_MESES_ANO = 12

@dataclass
class Agenda:
    renda_plantao: np.ndarray
    renda_outras: np.ndarray
    essenciais: np.ndarray
    tributos: np.ndarray
    cartao: np.ndarray
    outros: np.ndarray
    marketing: np.ndarray

class _Construtor:

    def __init__(self, cfg, par, passos, macro, opcoes):
        self.cfg, self.par, self.macro, self.opcoes = (cfg, par, macro, opcoes)
        self.n = len(par['caixa_inicial'])
        self.passos = passos
        self.grade = Grade(cfg, passos)
        self.inicio = self.grade.inicio
        self.desde = opcoes.get('desde', self.inicio)
        self.meses = range(1, int(passos.indice_mes.max()) + 1)
        forma = (self.n, len(self.grade))
        self.agenda = Agenda(*(np.zeros(forma, order='F') for _ in range(7)))
        if macro is not None:
            self.precos = _precos_de_despesa(cfg, passos, macro)

    def ano_mes(self, indice):
        anos, mes = divmod(self.inicio.month - 1 + indice - 1, _MESES_ANO)
        return (self.inicio.year + anos, mes + 1)

    def data(self, indice, dia):
        return dia_de_pagamento(*self.ano_mes(indice), dia)

    def lancar(self, coluna, d, valor, nominal=None):
        obrigacao = not coluna.startswith('renda')
        t = self.grade.slot(d, nominal or d, obrigacao)
        if d >= self.desde and t is not None:
            getattr(self.agenda, coluna)[:, t] += valor

    def pagar_em(self, coluna, d, valor):
        prorroga = duvida(self.cfg, 'vencimento_feriado_prorroga')
        regra = 'posterior' if prorroga else 'igual'
        self.lancar(coluna, ajustar_vencimento(d, regra), valor, d)

    def receber_em(self, coluna, d, valor):
        regra = duvida(self.cfg, 'plantao_regra_pagamento')
        self.lancar(coluna, ajustar_vencimento(d, regra), valor, d)

def _precos_de_despesa(cfg, passos, macro):
    base = estrutura(cfg, 'fase_mensal')['mes_base_precos']
    indice = indice_mensal(passos, macro, 'ipca')
    fator = np.ones_like(indice)
    fator[base:] = indice[base:] / indice[min(base, len(indice)) - 1]
    return fator

def _bruto_base(c):
    modo = duvida(c.cfg, 'renda_plantao_base_modo')
    if modo == 'bruto_informado':
        return c.par['renda_plantao_bruta_alt']
    if modo == 'horas_x_preco':
        return _bruto_por_horas(c)
    raise ValueError(f'renda_plantao_base_modo inválido: {modo}')

def _descontar_simples(c, valor):
    faixas = estrutura(c.cfg, 'simples_anexo3')['faixas']
    return liquido_plantao_base(valor, _MESES_ANO * _bruto_base(c), faixas)

def _liquido_base(c):
    if 'renda_plantao_base_fixa' in c.opcoes:
        return np.full(c.n, float(c.opcoes['renda_plantao_base_fixa']))
    return _descontar_simples(c, _bruto_base(c))

def _renda_dezembro(c, valor):
    if duvida(c.cfg, 'plantao_informado_liquido'):
        return valor
    return _descontar_simples(c, valor)

def _bruto_por_horas(c):
    preco = estrutura(c.cfg, 'plantao_valor_12h')
    horas_plantao = estrutura(c.cfg, 'extra_plantao')['horas']
    horas = c.par['plantao_base_horas_mes']
    fds = c.par['plantao_frac_fim_semana']
    medio = preco['dia_util'] * (1 - fds) + preco['fim_de_semana'] * fds
    return horas / horas_plantao * medio

def _renda_plantao(c):
    liquido = _liquido_base(c)
    dezembro = estrutura(c.cfg, 'renda_plantao_dez')
    primeiro = date.fromisoformat(dezembro['data'])
    c.receber_em('renda_plantao', primeiro, _renda_dezembro(c, dezembro['valor']))
    dia = duvida(c.cfg, 'plantao_dia_pagamento')
    for m in c.meses:
        d = c.data(m, dia)
        if (d.year, d.month) <= (primeiro.year, primeiro.month):
            continue
        valor = liquido
        anos = (m - 1) // _MESES_ANO
        if anos:
            t = passo_do_mes(c.passos, anos * _MESES_ANO + 1)
            real = (1 + c.par['plantao_reajuste_real_aa']) ** anos
            valor = liquido * c.macro.indice_precos[:, t] * real
        c.receber_em('renda_plantao', d, valor)

def _outro_empregada(c, m):
    cenario = duvida(c.cfg, 'outro_cenario')
    if cenario == 'mantem':
        return np.ones(c.n)
    if cenario == 'retorno':
        return np.full(c.n, float(m) >= c.par['outro_retorno_mes'][0])
    if cenario == 'sai':
        return (m - 2 >= c.par['outro_meses_recolocacao']).astype(float)
    raise ValueError(f'outro_cenario inválido: {cenario}')

def _outro_renda(c, ajuda):
    dez = estrutura(c.cfg, 'outro_renda_dez')
    primeiro = date.fromisoformat(dez['data'])
    c.receber_em('renda_outras', primeiro, dez['valor'] - ajuda)
    for m in c.meses:
        d = c.data(m, int(c.par['outro_renda_dia'][0]))
        if (d.year, d.month) > (primeiro.year, primeiro.month):
            c.receber_em('renda_outras', d, c.par['outro_renda_recolocada'] * _outro_empregada(c, m))

def _outro(c):
    ajuda = estrutura(c.cfg, 'outro_ajuda')
    if duvida(c.cfg, 'outro_ajuda_devolve_meses'):
        raise NotImplementedError('devolução da ajuda não modelada (D7)')
    fora = blocos.desligados(c.cfg)
    if 'outro_ajuda' in fora:
        ajuda = {**ajuda, 'valor': 0}
    c.lancar('renda_outras', date.fromisoformat(ajuda['data']), ajuda['valor'])
    if duvida(c.cfg, 'escopo') == 'individual':
        return
    if 'outro_renda' not in fora:
        _outro_renda(c, ajuda['valor'])
    if 'outro_custo' in fora:
        return
    dia = c.cfg['parametros']['outro_custo_mes']['valores']['dia']
    for m in c.meses:
        if m >= c.par['outro_custo_mes_inicial'][0]:
            c.pagar_em('outros', c.data(m, dia), c.par['outro_custo_mes'] * c.precos[m - 1])

def _primeiro_mes_fixas(c):
    return 2 if duvida(c.cfg, 'dez_nao_cartao_ja_pago') else 1

def _parcela_familiar(c, mes):
    familiar = estrutura(c.cfg, 'familiar_degraus')
    if mes > familiar['n_parcelas']:
        return 0.0
    degraus = [dict(d) for d in familiar['degraus']]
    if duvida(c.cfg, 'familiar_degraus') == 'adiado':
        degraus[1] = {**degraus[1], 'mes': degraus[1]['mes'] + 1}
    return [d['valor'] for d in degraus if d['mes'] <= mes][-1]

def _gasolina(c, mes, valor):
    ano, numero = c.ano_mes(mes)
    dias = monthrange(ano, numero)[1]
    for k in range(dias):
        c.lancar('essenciais', date(ano, numero, 1) + timedelta(days=k), valor / dias)

def _fixas(c):
    venc = duvida(c.cfg, 'vencimentos')
    aluguel = estrutura(c.cfg, 'aluguel')['valor']
    contas = estrutura(c.cfg, 'contas')
    reajuste = fator_aluguel(c.cfg, c.passos, c.macro)
    fora = blocos.desligados(c.cfg)
    for m in c.meses:
        if m < _primeiro_mes_fixas(c):
            continue
        if 'aluguel' not in fora:
            c.pagar_em('essenciais', c.data(m, venc['aluguel']), aluguel * reajuste[m - 1])
        if 'parcela_familiar' not in fora:
            c.pagar_em('essenciais', c.data(m, venc['familiar']), _parcela_familiar(c, m))
        if 'contas' not in fora:
            c.pagar_em('essenciais', c.data(m, venc['contas']), sum(contas['itens'].values()) * c.precos[m - 1])
        if 'gasolina' in fora:
            continue
        gasolina = contas['gasolina_diluida'] * c.precos[m - 1]
        if venc['gasolina'] == 'diluida':
            _gasolina(c, m, gasolina)
        else:
            c.pagar_em('essenciais', c.data(m, venc['gasolina']), gasolina)

def _cartao(c, corte, rng):
    fatura = estrutura(c.cfg, 'cartao_fatura')
    ruido = estrutura(c.cfg, 'cartao_ruido')
    dia = duvida(c.cfg, 'vencimentos')['fatura_cartao']
    piso = c.par['cartao_piso']
    for m in c.meses:
        valor = fatura['por_mes'].get(str(m), fatura['depois'])
        if m >= ruido['mes_inicial']:
            valor = np.maximum(valor - corte, np.minimum(piso, valor))
            if rng is not None:
                z = rng.standard_normal(c.n)
                valor = valor * ruido['mediana'] * np.exp(ruido['desvio_mensal'] * z)
        valor = valor * c.precos[m - 1] + _variacao_usd(c, m)
        if 'cartao' not in blocos.desligados(c.cfg):
            c.pagar_em('cartao', c.data(m, dia), np.maximum(valor, 0))

def _variacao_usd(c, m):
    if m <= estrutura(c.cfg, 'fase_mensal')['mes_base_precos']:
        return 0.0
    cambio = c.macro.cambio
    delta = cambio[:, passo_do_mes(c.passos, m)] - cambio[:, 0]
    return c.par['assinaturas_usd'] * delta * (1 + c.par['iof_cambio'])

def construtor(cfg, par, passos, agenda):
    c = _Construtor(cfg, par, passos, None, {})
    c.agenda = agenda
    return c

def datas_de_fatura(cfg, passos):
    vazio = {'caixa_inicial': np.zeros(1)}
    c = _Construtor(cfg, vazio, passos, None, {})
    dia = duvida(cfg, 'vencimentos')['fatura_cartao']
    regra = 'posterior' if duvida(cfg, 'vencimento_feriado_prorroga') else 'igual'
    nominais = [c.data(m, dia) for m in range(1, max(c.meses) + 3)]
    return dias_de_fatura(c.grade, nominais, [ajustar_vencimento(d, regra) for d in nominais])

def montar(cfg, par, passos, macro, corte, rng, opcoes):
    c = _Construtor(cfg, par, passos, macro, opcoes)
    if not (opcoes.get('sem_renda_plantao') or 'plantao_base' in blocos.desligados(cfg)):
        _renda_plantao(c)
    if not opcoes.get('sem_outro'):
        _outro(c)
    if not opcoes.get('sem_despesas_fixas'):
        _fixas(c)
        _cartao(c, corte, rng)
    for d, valor in opcoes.get('eventos_extra', ()):
        coluna = 'renda_outras' if valor >= 0 else 'cartao'
        c.lancar(coluna, d, abs(valor))
    return c.agenda
