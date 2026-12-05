from dataclasses import dataclass
from itertools import product
from simrenda.metricas import ic_diferenca_pareada
from simrenda.parametros import estrutura

@dataclass(frozen=True)
class Politica:
    marketing_total: float = 0
    plantoes_extras_mes: int = 0
    corte_cartao_mes: float = 0
    mix: str = 'M0'
    outro_telemedicina: bool = False
    credito_dia25: str = 'ponte_outro_cartao'

    @property
    def nome(self) -> str:
        return f'mkt{self.marketing_total:g}_ex{self.plantoes_extras_mes}_corte{self.corte_cartao_mes:g}_{self.mix}_outro{int(self.outro_telemedicina)}_{self.credito_dia25}'

def _aceita_marketing(mixes: dict, mix: str) -> bool:
    fracoes = mixes['fracoes'][mix]
    return any((fracoes.get(f, 0) > 0 for f in mixes['aceitam_marketing']))

def validar(politica: Politica, cfg: dict, horizonte_meses: int) -> dict:
    mixes = estrutura(cfg, 'mixes')
    if politica.mix not in mixes['fracoes']:
        raise ValueError(f'mix desconhecido: {politica.mix!r}')
    fracoes = mixes['fracoes'][politica.mix]
    minimo = mixes['horizonte_acima_de'].get(politica.mix, 0)
    if horizonte_meses <= minimo:
        raise ValueError(f'{politica.mix} exige horizonte > {minimo} meses')
    opcoes = estrutura(cfg, 'extra_plantao')['opcoes_por_mes']
    if politica.plantoes_extras_mes not in opcoes:
        raise ValueError(f'plantoes_extras_mes fora de {opcoes}')
    if politica.marketing_total < 0:
        raise ValueError('marketing_total negativo')
    if politica.marketing_total > 0 and (not _aceita_marketing(mixes, politica.mix)):
        raise ValueError(f'marketing > 0 sem fonte que o aceite no mix {politica.mix}')
    return fracoes

def grade(cfg: dict, horizonte_meses: int) -> list[Politica]:
    opcoes, mixes = (estrutura(cfg, 'grade_politicas'), estrutura(cfg, 'mixes'))
    saida = []
    for marketing, extras, corte, mix in product(opcoes['marketing'], opcoes['extras'], opcoes['corte'], opcoes['mixes']):
        if horizonte_meses <= mixes['horizonte_acima_de'].get(mix, 0):
            continue
        if marketing > 0 and (not _aceita_marketing(mixes, mix)):
            continue
        politica = Politica(marketing, extras, corte, mix)
        validar(politica, cfg, horizonte_meses)
        saida.append(politica)
    return saida

def _desempate(resumo: dict) -> tuple:
    horas = resumo.get('horas_max_semana') or {}
    return (resumo['divida_max']['p95'], horas.get('p50', 0.0))

def _empatadas(melhor: str, seguras: list, amostras) -> list:
    if amostras is None:
        return []
    saida = []
    for nome in seguras:
        if nome == melhor:
            continue
        _, lo, hi = ic_diferenca_pareada(amostras[melhor]['meta_atingida'], amostras[nome]['meta_atingida'])
        if lo <= 0 <= hi:
            saida.append(nome)
    return saida

def ordenar(resumos: dict, ruina_maxima: float) -> list[str]:

    def chave(nome):
        r = resumos[nome]
        p_meta, p_ruina = (r['p_meta']['valor'], r['p_ruina']['valor'])
        if r['p_ruina']['hi'] <= ruina_maxima:
            return (0, -p_meta, *_desempate(r))
        return (1, p_ruina, -p_meta, *_desempate(r))
    return sorted(resumos, key=chave)

def recomendar(resumos: dict, ruina_maxima: float, amostras=None) -> dict:
    melhor = ordenar(resumos, ruina_maxima)[0]
    seguras = [k for k, r in resumos.items() if r['p_ruina']['hi'] <= ruina_maxima]
    if not seguras:
        return {'politica': melhor, 'nenhuma_respeita_limiar': True, 'empates': [], 'motivo': f'nenhuma respeita P(ruína) <= {ruina_maxima:.0%}; escolhida a de menor P(ruína)'}
    empates = _empatadas(melhor, seguras, amostras)
    escolhida = min([melhor, *empates], key=lambda k: _desempate(resumos[k]))
    motivo = f'maior P(meta) com P(ruína) <= {ruina_maxima:.0%}'
    if empates:
        motivo += '; empate estatístico decidido por menor dívida máxima P95 e menos horas'
    return {'politica': escolhida, 'nenhuma_respeita_limiar': False, 'empates': [k for k in [melhor, *empates] if k != escolhida], 'motivo': motivo}
