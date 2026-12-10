"""
MaxMilhas — busca de ida e volta (RT).

A página de resultados carrega as ofertas de um serviço próprio do site
(bff-mall.maxmilhas.com.br/.../offers/...). Lemos essas respostas, que já vêm
organizadas por trecho (ida = bound 0, volta = bound 1) e com o preço total.

Preço: usamos o total que o site mostra (com desconto no PIX) e anotamos
também o valor sem o desconto.
"""
import re
import time

from . import base

NOME = "maxmilhas"
ROTULO = "MaxMilhas"
COMPANHIAS = {"G3": "Gol", "LA": "LATAM", "JJ": "LATAM", "AD": "Azul"}


def url_busca(origem, cfg, data_ida=None, data_volta=None):
    return (f"https://www.maxmilhas.com.br/busca-passagens-aereas/RT/{origem}/"
            f"{cfg['destino']['codigo_busca']}/{data_ida or cfg['data_ida']}/{data_volta or cfg['data_volta']}/1/0/0/EC")


def _hora(dt_txt, dias=0):
    # O site manda o horário local com um "Z" no fim; usamos o HH:MM como está.
    h = (dt_txt or "")[11:16]
    return h + ("+1" if dias and int(dias) > 0 else "")


def _trecho(b, data, link):
    cias = {s.get("operatingAirlineCode") or s.get("marketingAirlineCode") for s in b.get("segments", [])}
    nomes = sorted({COMPANHIAS.get(c, c) for c in cias if c}) or [COMPANHIAS.get(b.get("carrier"), b.get("carrier"))]
    return base.voo(NOME, "/".join(nomes), b["departure"]["locationCode"], b["arrival"]["locationCode"], data,
                    _hora(b["departure"]["dateTime"]), _hora(b["arrival"]["dateTime"], b.get("daysDifference")),
                    b.get("totalStops", 0), None, link)


def _ler_ofertas(dados, cfg, link, data_ida, data_volta):
    saida = []
    for o in dados.get("offers") or []:
        # Cada oferta é uma tarifa com várias opções de voo: todas as opções de ida
        # (bound 0) combinam com todas as opções de volta (bound 1), pelo mesmo preço.
        bounds = o.get("bounds") or []
        idas = [b for b in bounds if b.get("number") == 0]
        voltas = [b for b in bounds if b.get("number") == 1]
        precos = (o.get("priceDetails") or {}).get("totalPrices") or {}
        total = precos.get("total")
        if not total or not idas or not voltas:
            continue
        desconto = precos.get("totalDiscounts") or 0
        for bi in idas:
            for bv in voltas:
                of = base.oferta(NOME, _trecho(bi, data_ida, link),
                                 _trecho(bv, data_volta, link), total, link)
                if desconto:
                    of["obs"] = f"preço no PIX; sem PIX R$ {int(round(total + desconto)):,}".replace(",", ".")
                saida.append(of)
    return saida


def _codigos(origens):
    codigos = []
    for o in origens:
        if o["codigo_busca"] not in codigos:
            codigos.append(o["codigo_busca"])
    if "SAO" in codigos and "VCP" in codigos:
        codigos.remove("VCP")  # na MaxMilhas, "SAO" já inclui Campinas (VCP)
    return codigos


def pesquisar(ctx, cfg, origens, log, prazo, pares_sugeridos=(), cache=None):
    """
    origens: cidades pesquisadas nas datas principais (ida 26, volta 30).
    pares_sugeridos: [(cidade, ida, volta)] com os dias mais baratos que o Google achou;
      a MaxMilhas confere esses dias também (até "maxmilhas_buscas_por_rodada").
    cache: leituras anteriores por busca (arquivo cache_maxmilhas.json), reaproveitadas
      por "validade_horas", para o quadro de melhores dias ficar completo.
    """
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    agora = datetime.now(ZoneInfo("America/Sao_Paulo"))
    flex = cfg.get("datas_flexiveis") or {}
    validade = timedelta(hours=flex.get("validade_horas", 36))
    cache = cache if cache is not None else {}
    codigo_da_cidade = {o["nome"]: o["codigo_busca"] for o in cfg["origens"]}
    if codigo_da_cidade.get("Campinas") == "VCP" and "São Paulo" in codigo_da_cidade:
        codigo_da_cidade["Campinas"] = codigo_da_cidade["São Paulo"]  # "SAO" já inclui Viracopos

    buscas = [(c, cfg["data_ida"], cfg["data_volta"]) for c in _codigos(origens)]
    extras = []
    for cidade, ida, volta in pares_sugeridos:
        b = (codigo_da_cidade.get(cidade), ida, volta)
        if b[0] and b not in buscas and b not in extras:
            antigo = cache.get("|".join(b))
            # não repete uma busca feita há menos de 12 h
            if antigo and agora - datetime.fromisoformat(antigo["quando"]) < timedelta(hours=12):
                continue
            extras.append(b)
    buscas += extras[:int(flex.get("maxmilhas_buscas_por_rodada", 6))]

    ofertas, lidas = [], 0
    feitas = set()
    for n, (cod, data_ida, data_volta) in enumerate(buscas):
        rotulo = f"{cod} {data_ida[8:10]}/{data_ida[5:7]}–{data_volta[8:10]}/{data_volta[5:7]}"
        if time.time() > prazo - 90:
            log(f"    MaxMilhas {rotulo}: pulada (tempo da rodada acabando)")
            break
        if n:
            time.sleep(cfg["pausa_entre_pesquisas_segundos"])
        link = url_busca(cod, cfg, data_ida, data_volta)
        page = ctx.new_page()
        respostas = []

        vistos = []

        def guardar(r):
            # qualquer resposta do serviço da MaxMilhas que traga uma lista de ofertas com trechos
            if "maxmilhas" not in r.url or r.status != 200:
                return
            if "json" not in (r.headers.get("content-type") or ""):
                return
            vistos.append(r.url.split("?")[0][-70:])
            try:
                dados = r.json()
            except Exception:  # noqa: BLE001
                return
            if isinstance(dados, dict) and isinstance(dados.get("offers"), list) and \
                    any(isinstance(o, dict) and isinstance(o.get("bounds"), list) for o in dados["offers"][:3] or [{"bounds": []}]):
                respostas.append(dados)

        page.on("response", guardar)
        try:
            page.goto(link, wait_until="domcontentloaded", timeout=60000)
            time.sleep(6)
            base.checar_bloqueio(page)
            # espera as ofertas pararem de chegar: até ~90 s, termina quando passa
            # 15 s sem chegar resposta nova depois de já ter ofertas
            inicio, ultima_qtd, ultima_mudanca = time.time(), 0, time.time()
            while time.time() - inicio < 90:
                time.sleep(3)
                if len(respostas) != ultima_qtd:
                    ultima_qtd, ultima_mudanca = len(respostas), time.time()
                com_ofertas = any((d.get("offers") or []) for d in respostas)
                if com_ofertas and time.time() - ultima_mudanca > 15:
                    break
            if not respostas:
                base.checar_bloqueio(page)
                base.salvar_print(page, f"maxmilhas_{cod}_{data_ida}_{data_volta}")
                txt = page.evaluate("document.body ? document.body.innerText : ''")
                m = re.search(r"(\d+) voos? encontrados?", txt)
                log(f"    MaxMilhas {rotulo}: nenhuma resposta de ofertas"
                    + (f" (a página diz: {m.group(0)})" if m else "")
                    + f"; respostas do site vistas: {sorted(set(vistos))[:8]}")
                continue
            diag = [len(d.get("offers") or []) for d in respostas]
            log(f"    MaxMilhas {rotulo}: {len(respostas)} respostas do site, ofertas por resposta: {diag[:12]}")
            achadas = []
            for dados in respostas:
                achadas += _ler_ofertas(dados, cfg, link, data_ida, data_volta)
            unicas = {}
            for of in achadas:
                k = (of["ida"]["origem"], of["ida"]["saida"], of["ida"]["companhia"],
                     of["volta"]["destino"], of["volta"]["saida"], of["volta"]["companhia"])
                if k not in unicas or unicas[k]["total"] > of["total"]:
                    unicas[k] = of
            novas = sorted(unicas.values(), key=lambda o: o["total"])
            ofertas += novas
            cache["|".join((cod, data_ida, data_volta))] = {"quando": agora.isoformat(timespec="minutes"),
                                                             "ofertas": novas[:40]}
            feitas.add("|".join((cod, data_ida, data_volta)))
            lidas += 1
            log(f"    MaxMilhas {rotulo}: {len(unicas)} ofertas de ida e volta")
        finally:
            page.close()

    if lidas == 0:
        raise RuntimeError("nenhuma busca da MaxMilhas devolveu ofertas")
    # leituras anteriores ainda válidas (outras datas e cidades)
    reaproveitadas = 0
    for k, antigo in list(cache.items()):
        if agora - datetime.fromisoformat(antigo["quando"]) > validade:
            del cache[k]
            continue
        if k not in feitas:
            ofertas += antigo["ofertas"]
            reaproveitadas += 1
    return ofertas, {"buscas_lidas": lidas, "buscas_reaproveitadas": reaproveitadas,
                     "buscas": [f"{c} {i}/{v}" for c, i, v in buscas]}
