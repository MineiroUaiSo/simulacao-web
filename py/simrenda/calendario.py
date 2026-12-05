from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
import numpy as np
HORIZONTE_MIN, HORIZONTE_MAX = (3, 120)
DIAS_FASE_DIARIA = 90
FERIADOS_FIXOS = {ano: frozenset((date(ano, mes, dia) for mes, dia in dias)) for ano, dias in {2026: ((1, 1), (2, 16), (2, 17), (4, 3), (4, 21), (5, 1), (6, 4), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25)), 2027: ((1, 1), (2, 8), (2, 9), (3, 26), (4, 21), (5, 1), (5, 27), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25))}.items()}
_DATAS_NACIONAIS = ((1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25))
_MOVEIS = (-48, -47, -2, 60)

@dataclass(frozen=True)
class Passos:
    data_ini: np.ndarray
    data_fim: np.ndarray
    tipo: np.ndarray
    indice_mes: np.ndarray
    dia_do_mes: np.ndarray
    semana: np.ndarray

def pascoa(ano: int) -> date:
    a = ano % 19
    b, c = divmod(ano, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    j = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * j) // 451
    mes, dia = divmod(h + j - 7 * m + 114, 31)
    return date(ano, mes, dia + 1)

def calcular_feriados(ano: int) -> frozenset:
    domingo = pascoa(ano)
    fixos = {date(ano, mes, dia) for mes, dia in _DATAS_NACIONAIS}
    moveis = {domingo + timedelta(days=n) for n in _MOVEIS}
    return frozenset(fixos | moveis)

def eh_dia_util(d: date) -> bool:
    feriados = FERIADOS_FIXOS.get(d.year) or calcular_feriados(d.year)
    return d.weekday() < 5 and d not in feriados

def ajustar_vencimento(d: date, regra: str) -> date:
    sentidos = {'posterior': 1, 'anterior': -1, 'igual': 0}
    if regra not in sentidos:
        raise ValueError(f'regra de vencimento inválida: {regra!r}')
    passo = timedelta(days=sentidos[regra])
    while passo and (not eh_dia_util(d)):
        d += passo
    return d

def dia_de_pagamento(ano: int, mes: int, dia: int) -> date:
    return date(ano, mes, min(dia, monthrange(ano, mes)[1]))

def dia_indice(data_inicio: date, d: date) -> int:
    return (d - data_inicio).days

def mes_indice(data_inicio: date, d: date) -> int:
    return (d.year - data_inicio.year) * 12 + d.month - data_inicio.month + 1

def _mes_numero(data_inicio: date, indice: int) -> tuple:
    anos, mes = divmod(data_inicio.month - 1 + indice - 1, 12)
    return (data_inicio.year + anos, mes + 1)

def _fim_do_mes(ano: int, mes: int) -> date:
    return date(ano, mes, monthrange(ano, mes)[1])

def _passos_diarios(data_inicio: date, fim: date) -> list:
    linhas = []
    for n in range(dia_indice(data_inicio, fim) + 1):
        d = data_inicio + timedelta(days=n)
        linhas.append((d, d, 'dia', mes_indice(data_inicio, d), d.day, n // 7))
    return linhas

def _passos_mensais(data_inicio: date, primeiro: int, ultimo: int) -> list:
    linhas = []
    for indice in range(primeiro, ultimo + 1):
        ano, mes = _mes_numero(data_inicio, indice)
        linhas.append((date(ano, mes, 1), _fim_do_mes(ano, mes), 'mes', indice, 0, -1))
    return linhas

def construir_passos(data_inicio: date, horizonte_meses: int) -> Passos:
    if not HORIZONTE_MIN <= horizonte_meses <= HORIZONTE_MAX:
        raise ValueError(f'horizonte fora de 3..120: {horizonte_meses}')
    dia_90 = data_inicio + timedelta(days=DIAS_FASE_DIARIA)
    fim_h = _fim_do_mes(*_mes_numero(data_inicio, horizonte_meses))
    curto = fim_h <= dia_90
    fim_diario = dia_90 if curto else _fim_do_mes(dia_90.year, dia_90.month)
    linhas = _passos_diarios(data_inicio, fim_diario)
    primeiro = mes_indice(data_inicio, fim_diario) + 1
    linhas += _passos_mensais(data_inicio, primeiro, horizonte_meses)
    ini, fim, tipo, mes, dia, semana = zip(*linhas)
    return Passos(np.array(ini, dtype='datetime64[D]'), np.array(fim, dtype='datetime64[D]'), np.array(tipo, dtype='<U3'), np.array(mes, dtype=np.int64), np.array(dia, dtype=np.int64), np.array(semana, dtype=np.int64))
