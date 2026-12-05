import calendar
import numpy as np
from .fontes_assinatura import passo_assinatura
from .fontes_estado import DIAS_MES, FONTE_ORIGEM, FONTES, FONTES_FILA, FONTES_META, SEMANAS_MES, EstadoFontes, Lancamentos, contagem, criar_estado, receitas_ate, receitas_do_dia
__all__ = ['DIAS_MES', 'FONTES', 'FONTES_META', 'FONTE_ORIGEM', 'SEMANAS_MES', 'EstadoFontes', 'Lancamentos', 'criar_estado', 'horas_livres', 'passo_semana', 'plantao_extra', 'receitas_ate', 'receitas_do_dia', 'valor_a_entregar']
_DIAS_OCUPACAO_INICIAL = 28

def horas_livres(horas_plantao_semana, horas_extra_semana, fator_saude, par: dict) -> np.ndarray:
    sobra = par['teto_horas_semana'] - horas_plantao_semana - horas_extra_semana
    return np.maximum(sobra, 0.0) * fator_saude

def _valor_pericia(estado: EstadoFontes, quantos, par: dict) -> np.ndarray:
    inicial = estado.cte['pericia']
    antigas = np.minimum(quantos, inicial['quantidade'])
    return antigas * inicial['honorario'] + (quantos - antigas) * par['pericia_honorario_futuro']

def valor_a_entregar(estado: EstadoFontes, fonte: str) -> np.ndarray:
    if fonte == 'pericia':
        return estado.contratado[fonte] - estado.pericia_entregue
    fila = estado.filas[fonte]
    return (fila.assinados - fila.concluidos()) * estado.valor_final[fonte]

def _assinar(estado: EstadoFontes, fonte: str, dia: float, par: dict, agendado: dict) -> None:
    parcelas = estado.cte[f'{fonte}_parcelas']
    for fechou, quantos in estado.fechamentos[fonte].retirar(dia):
        valor = quantos * par[f'{fonte}_ticket']
        estado.filas[fonte].assinados += quantos
        estado.contratado[fonte] += valor
        sinal = valor * parcelas['assinatura']
        estado.receitas[fonte].agendar(fechou + par['at_recebimento_dias'], sinal, minimo=dia)
        agendado[fonte] += sinal

def _pericia_novas(estado: EstadoFontes, dia: float, semanas: float, par: dict, rng: np.random.Generator) -> None:
    u = rng.random((estado.n, 2))
    novas = contagem(estado, u[:, 0], par['pericia_nomeacoes_mes'] * semanas / SEMANAS_MES)
    estado.filas['pericia'].assinados += novas
    estado.contratado['pericia'] += novas * par['pericia_honorario_futuro']
    if estado.deterministico:
        return
    anos = semanas / (12 * SEMANAS_MES)
    p = 1.0 - (1.0 - estado.cte['pericia_parada_p']) ** anos
    para = (u[:, 1] < p) & (dia >= estado.parada_ate)
    fim = dia + par['pericia_parada_meses'] * DIAS_MES
    estado.parada_ate = np.where(para, fim, estado.parada_ate)

def _pagar_final(estado: EstadoFontes, fonte: str, antes: np.ndarray, dia: float, par: dict) -> np.ndarray:
    depois = estado.filas[fonte].concluidos()
    feitos = depois - antes
    if fonte == 'pericia':
        valor = _valor_pericia(estado, depois, par) - _valor_pericia(estado, antes, par)
        estado.pericia_entregue += valor
        prazo = par['pericia_pagamento_meses'] * DIAS_MES
    else:
        valor = feitos * estado.valor_final[fonte]
        prazo = par['at_recebimento_dias']
    estado.receitas[fonte].agendar(dia + prazo, valor)
    return valor

def _entregar(estado: EstadoFontes, dia: float, horas: np.ndarray, par: dict, agendado: dict, usadas: dict) -> tuple:
    analises = np.zeros(estado.n)
    for fonte in FONTES_FILA:
        fila = estado.filas[fonte]
        antes = fila.concluidos()
        gasto = np.minimum(horas, fila.horas_pendentes())
        fila.entregues_h += gasto
        horas = horas - gasto
        usadas[fonte] += gasto
        agendado[fonte] += _pagar_final(estado, fonte, antes, dia, par)
        if fonte == 'viab':
            analises = fila.concluidos() - antes
    return (np.maximum(horas, 0.0), analises)

def _prospectar_at(estado: EstadoFontes, dia: float, horas: np.ndarray, verba: float, par: dict, rng: np.random.Generator, analises: np.ndarray, rng_viab: np.random.Generator):
    u = rng.random((estado.n, 3))
    u_viab = rng_viab.random((estado.n, 2))
    leads = verba / par['pago_cpc'] * par['pago_clique_lead']
    atendidos = np.minimum(leads, horas / par['pago_horas_por_lead'])
    prospeccao = np.maximum(horas - atendidos * par['pago_horas_por_lead'], 0.0)
    contatos = prospeccao * par['at_contatos_por_hora']
    reunioes = contagem(estado, u[:, 0], contatos * par['at_contato_reuniao']) + contagem(estado, u[:, 1], atendidos * par['pago_lead_reuniao'])
    contratos = contagem(estado, u[:, 2], reunioes * par['at_reuniao_contrato'])
    estado.fechamentos['at'].agendar(dia + par['at_ciclo_dias'], contratos)
    novas = contagem(estado, u_viab[:, 0], reunioes * par['viab_reuniao_analise'])
    estado.filas['viab'].assinados += novas
    estado.contratado['viab'] += novas * par['viab_preco']
    viram_at = contagem(estado, u_viab[:, 1], analises * par['viab_analise_at'])
    estado.fechamentos['at'].agendar(dia + par['viab_analise_at_dias'], viram_at)
    return leads

def _prospectar_dev(estado: EstadoFontes, dia: float, horas: np.ndarray, verba: float, par: dict, rng: np.random.Generator):
    u = rng.random(estado.n)
    pagos = verba / par['dev_pago_custo_lead']
    leads = horas * par['dev_leads_por_hora'] + pagos
    contratos = contagem(estado, u, leads * par['dev_lead_contrato'])
    estado.fechamentos['dev'].agendar(dia + par['dev_ciclo_dias'], contratos)
    return pagos

def _horista(estado: EstadoFontes, fonte: str, dia: float, semanas: float, horas_semana: np.ndarray, par: dict, pede) -> tuple:
    inicio = estado.inicio_dia[fonte]
    pediu = np.isinf(inicio) & pede
    inicio[:] = np.where(pediu, dia, inicio)
    pronto = inicio + par['tele_cadastro_dias']
    ativo = estado.aceite[fonte] & (dia >= pronto)
    horas = horas_semana * semanas * ativo
    ocupacao = np.where(dia < pronto + _DIAS_OCUPACAO_INICIAL, par['tele_ocupacao_inicial'], par['tele_ocupacao_depois'])
    receita = horas * ocupacao * par['tele_valor_hora']
    data = estado.data(dia)
    fim_mes = dia + calendar.monthrange(data.year, data.month)[1] - data.day
    estado.receitas[fonte].agendar(int(fim_mes) + par['tele_recebimento_dias'], receita)
    return (receita, horas)

def passo_semana(estado: EstadoFontes, dia: float, semanas: float, horas_livres: np.ndarray, fracoes_mix: dict, verba_marketing: dict, par: dict, rngs: dict, outro_horas: np.ndarray) -> dict:
    if sum(fracoes_mix.values()) > 1.0 + 1e-09:
        raise ValueError('frações do mix somam mais que 1')
    agendado, usadas, custo, leads = ({k: np.zeros(estado.n) for k in FONTES} for _ in range(4))
    for fonte in ('at', 'dev'):
        _assinar(estado, fonte, dia, par, agendado)
    _pericia_novas(estado, dia, semanas, par, rngs['pericia'])
    sobra, analises = _entregar(estado, dia, horas_livres * semanas, par, agendado, usadas)
    parte = {k: sobra * fracoes_mix.get(k, 0.0) for k in FONTES}
    verba = {k: np.broadcast_to(verba_marketing.get(k, 0.0), (estado.n,)) for k in FONTES}
    for fonte in ('at', 'viab', 'dev'):
        usadas[fonte] += parte[fonte]
        custo[fonte] += verba[fonte]
        estado.gasto_marketing[fonte] += verba[fonte]
    leads['at'] += _prospectar_at(estado, dia, parte['at'] + parte['viab'], verba['at'] + verba['viab'], par, rngs['at'], analises, rngs['viab'])
    leads['dev'] += _prospectar_dev(estado, dia, parte['dev'], verba['dev'], par, rngs['dev'])
    for fonte in ('at', 'dev'):
        estado.leads_pagos[fonte] += leads[fonte]
    tele_h = parte['tele'] / semanas
    outro_h = np.clip(outro_horas, 0.0, estado.cte['outro_h_max'])
    pede_tele = fracoes_mix.get('tele', 0.0) > 0
    for fonte, horas, pede in (('tele', tele_h, pede_tele), ('outro_tele', outro_h, outro_h > 0)):
        agendado[fonte], usadas[fonte] = _horista(estado, fonte, dia, semanas, horas, par, pede)
    saida = {k: Lancamentos(agendado[k], usadas[k], custo[k], leads[k]) for k in FONTES}
    for fonte in ('prod', 'prep'):
        saida[fonte] = passo_assinatura(estado, fonte, dia, semanas, parte[fonte], verba[fonte], par, rngs[fonte])
    return saida

def plantao_extra(estado: EstadoFontes, pedidos: int, dia_pagamento: float, par: dict, rng: np.random.Generator, capaz=True) -> np.ndarray:
    tabela = estado.cte['plantao']
    maximo = max(tabela['opcoes_por_mes'])
    if not 0 <= pedidos <= maximo:
        raise ValueError(f'pedidos fora de 0..{maximo}')
    u = rng.random((estado.n, maximo))[:, :pedidos]
    if estado.deterministico:
        feitos = pedidos * par['plantao_extra_disponivel']
    else:
        feitos = (u < par['plantao_extra_disponivel'][:, None]).sum(axis=1)
    feitos = feitos * capaz
    estado.receitas['extra'].agendar(dia_pagamento, feitos * tabela['valor'])
    return feitos * float(tabela['horas'])
