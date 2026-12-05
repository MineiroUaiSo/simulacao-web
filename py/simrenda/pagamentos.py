from datetime import date
import numpy as np
from simrenda import choques
from simrenda.calendario import ajustar_vencimento, dia_de_pagamento
from simrenda.parametros import duvida
_VALORES_ALEATORIOS = ('despesa_inesperada_valor', 'entrada_inesperada_valor')

def somar_meses(d: date, meses: int):
    anos, mes = divmod(d.month - 1 + meses, 12)
    return (d.year + anos, mes + 1)

def indice_de_vencimento(cfg, inicio: date, ano, mes, dia) -> int:
    prorroga = duvida(cfg, 'vencimento_feriado_prorroga')
    d = ajustar_vencimento(dia_de_pagamento(ano, mes, dia), 'posterior' if prorroga else 'igual')
    return (d - inicio).days

class Saude:

    def __init__(self, cfg, par, n, grade, deterministico):
        self.cfg, self.grade, self.datas = (cfg, grade, grade.datas)
        self.inicio = grade.inicio
        self.ativo = not deterministico
        self.estado = choques.EstadoChoques.criar(n)
        self.par = {**par, **{k: cfg['parametros'][k] for k in _VALORES_ALEATORIOS}}
        self.horas_semana = np.zeros(n)
        self.adiado = {k: np.zeros((n, len(grade)), order='F') for k in ('base', 'extra')}
        self.capacidade = {}

    def atualizar(self, t, dia, dias_passo, rng):
        if self.ativo:
            choques.atualizar_saude(self.estado, self.horas_semana, dia, dias_passo, self.par, rng['saude'])
            choques.atualizar_pagador(self.estado, dia, dias_passo, self.par, rng['pagador'])
        chave = somar_meses(self.datas[t], 0)
        soma, dias = self.capacidade.get(chave, (0.0, 0))
        fator = self.estado.fator_saude * self.estado.escala_fator
        self.capacidade[chave] = (soma + fator, dias + 1)

    def _capacidade_trabalhada(self, t):
        defasagem = duvida(self.cfg, 'plantao_defasagem_meses')
        chave = somar_meses(self.datas[t], -defasagem)
        soma, dias = self.capacidade.get(chave, (1.0, 1))
        return soma / dias

    def pagar(self, tipo, t, valor):
        ate = self.estado.pagador_atraso_ate
        atrasa = (ate > self.grade.dia[t]) & (valor > 0)
        if atrasa.any():
            quem = np.flatnonzero(atrasa)
            self._adiar(tipo, quem, np.ceil(ate[quem]).astype(int), valor[quem] * (1 - self.estado.pagador_calote[quem]))
            valor = np.where(atrasa, 0.0, valor)
        return valor + self.adiado[tipo][:, t]

    def _adiar(self, tipo, quem, dias, valores):
        for dia in np.unique(dias):
            alvo = self.grade.slot_do_dia(dia)
            if alvo is not None:
                mesmos = dias == dia
                self.adiado[tipo][quem[mesmos], alvo] += valores[mesmos]

    def plantao_base(self, agenda, t):
        valor = agenda.renda_plantao[:, t]
        if valor.any():
            valor = valor * self._capacidade_trabalhada(t)
        agenda.renda_plantao[:, t] = self.pagar('base', t, valor)

    def inesperados(self, agenda, t, dias_passo, rng):
        if not self.ativo:
            return
        despesa, entrada = choques.despesas_e_entradas_inesperadas(dias_passo, self.par, rng['inesperados'], len(self.horas_semana))
        agenda.outros[:, t] += despesa
        agenda.renda_outras[:, t] += entrada

def lancar_tributo(cfg, par, agenda, grade, t, tributo):
    ano, mes = somar_meses(grade.datas[t], 1)
    dia = indice_de_vencimento(cfg, grade.inicio, ano, mes, int(par['das_dia'][0]))
    alvo = grade.slot_do_dia(dia, obrigacao=True)
    if alvo is not None:
        agenda.tributos[:, alvo] += tributo
