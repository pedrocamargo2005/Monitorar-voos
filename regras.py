"""
Regras da viagem: decide se uma oferta serve e a marca (tarde, outra cidade, limite, datas).

Há dois tipos de oferta:
- dentro das regras: ida na noite do dia 26 (horário mínimo de cada cidade) e volta no dia 30;
- alternativa (⚠️): qualquer outra combinação das datas flexíveis do config.json
  ("datas_flexiveis": idas de 26 a 28/05, volta só no dia 30). A ida NUNCA sai antes
  do horário da cidade na noite do dia 26; nos dias 27 e 28 vale qualquer horário.
  Serve para achar os dias mais baratos e para nenhuma cidade ficar sem preço.
"""


def mapa_aeroportos(cfg):
    """Código do aeroporto -> dados da cidade de origem."""
    mapa = {}
    for o in cfg["origens"]:
        for a in o["aeroportos"]:
            mapa[a] = o
    return mapa


def _h(txt):
    return (txt or "")[:5]


def datas_ida(cfg):
    flex = (cfg.get("datas_flexiveis") or {}).get("idas") or []
    return sorted(set(flex) | {cfg["data_ida"]})


def datas_volta(cfg):
    flex = (cfg.get("datas_flexiveis") or {}).get("voltas") or []
    return sorted(set(flex) | {cfg["data_volta"]})


def _chega_no_rio(v, cfg):
    return v.get("destino", "") in cfg["destino"]["aeroportos"] or not v.get("destino")


def ida_valida(v, cidade, cfg):
    """Ida dentro das regras: noite do dia principal, a partir do horário da cidade."""
    if not v or not v.get("saida") or cidade is None:
        return False
    if v.get("data", cfg["data_ida"]) != cfg["data_ida"]:
        return False
    if v["conexoes"] > cfg["max_conexoes"]:
        return False
    if _h(v["saida"]) < cidade["ida_a_partir_de"]:
        return False
    if "+" in (v.get("chegada") or "") and _h(v["chegada"]) > cfg["ida_chegada_max_madrugada"]:
        return False
    return _chega_no_rio(v, cfg)


def ida_flexivel_valida(v, cidade, cfg):
    """Ida em qualquer data flexível e qualquer horário (até 1 conexão, chegando no Rio)."""
    if not v or not v.get("saida") or cidade is None:
        return False
    if v.get("data") not in datas_ida(cfg) or v["conexoes"] > cfg["max_conexoes"]:
        return False
    # Nunca antes do horário combinado: não dá para sair antes da noite do dia principal
    if v["data"] < cfg["data_ida"]:
        return False
    if v["data"] == cfg["data_ida"] and _h(v["saida"]) < cidade["ida_a_partir_de"]:
        return False
    if "+" in (v.get("chegada") or "") and _h(v["chegada"]) > cfg["ida_chegada_max_madrugada"]:
        return False
    return _chega_no_rio(v, cfg)


# compatibilidade com a versão anterior
def ida_alternativa_valida(v, cidade, cfg):
    return ida_flexivel_valida(v, cidade, cfg)


def volta_valida(v, cfg):
    if not v or not v.get("saida"):
        return False
    if v["conexoes"] > cfg["max_conexoes"]:
        return False
    if "+" in (v.get("chegada") or ""):
        return False
    data = v.get("data") or cfg["data_volta"]
    if data not in datas_volta(cfg):
        return False
    minimo = ((cfg.get("datas_flexiveis") or {}).get("volta_a_partir_de") or {}).get(data)
    if minimo and _h(v["saida"]) < minimo:
        return False
    return True


def volta_tarde(v, cfg):
    return cfg["volta_tarde_inicio"] <= _h(v["saida"]) <= cfg["volta_tarde_fim"]


def ida_cedo(v, cfg):
    return _h(v["saida"]) <= (cfg.get("ida_alternativa") or {}).get("ate", "09:00")


def _base(of, cid_ida, cid_volta, cfg):
    of = dict(of)
    of.update({
        "cidade_ida": cid_ida["nome"], "cidade_volta": cid_volta["nome"],
        "tarde": volta_tarde(of["volta"], cfg),
        "mesma_cidade": cid_ida["regiao"] == cid_volta["regiao"],
        "dentro_do_limite": of["total"] <= cfg["preco_maximo_total"],
    })
    return of


def classificar(of, cfg):
    """Devolve a oferta completada com as marcações, ou None se não serve de jeito nenhum."""
    mapa = mapa_aeroportos(cfg)
    ida, volta = of["ida"], of["volta"]
    ida.setdefault("data", cfg["data_ida"])
    volta.setdefault("data", cfg["data_volta"])
    cid_ida = mapa.get(ida.get("origem"))
    cid_volta = mapa.get(volta.get("destino"))
    if cid_ida is None or cid_volta is None or not volta_valida(volta, cfg):
        return None
    mesma = cid_ida["regiao"] == cid_volta["regiao"]

    # 1) dentro das regras (datas principais, horário da noite)
    datas_principais = ida["data"] == cfg["data_ida"] and volta["data"] == cfg["data_volta"]
    if datas_principais and ida_valida(ida, cid_ida, cfg):
        tarde = volta_tarde(volta, cfg)
        if (tarde or cfg["aceitar_volta_fora_da_tarde"]) and (mesma or cfg["aceitar_volta_para_outra_cidade"]):
            r = _base(of, cid_ida, cid_volta, cfg)
            r["alternativa"] = False
            return r

    # 2) alternativa: outras datas e/ou outros horários
    if not ida_flexivel_valida(ida, cid_ida, cfg):
        return None
    r = _base(of, cid_ida, cid_volta, cfg)
    r.update({
        "alternativa": True,
        "outras_datas": not datas_principais,
        "ida_cedo": ida_cedo(ida, cfg),
    })
    return r


def _preferencia(o):
    # 1º voltar para a mesma cidade de onde saiu; 2º o menor preço; 3º volta à tarde
    return (not o["mesma_cidade"], o["total"], not o["tarde"])


def melhor_alternativa(ofertas):
    return sorted(ofertas, key=_preferencia)


def ordenar(ofertas):
    """Voltando para a mesma cidade primeiro; depois a mais barata; depois volta à tarde."""
    return sorted(ofertas, key=_preferencia)


def chave(of):
    i, v = of["ida"], of["volta"]
    return (f"{of['fonte']}|{i.get('data', '')} {i['companhia']} {i['origem']}-{i['destino']} {i['saida']}|"
            f"{v.get('data', '')} {v['companhia']} {v['origem']}-{v['destino']} {v['saida']}")
