from dataclasses import dataclass, field
import numpy as np
CARTAO = ('ponte_outro_cartao', 'rotativo', 'parcelado_cartao', 'atraso_fatura')
FORA_DO_CARTAO = ('pessoal', 'composicao_dividas', 'giro_pj', 'desconto_recebiveis_pj')
INSTRUMENTOS = CARTAO + FORA_DO_CARTAO
PARCELADOS = ('parcelado_cartao',) + FORA_DO_CARTAO
COM_ATRASO = ('atraso_fatura', 'inadimplencia')
COM_TETO_LEGAL = CARTAO + ('inadimplencia',)
_CENTAVO = 1e-06
_DIAS_MES = 30
_DIAS_MAX_IOF = 365
_SEM_DATA = -1

@dataclass
class Conta:
    saldo: np.ndarray
    principal: np.ndarray
    original: np.ndarray
    encargos: np.ndarray
    juros_comp: np.ndarray
    taxa_am: np.ndarray
    vencimento: np.ndarray
    inicio: np.ndarray
    parcela: np.ndarray
    parcela_aberta: np.ndarray
    idade_iof: np.ndarray

def _conta_vazia(n):
    zeros = {nome: np.zeros(n) for nome in Conta.__dataclass_fields__}
    zeros['vencimento'] = np.full(n, _SEM_DATA)
    zeros['inicio'] = np.full(n, _SEM_DATA)
    return Conta(**zeros)

@dataclass
class EstadoCredito:
    contas: dict
    limite_usado: np.ndarray
    credito_tomado: np.ndarray
    credito_pago: np.ndarray
    juros_e_encargos: np.ndarray
    ponte_modo: str = 'taxa_unica'
    dia: int = field(default=0)

    @classmethod
    def novo(cls, n, ponte_modo='taxa_unica'):
        if ponte_modo not in ('taxa_unica', 'mensal'):
            raise ValueError(f'ponte_modo inválido: {ponte_modo}')
        contas = {nome: _conta_vazia(n) for nome in INSTRUMENTOS + ('inadimplencia',)}
        return cls(contas, *(np.zeros(n) for _ in range(4)), ponte_modo=ponte_modo)

    @property
    def inadimplencia(self):
        return self.contas['inadimplencia'].saldo

def custo_ponte_taxa_unica(valor, taxa):
    return np.asarray(valor, float) * taxa

def juros_periodo(saldo, taxa_am, dias):
    fator = (1 + np.asarray(taxa_am, float)) ** (np.asarray(dias) / _DIAS_MES)
    return np.asarray(saldo, float) * (fator - 1)

def iof(valor, dias, taxa_dia=8.2e-05, taxa_fixa=0.0038):
    dias = np.minimum(dias, _DIAS_MAX_IOF)
    return np.asarray(valor, float) * (taxa_dia * dias + taxa_fixa)

def aplicar_teto_legal(encargos_acum, principal_original, teto=1.0):
    return np.minimum(encargos_acum, np.asarray(principal_original) * teto)

def _taxa(nome, par):
    if nome == 'atraso_fatura' or nome == 'inadimplencia':
        return par['rotativo'] + par['atraso_mora_am']
    return par[nome]

def _lancar(estado, nome, valor, par):
    conta = estado.contas[nome]
    if nome in COM_TETO_LEGAL:
        total = aplicar_teto_legal(conta.encargos + valor, conta.original, par['teto_legal_cartao'])
        valor = np.maximum(total - conta.encargos, 0)
    conta.encargos += valor
    conta.saldo += valor
    estado.juros_e_encargos += valor
    return valor

def _lancar_iof(estado, nome, valor):
    estado.contas[nome].saldo += valor
    estado.juros_e_encargos += valor

def _prazo(nome, par):
    return np.maximum(par[f'{nome}_prazo_meses'], 1)

def _abrir(estado, nome, valor, par, dia, vencimento):
    conta = estado.contas[nome]
    usa = valor > 0
    nova = usa & (conta.saldo <= _CENTAVO)
    padrao = dia if nome in COM_ATRASO else dia + _DIAS_MES
    venc = padrao if vencimento is None else vencimento
    conta.vencimento = np.where(nova, venc, conta.vencimento)
    conta.inicio = np.where(nova, dia, conta.inicio)
    conta.idade_iof = np.where(nova, 0, conta.idade_iof)
    conta.taxa_am = np.where(usa, _taxa(nome, par), conta.taxa_am)
    conta.saldo += valor
    conta.principal += valor
    conta.original += valor
    estado.credito_tomado += valor
    if nome in PARCELADOS:
        conta.parcela += valor / _prazo(nome, par)
        conta.parcela_aberta = np.where(nova, conta.parcela, conta.parcela_aberta)

def _cobrar_na_contratacao(estado, nome, valor, par):
    if nome == 'ponte_outro_cartao':
        if estado.ponte_modo == 'taxa_unica':
            _lancar(estado, nome, custo_ponte_taxa_unica(valor, par[nome]), par)
        return
    if nome in COM_ATRASO:
        _lancar(estado, nome, valor * par['atraso_multa'], par)
    _lancar_iof(estado, nome, valor * par['iof_credito_fixo'])

def usar_limite(estado, valor, par):
    valor = np.maximum(valor, 0)
    livre = np.maximum(par['limite_cartao_disponivel'] - estado.limite_usado, 0)
    usado = np.minimum(valor, livre)
    estado.limite_usado = estado.limite_usado + usado
    return valor - usado

def liberar_limite(estado, valor):
    estado.limite_usado = np.maximum(estado.limite_usado - valor, 0)

def _cabe(estado, valor, instrumento, par, aprovado):
    if instrumento in CARTAO:
        return valor - usar_limite(estado, valor, par)
    if aprovado is None:
        raise ValueError(f"'{instrumento}' exige o vetor 'aprovado'")
    aberto = sum((estado.contas[i].principal for i in FORA_DO_CARTAO))
    livre = np.maximum(par['teto_emprestimo'] - aberto, 0)
    return np.where(aprovado, np.minimum(valor, livre), 0.0)

def tomar(estado, valor, instrumento, par, dia, aprovado=None, vencimento=None):
    if instrumento not in INSTRUMENTOS:
        raise KeyError(instrumento)
    valor = np.maximum(np.asarray(valor, float), 0)
    aceito = _cabe(estado, valor, instrumento, par, aprovado)
    estado.dia = dia
    _abrir(estado, instrumento, aceito, par, dia, vencimento)
    _cobrar_na_contratacao(estado, instrumento, aceito, par)
    return valor - aceito

def inadimplir(estado, valor, par, dia):
    valor = np.maximum(np.asarray(valor, float), 0)
    estado.dia = dia
    _abrir(estado, 'inadimplencia', valor, par, dia, None)
    _cobrar_na_contratacao(estado, 'inadimplencia', valor, par)

def _acumular_ponte(estado, dias, par):
    nome = 'ponte_outro_cartao'
    conta = estado.contas[nome]
    if estado.ponte_modo == 'mensal':
        conta.taxa_am = np.where(conta.saldo > 0, par[nome], conta.taxa_am)
        _lancar(estado, nome, juros_periodo(conta.saldo, par[nome], dias), par)
        return
    vencidos = np.clip(estado.dia - conta.vencimento, 0, dias)
    vencidos = np.where(conta.vencimento >= 0, vencidos, 0)
    _lancar(estado, nome, juros_periodo(conta.saldo, par['rotativo'], vencidos), par)

def _acumular_conta(estado, nome, dias, par):
    conta = estado.contas[nome]
    conta.taxa_am = np.where(conta.saldo > 0, _taxa(nome, par), conta.taxa_am)
    if nome in COM_ATRASO:
        base = np.where(conta.saldo > _CENTAVO, conta.principal + conta.juros_comp, 0)
        juros = juros_periodo(base, par['rotativo'], dias)
        conta.juros_comp += juros
        mora = conta.principal * par['atraso_mora_am'] * dias / _DIAS_MES
        _lancar(estado, nome, juros + mora, par)
    else:
        _lancar(estado, nome, juros_periodo(conta.saldo, _taxa(nome, par), dias), par)
    dias_iof = np.clip(_DIAS_MAX_IOF - conta.idade_iof, 0, dias)
    _lancar_iof(estado, nome, conta.principal * par['iof_credito_dia'] * dias_iof)
    conta.idade_iof += dias

def _converter_rotativo(estado, par):
    rot = estado.contas['rotativo']
    parc = estado.contas['parcelado_cartao']
    idade = estado.dia - rot.inicio
    muda = (rot.saldo > _CENTAVO) & (idade >= par['rotativo_dias_ate_parcelar'])
    if not muda.any():
        return
    nova = muda & (parc.saldo <= _CENTAVO)
    for campo in ('saldo', 'original', 'encargos'):
        getattr(parc, campo)[muda] += getattr(rot, campo)[muda]
    parc.principal[muda] += rot.principal[muda]
    parcela = rot.principal / _prazo('parcelado_cartao', par)
    parc.parcela += np.where(muda, parcela, 0)
    parc.parcela_aberta = np.where(nova, parc.parcela, parc.parcela_aberta)
    parc.vencimento = np.where(nova, estado.dia + _DIAS_MES, parc.vencimento)
    parc.inicio = np.where(nova, estado.dia, parc.inicio)
    parc.idade_iof = np.where(nova, rot.idade_iof, parc.idade_iof)
    parc.taxa_am = np.where(muda, par['parcelado_cartao'], parc.taxa_am)
    _zerar(rot, muda)

def acumular(estado, dias, par):
    estado.dia += dias
    _acumular_ponte(estado, dias, par)
    for nome in estado.contas:
        if nome != 'ponte_outro_cartao':
            _acumular_conta(estado, nome, dias, par)
    _converter_rotativo(estado, par)

def _zerar(conta, onde):
    for nome in Conta.__dataclass_fields__:
        vazio = _SEM_DATA if nome in ('vencimento', 'inicio') else 0
        getattr(conta, nome)[onde] = vazio

def _devido(nome, conta, dia):
    vencida = (conta.vencimento >= 0) & (conta.vencimento <= dia)
    if nome in PARCELADOS:
        encargos = np.maximum(conta.saldo - conta.principal, 0)
        valor = np.minimum(conta.parcela_aberta + encargos, conta.saldo)
    else:
        valor = conta.saldo
    return np.where(vencida, valor, 0.0)

def vencimentos_do_dia(estado, dia):
    return sum((_devido(n, c, dia) for n, c in estado.contas.items()))

def _abater(estado, nome, valor):
    conta = estado.contas[nome]
    encargos = np.maximum(conta.saldo - conta.principal, 0)
    do_principal = np.clip(valor - encargos, 0, conta.principal)
    conta.saldo = np.maximum(conta.saldo - valor, 0)
    conta.principal = conta.principal - do_principal
    conta.parcela_aberta = np.maximum(conta.parcela_aberta - do_principal, 0)
    conta.juros_comp = np.minimum(conta.juros_comp, np.maximum(conta.saldo - conta.principal, 0))
    estado.credito_pago += valor
    if nome in CARTAO:
        liberar_limite(estado, do_principal)
    _zerar(conta, conta.saldo <= _CENTAVO)

def _pagar_por_taxa(estado, caixa, exigivel):
    nomes = list(estado.contas)
    taxas = np.stack([estado.contas[n].taxa_am for n in nomes])
    ordem = np.argsort(-taxas, axis=0, kind='stable')
    tetos = np.stack([exigivel(n, estado.contas[n]) for n in nomes])
    ordenado = np.take_along_axis(tetos, ordem, axis=0)
    antes = np.cumsum(ordenado, axis=0) - ordenado
    caixa = np.maximum(np.asarray(caixa, float), 0)
    pagos = np.zeros_like(tetos)
    np.put_along_axis(pagos, ordem, np.clip(caixa - antes, 0, ordenado), axis=0)
    for nome, valor in zip(nomes, pagos):
        _abater(estado, nome, valor)
    return pagos.sum(axis=0)

def pagar(estado, caixa_livre, dia):
    estado.dia = dia
    pago = _pagar_por_taxa(estado, caixa_livre, lambda n, c: _devido(n, c, dia))
    for nome in PARCELADOS:
        conta = estado.contas[nome]
        quitada = (conta.vencimento >= 0) & (conta.vencimento <= dia) & (conta.parcela_aberta <= _CENTAVO)
        conta.vencimento = conta.vencimento + np.where(quitada, _DIAS_MES, 0)
        conta.parcela_aberta = np.where(quitada, np.minimum(conta.parcela, conta.principal), conta.parcela_aberta)
    return pago

def amortizar(estado, caixa_livre):

    def exigivel(nome, conta):
        if nome == 'ponte_outro_cartao' and estado.ponte_modo == 'taxa_unica':
            return _devido(nome, conta, estado.dia)
        return conta.saldo
    return _pagar_por_taxa(estado, caixa_livre, exigivel)

def divida_total(estado):
    return sum((c.saldo for c in estado.contas.values()))

def cet_mensal(valor, pagamentos):

    def vpl(taxa):
        return sum((v / (1 + taxa) ** (d / _DIAS_MES) for d, v in pagamentos)) - valor
    baixo, alto = (-0.99, 100.0)
    if vpl(baixo) < 0 or vpl(alto) > 0:
        raise ValueError('CET fora do intervalo de busca')
    for _ in range(200):
        meio = (baixo + alto) / 2
        baixo, alto = (meio, alto) if vpl(meio) > 0 else (baixo, meio)
    return (baixo + alto) / 2
