from dataclasses import replace
from datetime import date
import numpy as np
from simrenda import credito
from simrenda.calendario import construir_passos
from simrenda.fase_mensal import Grade
from simrenda.metricas import ic_diferenca_pareada, resumir, tornado
from simrenda.motor import simular
from simrenda.parametros import aplicar_duvida, aplicar_duvidas_numericas, duvida, estrutura, sortear_parametros, valor_fixo
from simrenda.politicas import ordenar
_DIAS_MES = 30
_PRAZO_MAX_MESES = 600
_CENTAVO = 0.01
_CAIXA_FARTO = 1000000000000.0

def _par_moda(cfg) -> dict:
    par = sortear_parametros(cfg, 1, None, deterministico=True)
    return aplicar_duvidas_numericas(cfg, par)

def cet_instrumento(cfg, instrumento: str, valor: float) -> float:
    par = _par_moda(cfg)
    estado = credito.EstadoCredito.novo(1, duvida(cfg, 'ponte_modo'))
    vencimento = _DIAS_MES if instrumento in ('ponte_outro_cartao', 'rotativo') else None
    sobra = credito.tomar(estado, np.array([float(valor)]), instrumento, par, 0, np.array([True]), vencimento)
    fluxo = []
    for mes in range(1, _PRAZO_MAX_MESES + 1):
        credito.acumular(estado, _DIAS_MES, par)
        pago = float(credito.pagar(estado, np.array([_CAIXA_FARTO]), mes * _DIAS_MES)[0])
        if pago > 0:
            fluxo.append((mes * _DIAS_MES, pago))
        if credito.divida_total(estado)[0] <= _CENTAVO:
            break
    return credito.cet_mensal(float(valor - sobra[0]), fluxo)

def _media(x) -> dict:
    x = np.asarray(x, float)
    return {'media': x.mean(), 'p50': np.median(x), 'p95': np.percentile(x, 95)}

def _linha_credito(cfg, politica, nome, horizonte, semente, opcoes) -> dict:
    res = simular(cfg, replace(politica, credito_dia25=nome), opcoes['n_credito'], semente, horizonte)
    resumo = resumir(res)
    return {'credito': nome, 'custo_juros': _media(res.juros), 'cet_am': cet_instrumento(cfg, nome, opcoes['valor_cet']), 'p_ruina': resumo['p_ruina'], 'p_meta': resumo['p_meta'], 'divida_max': resumo['divida_max']}

def credito_dia25(cfg, politicas: dict, horizonte, semente, opcoes) -> dict:
    nomes = estrutura(cfg, 'grade_politicas')['creditos']
    return {rotulo: {'politica': p.nome, 'opcoes': [_linha_credito(cfg, p, nome, horizonte, semente, opcoes) for nome in nomes]} for rotulo, p in politicas.items()}

def _mix_para_marketing(cfg, politica, triagem: dict) -> str:
    mixes = estrutura(cfg, 'mixes')

    def aceita(mix):
        return any((mixes['fracoes'][mix].get(f, 0) > 0 for f in mixes['aceitam_marketing']))
    if aceita(politica.mix):
        return politica.mix
    candidatos = {k: v['resumo'] for k, v in triagem.items() if aceita(v['campos']['mix'])}
    if not candidatos:
        return None
    melhor = ordenar(candidatos, duvida(cfg, 'ruina_maxima_aceita'))[0]
    return triagem[melhor]['campos']['mix']

def marketing(cfg, politica, triagem, horizonte, semente, opcoes) -> dict:
    mix = _mix_para_marketing(cfg, politica, triagem)
    saida = {'mix': mix, 'mix_trocado': mix != politica.mix, 'mix_recomendada': politica.mix, 'linhas': []}
    if mix is None:
        return saida
    for valor in estrutura(cfg, 'grade_politicas')['marketing']:
        res = simular(cfg, replace(politica, mix=mix, marketing_total=valor), opcoes['n_credito'], semente, horizonte)
        resumo = resumir(res)
        saida['linhas'].append({'marketing_total': valor, 'p_meta': resumo['p_meta'], 'p_ruina': resumo['p_ruina'], 'divida_max': resumo['divida_max'], 'renda_extra': resumo['renda_extra_30d_dia90'], 'gasto_medio': res.marketing_gasto.mean()})
    return saida

def _delta(novo, base) -> dict:
    media, lo, hi = ic_diferenca_pareada(novo, base)
    return {'valor': media, 'lo': lo, 'hi': hi}

def _identico(a, b) -> bool:
    return all((np.array_equal(getattr(a, c), getattr(b, c)) for c in ('meta_atingida', 'ruina', 'divida_max', 'posicao_final')))

def e_se(cfg, politica, horizonte, semente, opcoes) -> list:
    n = opcoes['n_ese']
    base = simular(cfg, politica, n, semente, horizonte)
    linhas = []
    for chave, item in cfg['duvidas'].items():
        for alternativa in item.get('alternativas', []):
            res = simular(aplicar_duvida(cfg, chave, alternativa), politica, n, semente, horizonte)
            linhas.append({'duvida': chave, 'descricao': item.get('descricao', ''), 'base': item['valor'], 'alternativa': alternativa, 'p_meta': res.meta_atingida.mean(), 'p_ruina': res.ruina.mean(), 'delta_p_meta': _delta(res.meta_atingida, base.meta_atingida), 'delta_p_ruina': _delta(res.ruina, base.ruina), 'sem_efeito': _identico(res, base)})
    return linhas

def tornado_final(amostra: dict, opcoes) -> list:
    return tornado(amostra['par'], {'meta': amostra['meta_atingida'], 'ruina': amostra['ruina'], 'divida_max': amostra['divida_max']}, opcoes['tornado_top'])

def _leque(matriz, percentis) -> dict:
    valores = np.percentile(matriz, percentis, axis=0)
    return {f'p{p}': np.round(v, 2) for p, v in zip(percentis, valores)}

def _series(cfg, res, horizonte, opcoes) -> dict:
    inicio = date.fromisoformat(valor_fixo(cfg, 'data_inicio'))
    grade = Grade(cfg, construir_passos(inicio, horizonte))
    dias = np.asarray(grade.dia)
    quais = np.flatnonzero(dias < opcoes['dias_serie'])
    pct = opcoes['percentis_serie']
    saida = {'diaria': {'dia': dias[quais], 'data': [grade.datas[t].isoformat() for t in quais], 'caixa': _leque(res.caixa[:, quais], pct), 'divida': _leque(res.divida[:, quais], pct)}}
    if horizonte > estrutura(cfg, 'estudo')['horizonte_leque_acima_de']:
        saida['mensal'] = {'caixa': _leque(res.caixa_mensal, pct), 'divida': _leque(res.divida_mensal, pct), 'renda_extra': _leque(res.renda_extra_mensal, pct)}
        quitacao = res.mes_quitacao[np.isfinite(res.mes_quitacao)]
        saida['mes_quitacao'] = {'p50': np.median(quitacao) if quitacao.size else None, 'fracao_nunca': 1 - quitacao.size / res.mes_quitacao.size}
    return saida

def _renda(res, resumo, opcoes) -> dict:
    versoes = {'estrita': res.renda_extra_30d_dia90, 'ampla': res.renda_extra_30d_dia90_ampla}
    limiares = opcoes['limiares_renda']
    fontes = {k: v.mean() for k, v in res.renda_por_fonte.items()}
    total = sum(fontes.values())
    return {'limiares': limiares, 'curva': {k: [(x >= v).mean() for v in limiares] for k, x in versoes.items()}, 'versoes': {k: _media(x) for k, x in versoes.items()}, 'por_fonte': {k: {'media_bruta': v, 'fracao': v / total if total else 0.0} for k, v in fontes.items()}, 'primeiro_real_por_fonte': resumo.get('primeiro_real_por_fonte', {})}

def series_e_renda(cfg, politica, horizonte, semente, opcoes) -> tuple:
    res = simular(cfg, politica, opcoes['n_credito'], semente, horizonte, guardar_series=True)
    return (_series(cfg, res, horizonte, opcoes), _renda(res, resumir(res), opcoes))
