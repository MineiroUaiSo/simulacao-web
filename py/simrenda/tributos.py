import numpy as np
FAIXAS_ANEXO3 = ({'ate': 180000, 'aliquota': 0.06, 'deducao': 0}, {'ate': 360000, 'aliquota': 0.112, 'deducao': 9360}, {'ate': 720000, 'aliquota': 0.135, 'deducao': 17640}, {'ate': 1800000, 'aliquota': 0.16, 'deducao': 35640}, {'ate': 3600000, 'aliquota': 0.21, 'deducao': 125640}, {'ate': 4800000, 'aliquota': 0.33, 'deducao': 648000})
ORIGENS_SIMPLES = ('servico', 'assinatura')

def aliquota_simples_anexo3(rbt12, faixas=None):
    faixas = faixas or FAIXAS_ANEXO3
    rbt12 = np.asarray(rbt12, dtype=float)
    tetos = np.array([f['ate'] for f in faixas[:-1]], dtype=float)
    i = np.searchsorted(tetos, rbt12, side='left')
    nominal = np.array([f['aliquota'] for f in faixas], dtype=float)[i]
    deducao = np.array([f['deducao'] for f in faixas], dtype=float)[i]
    positivo = rbt12 > 0
    divisor = np.where(positivo, rbt12, 1.0)
    efetiva = (rbt12 * nominal - deducao) / divisor
    return np.where(positivo, efetiva, faixas[0]['aliquota'])

def tributo_renda_extra(receita, rbt12, origem, par, faixas=None):
    receita = np.asarray(receita, dtype=float)
    if origem == 'dev':
        return receita * par['dev_carga_tributaria']
    if origem not in ORIGENS_SIMPLES:
        raise ValueError(f'origem desconhecida: {origem!r}')
    aliquota = aliquota_simples_anexo3(rbt12, faixas)
    return receita * (aliquota + par['custo_fator_r'])

def custo_gateway(receita, par):
    return np.asarray(receita, dtype=float) * par['taxa_gateway']

def liquido_plantao_base(bruto, rbt12, faixas=None):
    bruto = np.asarray(bruto, dtype=float)
    return bruto * (1.0 - aliquota_simples_anexo3(rbt12, faixas))
