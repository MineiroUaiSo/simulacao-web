import json

from simrenda import cenario, estudo
from simrenda.parametros import carregar


def _montar(texto, sets):
    with open("cfg.json", "w", encoding="utf-8") as f:
        f.write(texto)
    carregar("cfg.json")
    return cenario.montar("cfg.json", None, list(sets))


def validar(texto, sets_json):
    """Valida o arquivo mais os ajustes; devolve ``{"ok": bool, "erro": str}``."""
    try:
        _montar(texto, json.loads(sets_json))
    except (ValueError, TypeError, KeyError, AttributeError) as erro:
        return json.dumps({"ok": False, "erro": f"{erro}"})
    return json.dumps({"ok": True, "erro": ""})


def executar(texto, sets_json, opcoes_json, avisar):
    cfg = _montar(texto, json.loads(sets_json))
    o = json.loads(opcoes_json)
    original, feitas = estudo.simular, [0]

    def contar(*args, **kwargs):
        feitas[0] += 1
        avisar("sim", str(feitas[0]))
        return original(*args, **kwargs)

    estudo.simular = contar
    try:
        r = estudo.executar(
            cfg, int(o["horizonte"]), int(o["semente"]),
            n_fixo=o.get("n") or None, rapido=bool(o["rapido"]),
            progresso=lambda m: avisar("fase", str(m)))
    finally:
        estudo.simular = original
    r["mixes"] = cfg["parametros"]["mixes"]["valores"]
    return json.dumps(r, ensure_ascii=False, allow_nan=False)
