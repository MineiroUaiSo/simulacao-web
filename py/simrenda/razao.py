from dataclasses import dataclass
import numpy as np
from simrenda import credito
_ATRASAVEIS = ('ponte_outro_cartao',) + credito.PARCELADOS
_COM_FATURA = ('ponte_outro_cartao', 'rotativo')
_CENTAVO = 0.005

@dataclass
class Razao:
    caixa: np.ndarray
    credito: credito.EstadoCredito
    entradas: np.ndarray
    saidas: np.ndarray

    @classmethod
    def novo(cls, caixa_inicial, ponte_modo):
        n = len(caixa_inicial)
        return cls(np.array(caixa_inicial, float), credito.EstadoCredito.novo(n, ponte_modo), np.zeros(n), np.zeros(n))

def _desembolsar(razao, valor):
    pago = np.minimum(razao.caixa, valor)
    razao.caixa = razao.caixa - pago
    razao.saidas += valor
    return valor - pago

def _financiar(razao, falta, instrumento, par, t, vencimento):
    estado = razao.credito
    aprovado = None
    if instrumento in credito.FORA_DO_CARTAO:
        aprovado = par[f'{instrumento}_aprovacao'] >= 0.5
    for nome in dict.fromkeys((instrumento, 'rotativo')):
        if not falta.any():
            return
        venc = vencimento if nome in _COM_FATURA else None
        falta = credito.tomar(estado, falta, nome, par, t, aprovado, venc)
    credito.inadimplir(estado, falta, par, t)

def passo(razao, agenda, par, t, dias, instrumento, vencimento, dia=None):
    dia = t if dia is None else dia
    estado = razao.credito
    if dias:
        credito.acumular(estado, dias, par)
    renda = agenda.renda_plantao[:, t] + agenda.renda_outras[:, t]
    razao.caixa = razao.caixa + renda
    razao.entradas += renda
    falta = _desembolsar(razao, agenda.essenciais[:, t] + agenda.tributos[:, t])
    razao.caixa = razao.caixa - credito.pagar(estado, razao.caixa, dia)
    falta = falta + _desembolsar(razao, agenda.cartao[:, t] + agenda.outros[:, t] + agenda.marketing[:, t])
    if falta.any():
        _financiar(razao, falta, instrumento, par, dia, vencimento)
    _antecipar(razao, par, renda > 0)
    razao.caixa = np.maximum(razao.caixa, 0)
    return inadimplencia(estado, dia)

def _antecipar(razao, par, tem_renda):
    livre = np.where(tem_renda, np.maximum(razao.caixa - par['colchao_minimo'], 0), 0)
    if livre.any():
        razao.caixa = razao.caixa - credito.amortizar(razao.credito, livre)

def inadimplencia(estado, t):
    total = estado.inadimplencia.copy()
    for nome in _ATRASAVEIS:
        conta = estado.contas[nome]
        vencida = (conta.vencimento >= 0) & (conta.vencimento <= t)
        if not vencida.any():
            continue
        devido = conta.saldo
        if nome in credito.PARCELADOS:
            devido = np.minimum(conta.parcela_aberta + np.maximum(conta.saldo - conta.principal, 0), conta.saldo)
        total += np.where(vencida & (devido > _CENTAVO), devido, 0)
    return total
