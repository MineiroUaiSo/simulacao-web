import copy
import json
import math
import tempfile
from pathlib import Path
from simrenda.parametros import carregar
_CAMPOS = ('id', 'dist', 'valores', 'unidade', 'tag', 'fonte', 'cargas', 'descricao')

class ErroCenario(ValueError):
    pass

def _exigir(condicao, mensagem):
    if not condicao:
        raise ErroCenario(mensagem)

def ler(caminho) -> dict:
    try:
        return json.loads(Path(caminho).read_text(encoding='utf-8'))
    except OSError as erro:
        raise ErroCenario(f"não consegui ler '{caminho}': {erro.strerror}")
    except json.JSONDecodeError as erro:
        raise ErroCenario(f"'{caminho}' não é JSON válido: {erro}")

def _numero(x) -> bool:
    return isinstance(x, (int, float)) and (not isinstance(x, bool)) and math.isfinite(x)

def _compativel(novo, base) -> bool:
    if isinstance(base, bool):
        return isinstance(novo, bool)
    if _numero(base):
        return _numero(novo)
    return isinstance(novo, type(base))

def _fundir(base, extra):
    if not (isinstance(base, dict) and isinstance(extra, dict)):
        return copy.deepcopy(extra)
    novo = copy.deepcopy(base)
    for chave, valor in extra.items():
        novo[chave] = _fundir(base.get(chave), valor)
    return novo

def _conferir_valores(ident, base, novos):
    for campo, valor in novos.items():
        _exigir(campo in base['valores'], f"parâmetro '{ident}': campo desconhecido '{campo}' (existem: {', '.join(base['valores'])})")
        atual = base['valores'][campo]
        _exigir(_compativel(valor, atual), f"parâmetro '{ident}.{campo}': valor inválido {valor!r}")

def _parametro(cfg, ident, extra):
    _exigir(ident in cfg['parametros'], f"chave desconhecida: '{ident}'")
    _exigir(isinstance(extra, dict), f"parâmetro '{ident}': esperado um objeto JSON")
    estranhos = set(extra) - set(_CAMPOS)
    _exigir(not estranhos, f"parâmetro '{ident}': campo desconhecido {sorted(estranhos)}")
    base = cfg['parametros'][ident]
    novo = _fundir(base, extra)
    if novo['dist'] != base['dist']:
        novo['valores'] = copy.deepcopy(extra.get('valores', {}))
    else:
        _exigir(isinstance(extra.get('valores', {}), dict), f"parâmetro '{ident}': 'valores' deve ser um objeto")
        _conferir_valores(ident, base, extra.get('valores', {}))
    cfg['parametros'][ident] = novo

def _duvida(cfg, chave, valor):
    _exigir(chave in cfg['duvidas'], f"chave desconhecida: '{chave}'")
    item = cfg['duvidas'][chave]
    base = item['valor']
    _exigir(_compativel(valor, base), f"dúvida '{chave}': valor inválido {valor!r} (atual: {base!r})")
    if isinstance(base, str):
        aceitos = [base, *item.get('alternativas', [])]
        _exigir(valor in aceitos, f"dúvida '{chave}': valor inválido {valor!r}; aceitos: {', '.join(map(str, aceitos))}")
    item['valor'] = copy.deepcopy(valor)

def _aplicar_arquivo(cfg, extra):
    _exigir(isinstance(extra, dict), 'o cenário deve ser um objeto JSON')
    estranhos = [k for k in extra if k not in ('parametros', 'duvidas') and k[:1] != '_']
    _exigir(not estranhos, f'chave desconhecida no cenário: {estranhos}')
    for ident, trecho in extra.get('parametros', {}).items():
        _parametro(cfg, ident, trecho)
    for chave, valor in extra.get('duvidas', {}).items():
        if isinstance(valor, dict) and set(valor) == {'valor'}:
            valor = valor['valor']
        _duvida(cfg, chave, valor)

def _fixar(cfg, ident, valor):
    spec = cfg['parametros'][ident]
    _exigir(spec['dist'] != 'estrutura', f"'{ident}' é uma estrutura: use {ident}.campo=valor")
    if spec['dist'] == 'bern':
        return _parametro(cfg, ident, {'valores': {'p': valor}})
    if spec['dist'] == 'fixo':
        return _parametro(cfg, ident, {'valores': {'valor': valor}})
    _exigir(_numero(valor), f"'{ident}': valor inválido {valor!r}")
    cfg['parametros'][ident] = {**spec, 'dist': 'fixo', 'valores': {'valor': valor}, 'cargas': {}}

def _aplicar_set(cfg, texto):
    chave, sinal, bruto = texto.partition('=')
    _exigir(sinal and chave and bruto, f"--set espera chave=valor: '{texto}'")
    try:
        valor = json.loads(bruto)
    except json.JSONDecodeError:
        valor = bruto
    ident, ponto, campo = chave.partition('.')
    if ponto:
        extra = {campo: valor} if campo in _CAMPOS else {'valores': {campo: valor}}
        _parametro(cfg, ident, extra)
    elif chave in cfg['duvidas']:
        _duvida(cfg, chave, valor)
    else:
        _exigir(chave in cfg['parametros'], f"chave desconhecida: '{chave}'")
        _fixar(cfg, chave, valor)

def _validar(cfg):
    with tempfile.TemporaryDirectory() as pasta:
        caminho = Path(pasta) / 'cfg.json'
        caminho.write_text(json.dumps(cfg), encoding='utf-8')
        try:
            return carregar(caminho)
        except (ValueError, TypeError) as erro:
            raise ErroCenario(f'configuração inválida: {erro}')

def montar(base, extra=None, sets=()) -> dict:
    cfg = carregar(base)
    if extra is not None:
        _aplicar_arquivo(cfg, extra)
    for texto in sets:
        _aplicar_set(cfg, texto)
    return _validar(cfg)

def com_premissas(resultados: dict, cfg: dict) -> dict:
    return {**resultados, 'premissas': {'parametros': cfg['parametros'], 'duvidas': cfg['duvidas']}}
