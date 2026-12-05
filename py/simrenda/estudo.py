import time
from dataclasses import asdict, replace
import numpy as np
from simrenda import estudo_analises as analises
from simrenda.metricas import prova_estabilidade, resumir, rodar_ate_convergir
from simrenda.motor import simular
from simrenda.parametros import aplicar_duvida, duvida, estrutura
from simrenda.politicas import Politica, grade, ordenar, recomendar
NADA, CORTES = ('nao_fazer_nada', 'so_cortes_e_extra')
_AMOSTRAS = ('n_triagem', 'n_min', 'n_max', 'lote', 'tol_prob', 'tol_reais', 'n_ese', 'n_credito')

def limpar(x):
    if isinstance(x, dict):
        return {str(k): limpar(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, np.ndarray)):
        return [limpar(v) for v in x]
    if isinstance(x, (bool, np.bool_)):
        return bool(x)
    if isinstance(x, (int, np.integer)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return float(x) if np.isfinite(x) else None
    return x

def _opcoes(cfg, rapido, pedidas: dict) -> dict:
    opcoes = estrutura(cfg, 'estudo')
    if rapido:
        opcoes.update(opcoes['rapido'])
    opcoes.update({k: v for k, v in pedidas.items() if v is not None})
    n_fixo = opcoes.get('n_fixo')
    if n_fixo:
        opcoes.update(n_min=n_fixo, n_max=n_fixo, lote=n_fixo, alvo_prova=min(opcoes['alvo_prova'], 2 * n_fixo))
    return opcoes

def _triagem(cfg, horizonte, semente, opcoes, progresso):
    politicas = grade(cfg, horizonte)
    progresso(f"triagem: {len(politicas)} políticas, N={opcoes['n_triagem']}")
    resumos, amostras = ({}, {})
    for p in politicas:
        res = simular(cfg, p, opcoes['n_triagem'], semente, horizonte)
        resumos[p.nome] = resumir(res)
        amostras[p.nome] = {'meta_atingida': res.meta_atingida}
    return ({p.nome: p for p in politicas}, resumos, amostras)

def _referencias(cfg) -> dict:
    opcoes = estrutura(cfg, 'grade_politicas')
    return {NADA: Politica(), CORTES: Politica(plantoes_extras_mes=max(opcoes['extras']), corte_cartao_mes=max(opcoes['corte']))}

def _elegivel(cfg, politica, outro) -> bool:
    opcoes = estrutura(cfg, 'grade_politicas')
    return politica.marketing_total in opcoes['marketing'] and politica.plantoes_extras_mes in opcoes['extras'] and (politica.corte_cartao_mes in opcoes['corte']) and (politica.mix in opcoes['mixes']) and (outro in (None, politica.outro_telemedicina))

def _recomendador(cfg, finalistas, outro):
    elegiveis = {k for k, p in finalistas.items() if _elegivel(cfg, p, outro)}

    def escolher(resumos, limiar, amostras=None):
        dentro = {k: v for k, v in resumos.items() if k in elegiveis}
        return recomendar(dentro or resumos, limiar, amostras)
    return escolher

def _finalistas(cfg, politicas, resumos, limiares, top_k, outro=None) -> dict:
    principal, secundario = limiares
    nomes = ordenar(resumos, principal)[:top_k]
    nomes.append(ordenar(resumos, secundario)[0])
    escolhidas = [politicas[k] for k in dict.fromkeys(nomes)]
    if duvida(cfg, 'escopo') == 'conjunto' and outro is not False:
        variantes = [replace(p, outro_telemedicina=True) for p in escolhidas]
        escolhidas = variantes if outro else escolhidas + variantes
    final = _referencias(cfg)
    usadas = set(final.values())
    final.update({p.nome: p for p in escolhidas if p not in usadas})
    return final

def _rodar_final(cfg, finalistas, horizonte, semente, limiares, opcoes, progresso, outro=None):
    progresso(f'final: {len(finalistas)} políticas')
    recomendador = _recomendador(cfg, finalistas, outro)

    def escolher(resumos):
        return recomendador(resumos, limiares[0])['politica']
    rodada = rodar_ate_convergir(cfg, finalistas, semente, horizonte, opcoes['n_min'], opcoes['n_max'], opcoes['lote'], opcoes['tol_prob'], opcoes['tol_reais'], escolher=escolher)
    escolhas = [recomendador(rodada['resumos'], lim, rodada['amostras']) for lim in limiares]
    rodada['recomendada'] = escolhas[0]['politica']
    progresso(f"final: N*={rodada['n_estrela']} convergiu={rodada['convergiu']}; prova de estabilidade")
    prova = prova_estabilidade(cfg, finalistas, rodada, semente, horizonte, opcoes['lote'], opcoes['alvo_prova'], escolher=escolher)
    return (rodada, escolhas, prova)

def _escolha(escolha, finalistas, resumos, limiar) -> dict:
    nome = escolha['politica']
    return {**escolha, 'limiar': limiar, 'campos': asdict(finalistas[nome]), 'resumo': resumos[nome]}

def _fronteira(resumos) -> list:
    return [{'politica': k, 'p_meta': r['p_meta']['valor'], 'p_ruina': r['p_ruina']['valor']} for k, r in resumos.items()]

def _cronometrar(tempos, nome, funcao, *args):
    inicio = time.perf_counter()
    saida = funcao(*args)
    tempos[nome] = round(time.perf_counter() - inicio, 2)
    return saida

def _analisar(cfg, rec, finalistas, triagem, rodada, horizonte, semente, opcoes, tempos, progresso) -> dict:
    politica = finalistas[rec]
    comum = (horizonte, semente, opcoes)
    progresso('crédito do dia 25 e marketing')
    saida = {'credito_dia25': _cronometrar(tempos, 'credito', analises.credito_dia25, cfg, {'recomendada': politica, NADA: finalistas[NADA]}, *comum)}
    saida['marketing'] = _cronometrar(tempos, 'marketing', analises.marketing, cfg, politica, triagem, *comum)
    progresso('"E se"')
    saida['e_se'] = _cronometrar(tempos, 'e_se', analises.e_se, cfg, politica, *comum)
    saida['tornado'] = analises.tornado_final(rodada['amostras'][rec], opcoes)
    progresso('séries e curvas de renda')
    series, renda = _cronometrar(tempos, 'series', analises.series_e_renda, cfg, politica, *comum)
    saida.update(series=series, renda=renda)
    return saida

def executar(cfg, horizonte, semente, n_triagem=None, n_min=None, n_max=None, lote=None, tol_prob=None, tol_reais=None, n_fixo=None, escopo=None, progresso=print, rapido=False, n_ese=None, n_credito=None, outro=None) -> dict:
    inicio = time.perf_counter()
    if escopo is not None:
        cfg = aplicar_duvida(cfg, 'escopo', escopo)
    pedidas = dict(zip((*_AMOSTRAS, 'n_fixo'), (n_triagem, n_min, n_max, lote, tol_prob, tol_reais, n_ese, n_credito, n_fixo)))
    opcoes = _opcoes(cfg, rapido, pedidas)
    limiares = (duvida(cfg, 'ruina_maxima_aceita'), duvida(cfg, 'ruina_maxima_secundaria'))
    tempos = {}
    politicas, resumos, _ = _cronometrar(tempos, 'triagem', _triagem, cfg, horizonte, semente, opcoes, progresso)
    finalistas = _finalistas(cfg, politicas, resumos, limiares, opcoes['top_k'], outro)
    rodada, escolhas, prova = _cronometrar(tempos, 'final', _rodar_final, cfg, finalistas, horizonte, semente, limiares, opcoes, progresso, outro)
    triagem = {k: {'campos': asdict(politicas[k]), 'resumo': r} for k, r in resumos.items()}
    saida = {'meta': {'horizonte_meses': horizonte, 'semente': semente, 'escopo': duvida(cfg, 'escopo'), 'rapido': rapido, 'opcoes': {k: opcoes.get(k) for k in (*_AMOSTRAS, 'n_fixo')}}, 'triagem': triagem, 'final': {'politicas': {k: asdict(p) for k, p in finalistas.items()}, 'resumos': rodada['resumos']}, 'recomendada': _escolha(escolhas[0], finalistas, rodada['resumos'], limiares[0]), 'recomendada_5pct': _escolha(escolhas[1], finalistas, rodada['resumos'], limiares[1]), 'convergencia': {k: rodada[k] for k in ('n_estrela', 'convergiu', 'historico')}, 'prova_estabilidade': prova, 'fronteira': _fronteira(resumos), **_analisar(cfg, rodada['recomendada'], finalistas, triagem, rodada, horizonte, semente, opcoes, tempos, progresso)}
    tempos['total'] = round(time.perf_counter() - inicio, 2)
    saida['tempos_s'] = tempos
    progresso(f"estudo concluído em {tempos['total']} s")
    return limpar(saida)
