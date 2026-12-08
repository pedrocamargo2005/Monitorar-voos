"""Regras da viagem: decide se uma oferta serve e a marca (tarde, outra cidade, limite)."""


def mapa_aeroportos(cfg):
    """Código do aeroporto -> dados da cidade de origem."""
    mapa = {}
    for o in cfg["origens"]:
        for a in o["aeroportos"]:
            mapa[a] = o
    return mapa


def _h(txt):
    return (txt or "")[:5]


def ida_valida(v, cidade, cfg):
    if not v or not v.get("saida") or cidade is None:
        return False
    if v["conexoes"] > cfg["max_conexoes"]:
        return False
    if _h(v["saida"]) < cidade["ida_a_partir_de"]:
        return False
    if "+" in (v.get("chegada") or "") and _h(v["chegada"]) > cfg["ida_chegada_max_madrugada"]:
        return False
    return v.get("destino", "") in cfg["destino"]["aeroportos"] or not v.get("destino")


def volta_valida(v, cfg):
    if not v or not v.get("saida"):
        return False
    if v["conexoes"] > cfg["max_conexoes"]:
        return False
    if "+" in (v.get("chegada") or ""):
        return False
    return True


def volta_tarde(v, cfg):
    return cfg["volta_tarde_inicio"] <= _h(v["saida"]) <= cfg["volta_tarde_fim"]


def classificar(of, cfg):
    """Devolve a oferta completada com as marcações, ou None se não cumpre as regras."""
    mapa = mapa_aeroportos(cfg)
    cid_ida = mapa.get(of["ida"].get("origem"))
    cid_volta = mapa.get(of["volta"].get("destino"))
    if not ida_valida(of["ida"], cid_ida, cfg) or not volta_valida(of["volta"], cfg):
        return None
    if cid_volta is None:
        return None
    tarde = volta_tarde(of["volta"], cfg)
    if not tarde and not cfg["aceitar_volta_fora_da_tarde"]:
        return None
    mesma = cid_ida["regiao"] == cid_volta["regiao"]
    if not mesma and not cfg["aceitar_volta_para_outra_cidade"]:
        return None
    of = dict(of)
    of.update({
        "cidade_ida": cid_ida["nome"], "cidade_volta": cid_volta["nome"],
        "tarde": tarde, "mesma_cidade": mesma,
        "dentro_do_limite": of["total"] <= cfg["preco_maximo_total"],
    })
    return of


def ordenar(ofertas):
    """Mais barata primeiro; em caso de empate, volta à tarde e mesma cidade primeiro."""
    return sorted(ofertas, key=lambda o: (o["total"], not o["tarde"], not o["mesma_cidade"]))


def chave(of):
    i, v = of["ida"], of["volta"]
    return (f"{of['fonte']}|{i['companhia']} {i['origem']}-{i['destino']} {i['saida']}|"
            f"{v['companhia']} {v['origem']}-{v['destino']} {v['saida']}")
