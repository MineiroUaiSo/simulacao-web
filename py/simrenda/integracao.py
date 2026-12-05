from types import SimpleNamespace
import numpy as np
from simrenda import agenda as agenda_mod
from simrenda import blocos, credito, fontes
from simrenda.pagamentos import Saude, indice_de_vencimento, lancar_tributo, somar_meses
from simrenda.metricas_motor import fontes_da_meta
from simrenda.parametros import duvida, estrutura, valor_fixo
from simrenda.politicas import validar
from simrenda.tributos import custo_gateway, tributo_renda_extra
_ASSINATURAS = ('prod', 'prep')
_MESES_ANO = 12

class Integracao:

    def __init__(self, ctx, horizonte, deterministico):
        cfg, n = (ctx.cfg, len(ctx.razao.caixa))
        self.fora = blocos.desligados(cfg)
        self.fracoes = {k: v for k, v in validar(ctx.politica, cfg, horizonte).items() if k not in self.fora}
        self.blocos_meta = ctx.blocos.meta
        self.n = n
        self.grade = ctx.grade
        self.datas = self.grade.datas
        dias = len(self.grade)
        self.saude = Saude(cfg, ctx.par, n, self.grade, deterministico)
        self.fontes = fontes.criar_estado(cfg, ctx.par, n, ctx.rng, deterministico)
        self.receitas, self.tributos, self.competencia = ({k: np.zeros((n, dias), order='F') for k in fontes.FONTES} for _ in range(3))
        self.marketing, self.custos, self.liberar = (np.zeros((n, dias), order='F') for _ in range(3))
        self.verba = {k: np.zeros(n) for k in fontes.FONTES}
        self.horas_max, self.horas_projeto = (np.zeros(n), np.zeros(n))
        self._ler_constantes(cfg, ctx)

    def _ler_constantes(self, cfg, ctx):
        self.fontes_meta = fontes_da_meta(cfg)
        self.passo = valor_fixo(cfg, 'passo_demanda_dias')
        self.semanas_extra = estrutura(cfg, 'plantao_extra_semanas_do_mes')['semanas']
        base = 0 if 'plantao_base' in self.fora else 1
        self.horas_base = base * ctx.par['plantao_base_horas_mes'] / fontes.SEMANAS_MES
        self.rbt12 = _MESES_ANO * ctx.par['rbt12_inicial_bruto_mes']
        self.outro_max = valor_fixo(cfg, 'outro_tele_horas_semana_max')
        self.usa_outro = ctx.politica.outro_telemedicina and duvida(cfg, 'escopo') != 'individual' and ('outro_tele' not in self.fora)
        janela = estrutura(cfg, 'marketing_janela_dias')
        self.janela_mkt = (janela['inicio'], janela['fim'])
        aceitam = estrutura(cfg, 'mixes')['aceitam_marketing']
        partes = {k: v for k, v in self.fracoes.items() if k in aceitam}
        total = sum(partes.values()) or 1
        self.partes_mkt = {k: v / total for k, v in partes.items()}

    def __call__(self, ctx, t):
        if t < self.grade.diarios:
            self._dia(ctx, t)
        elif not self.grade.abre_mes(t):
            self._mes(ctx, t)

    def _dia(self, ctx, t):
        self.saude.atualizar(t, t, 1, ctx.rng)
        self.saude.plantao_base(ctx.agenda, t)
        self.saude.inesperados(ctx.agenda, t, 1, ctx.rng)
        if self.liberar[:, t].any():
            credito.liberar_limite(ctx.razao.credito, self.liberar[:, t])
        self._anunciar(ctx, t)
        if t % self.passo == 0:
            extra = self._plantao_extra(ctx, t)
            self._demanda(ctx, t, t, 1.0, extra)
        self._receber(ctx, t, t)

    def _mes(self, ctx, t):
        inicio = int(self.grade.dia[t - 1]) - self.grade.corte + 1
        dias = int(self.grade.dia[t]) - inicio + 1
        semanas = dias / self.passo
        self.saude.atualizar(t, inicio, dias, ctx.rng)
        self.saude.plantao_base(ctx.agenda, t)
        self.saude.inesperados(ctx.agenda, t, dias, ctx.rng)
        if self.liberar[:, t - 1:t + 1].any():
            credito.liberar_limite(ctx.razao.credito, self.liberar[:, t - 1:t + 1].sum(axis=1))
        extra = self._extra(ctx, t, ctx.politica.plantoes_extras_mes)
        self._demanda(ctx, t, inicio, semanas, extra / semanas)
        self._receber(ctx, t, int(self.grade.dia[t]))

    def _anunciar(self, ctx, t):
        inicio, fim = self.janela_mkt
        total = ctx.politica.marketing_total
        if not total or not self.partes_mkt or (not inicio <= t <= fim):
            return
        diario = total / (fim - inicio + 1)
        pedido = {k: np.full(self.n, diario * p) for k, p in self.partes_mkt.items()}
        for k in _ASSINATURAS:
            if k in pedido:
                pedido[k] = pedido[k] * (self.fontes.pronto_dia[k] <= t)
        soma = sum(pedido.values())
        gasto = soma - credito.usar_limite(ctx.razao.credito, soma, ctx.par)
        cabe = np.divide(gasto, soma, out=np.zeros(self.n), where=soma > 0)
        for k, valor in pedido.items():
            self.verba[k] += valor * cabe
        self.marketing[:, t] = gasto
        self._faturar(ctx, t, gasto)

    def _faturar(self, ctx, t, gasto):
        d = self.datas[t]
        fecha = int(ctx.par['cartao_dia_fechamento'][0])
        ano, mes = somar_meses(d, int(d.day > fecha))
        dia = duvida(ctx.cfg, 'vencimentos')['fatura_cartao']
        alvo = indice_de_vencimento(ctx.cfg, self.grade.inicio, ano, mes, dia)
        alvo = self.grade.slot_do_dia(alvo, obrigacao=True)
        if alvo is not None:
            ctx.agenda.marketing[:, alvo] += gasto
            self.liberar[:, alvo] += gasto

    def _outro_horas(self, ctx, t):
        mes = int(ctx.passos.indice_mes[self.grade.passo[t]])
        if not self.usa_outro or mes == 1:
            return np.zeros(self.n)
        visao = SimpleNamespace(cfg=ctx.cfg, par=ctx.par, n=self.n)
        empregada = agenda_mod._outro_empregada(visao, mes)
        return self.outro_max * (1.0 - empregada)

    def _plantao_extra(self, ctx, t):
        semana = (self.datas[t].day - 1) // self.passo
        if semana not in self.semanas_extra[:ctx.politica.plantoes_extras_mes]:
            return np.zeros(self.n)
        return self._extra(ctx, t, 1)

    def _extra(self, ctx, t, pedidos):
        ano, mes = somar_meses(self.datas[t], duvida(ctx.cfg, 'plantao_defasagem_meses'))
        dia = duvida(ctx.cfg, 'plantao_dia_pagamento')
        pagamento = indice_de_vencimento(ctx.cfg, self.grade.inicio, ano, mes, dia)
        capaz = self.saude.estado.fator_saude >= 1.0
        if 'extra' in self.fora:
            capaz = np.zeros(self.n, bool)
        return fontes.plantao_extra(self.fontes, pedidos, pagamento, ctx.par, ctx.rng['extra'], capaz=capaz)

    def _demanda(self, ctx, t, dia, semanas, extra):
        fator = self.saude.estado.fator_saude
        mes = int(ctx.passos.indice_mes[self.grade.passo[t]])
        dos_itens = ctx.blocos.horas[mes - 1]
        livres = fontes.horas_livres(self.horas_base, extra + dos_itens, fator, ctx.par)
        saida = fontes.passo_semana(self.fontes, dia, semanas, livres, self.fracoes, self.verba, ctx.par, ctx.rng, self._outro_horas(ctx, t))
        self.verba = {k: np.zeros(self.n) for k in fontes.FONTES}
        projeto = sum((v.horas_usadas for k, v in saida.items() if k not in ('outro_tele', 'extra')))
        total = self.horas_base * fator + extra + dos_itens + projeto / semanas
        self.saude.horas_semana = total
        self.horas_projeto += projeto
        self.horas_max = np.maximum(self.horas_max, total)
        for k, lanc in saida.items():
            if k not in self.fora:
                self.competencia[k][:, t] += lanc.receita_agendada
        for k in _ASSINATURAS:
            taxa = custo_gateway(saida[k].receita_agendada, ctx.par)
            self.custos[:, t] += taxa
            ctx.agenda.outros[:, t] += taxa

    def _receber(self, ctx, t, dia):
        recebidos = fontes.receitas_ate(self.fontes, dia)
        recebidos['extra'] = self.saude.pagar('extra', t, recebidos['extra'])
        tributo_dia = np.zeros(self.n)
        for fonte, valor in recebidos.items():
            if fonte in self.fora:
                continue
            if not valor.any():
                continue
            tributo = tributo_renda_extra(valor, self.rbt12, fontes.FONTE_ORIGEM[fonte], ctx.par)
            self.receitas[fonte][:, t] = valor
            self.tributos[fonte][:, t] = tributo
            tributo_dia += tributo
            ctx.agenda.renda_outras[:, t] += valor
        if tributo_dia.any():
            lancar_tributo(ctx.cfg, ctx.par, ctx.agenda, self.grade, t, tributo_dia)
