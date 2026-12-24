#!/usr/bin/env python3
"""
Monitor de passagens para o Rio de Janeiro.

Uso:
    python monitor.py --modo google                  # radar principal (Google Voos)
    python monitor.py --modo extras                  # MaxMilhas
    python monitor.py --modo extras --motivo comparacao

Lê config.json, guarda o estado em estado.json, o histórico em historico.json e
avisa pelo Discord (Secret DISCORD_WEBHOOK_URL).
"""
import argparse
import importlib
import json
import os
import sys
import time
import traceback
from datetime import datetime, date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

import discord
import regras
from fontes import base

RAIZ = Path(__file__).resolve().parent
CFG = json.loads((RAIZ / "config.json").read_text(encoding="utf-8"))
ESTADO_ARQ = RAIZ / "estado.json"
HIST_ARQ = RAIZ / "historico.json"
CACHE_ARQ = RAIZ / "cache_google.json"
CACHE_MM_ARQ = RAIZ / "cache_maxmilhas.json"
LOG_DIR = RAIZ / "logs"
FUSO = ZoneInfo("America/Sao_Paulo")

MODULOS = {
    "google": "fontes.google_voos",
    "maxmilhas": "fontes.maxmilhas",
}
ROTULOS = {"google": "Google Voos", "maxmilhas": "MaxMilhas"}

_linhas_log = []


def log(msg=""):
    print(msg, flush=True)
    _linhas_log.append(str(msg))


def agora():
    return datetime.now(FUSO)


def iso(dt):
    return dt.isoformat(timespec="minutes")


def ler_json(arq, padrao):
    try:
        return json.loads(arq.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return padrao


def salvar_json(arq, dados, compacto=False):
    if compacto:
        txt = json.dumps(dados, ensure_ascii=False, separators=(",", ":"))
    else:
        txt = json.dumps(dados, ensure_ascii=False, indent=1)
    arq.write_text(txt, encoding="utf-8")


def reais(v):
    return "—" if v is None else f"R$ {v:,}".replace(",", ".")


def descrever_voo(v):
    con = "direto" if v["conexoes"] == 0 else f"{v['conexoes']} conexão"
    preco = f" · {reais(v['preco'])}" if v.get("preco") else ""
    return f"{v['companhia'] or '?'} {v['origem']}→{v['destino']} {v['saida']}→{v['chegada']} ({con}){preco}"


def _dm(data):
    return f"{data[8:10]}/{data[5:7]}"


def descrever_oferta(of, com_link=True):
    obs = []
    if of.get("alternativa"):
        if of.get("outras_datas"):
            obs.append(f"OUTRAS DATAS: ida {_dm(of['ida']['data'])}, volta {_dm(of['volta']['data'])}")
        else:
            obs.append(f"ida às {of['ida']['saida']} (fora do horário pedido)")
    if not of["tarde"]:
        obs.append("volta FORA da tarde")
    if not of["mesma_cidade"]:
        obs.append(f"ida por {of['cidade_ida']}, volta para {of['cidade_volta']}")
    linhas = [f"💰 **{reais(of['total'])}** ida + volta — {ROTULOS.get(of['fonte'], of['fonte'])}"
              + (f"  ⚠️ {'; '.join(obs)}" if obs else "")]
    linhas.append(f"Ida {_dm(of['ida'].get('data') or CFG['data_ida'])}: {descrever_voo(of['ida'])}")
    linhas.append(f"Volta {_dm(of['volta'].get('data') or CFG['data_volta'])}: {descrever_voo(of['volta'])}")
    if of.get("obs"):
        linhas.append(f"({of['obs']})")
    if com_link and of.get("link"):
        linhas.append(f"<{of['link']}>")
    return "\n".join(linhas)


def resumo_por_cidade(estado):
    linhas = []
    for cidade, o in (estado.get("melhor_por_origem") or {}).items():
        if not o:
            linhas.append(f"• {cidade}: sem leitura de voos agora")
            continue
        marcas = []
        if o.get("alternativa"):
            marcas.append(f"ida {_dm(o['ida']['data'])} às {o['ida']['saida']}, volta {_dm(o['volta']['data'])}")
        if not o["tarde"]:
            marcas.append(f"volta às {o['volta']['saida']}")
        if not o["mesma_cidade"]:
            marcas.append(f"volta para {o['cidade_volta']}")
        linhas.append(f"• {cidade}: {reais(o['total'])} ({ROTULOS.get(o['fonte'], o['fonte'])})"
                      + (f" ⚠️ {', '.join(marcas)}" if marcas else ""))
    return "\n".join(linhas)


def estado_padrao():
    return {"versao": 2, "avisados": {}, "ultimo_resumo": "", "fontes": {},
            "melhor_atual": {}, "melhor_por_origem": {}, "ultima_busca": {}}


def info_fonte(estado, nome):
    f = estado["fontes"].setdefault(nome, {})
    f.setdefault("rotulo", ROTULOS.get(nome, nome))
    f.setdefault("status", "ainda não rodou")
    for k in ("ultima_ok", "ultima_tentativa", "primeira_tentativa", "ultimo_erro", "ultima_leitura",
              "melhor", "melhor_tarde"):
        f.setdefault(k, None)
    f.setdefault("ofertas", [])
    f.setdefault("alerta_sem_funcionar_enviado", False)
    return f


def origens_extras(estado):
    """
    Devolve (cidades com ida na noite do dia 26, pares de dias sugeridos).
    Usa a última leitura do Google: as cidades que têm voo à noite são pesquisadas nas
    datas principais, e os dias mais baratos que o Google achou são conferidos na MaxMilhas.
    """
    g = estado["fontes"].get("google", {})
    cidades = set(g.get("cidades_com_ida_valida") or [])
    if CFG.get("fontes_extras_origens") == "todas" or not cidades:
        normais = CFG["origens"]
    else:
        normais = [o for o in CFG["origens"] if o["nome"] in cidades]
    pares = [tuple(p[:3]) for p in (g.get("melhores_pares") or [])]
    # cidades sem voo na noite do dia 26: confere os outros dias de ida, para não ficarem sem preço
    for o in CFG["origens"]:
        if o not in normais:
            for d in regras.datas_ida(CFG):
                if d != CFG["data_ida"]:
                    pares.append((o["nome"], d, CFG["data_volta"]))
    return normais, pares


def melhor_preco_por_fonte(estado, exceto=None):
    linhas = []
    for nome in ["google"] + CFG["fontes_extras"]:
        if nome == exceto:
            continue
        f = estado["fontes"].get(nome) or {}
        m = f.get("melhor_tarde") or f.get("melhor")
        quando = (f.get("ultima_leitura") or "")[11:16]
        dia = (f.get("ultima_leitura") or "")[8:10] + "/" + (f.get("ultima_leitura") or "")[5:7]
        if m:
            extra = "" if m.get("tarde") else " (volta fora da tarde)"
            linhas.append(f"• {ROTULOS[nome]}: {reais(m['total'])}{extra} — lido {dia} {quando}")
        else:
            st = f.get("status") or "sem leitura"
            linhas.append(f"• {ROTULOS[nome]}: sem preço válido ({st})")
    return "\n".join(linhas)


def revalidar(lista):
    """Passa as ofertas guardadas de novo pelas regras atuais (o config.json pode ter mudado)."""
    saida = []
    for o in lista or []:
        c = regras.classificar(o, CFG)
        if c:
            saida.append(c)
    return saida


def recalcular_melhores(estado, momento):
    limite_idade = momento - timedelta(hours=26)
    estado["leitura_antiga"] = None
    dados = [f.get("dados_de") for f in estado["fontes"].values()
             if f.get("ultima_leitura") and datetime.fromisoformat(f["ultima_leitura"]) >= limite_idade and f.get("dados_de")]
    if dados and min(dados) < iso(momento - timedelta(hours=24)):
        estado["leitura_antiga"] = min(dados)
    lidas = [datetime.fromisoformat(f["ultima_leitura"]) for f in estado["fontes"].values() if f.get("ultima_leitura")]
    if lidas and max(lidas) < limite_idade:
        # nenhuma fonte conseguiu ler nas últimas 26 h: mostra a última leitura boa (até 15 dias), avisando a data
        limite_idade = momento - timedelta(days=15)
        estado["leitura_antiga"] = max(lidas).isoformat(timespec="minutes")
    for f in estado["fontes"].values():
        ofs = revalidar((f.get("ofertas") or []) + (f.get("alternativas") or []))
        f["ofertas"] = [o for o in ofs if not o.get("alternativa")]
        f["alternativas"] = [o for o in ofs if o.get("alternativa")]
        f["grade"] = {p: c for p, c in ((p, (revalidar([o]) or [None])[0]) for p, o in (f.get("grade") or {}).items()) if c}
        regra = regras.ordenar(f["ofertas"])
        tarde = [o for o in regra if o["tarde"]]
        f["melhor"] = regra[0] if regra else None
        f["melhor_tarde"] = tarde[0] if tarde else None
    todas = []
    for nome, f in estado["fontes"].items():
        lida = f.get("ultima_leitura")
        if not lida or datetime.fromisoformat(lida) < limite_idade:
            continue
        todas += f.get("ofertas") or []
    todas = regras.ordenar(todas)
    tarde = [o for o in todas if o["tarde"]]
    estado["melhor_atual"] = {"geral": todas[0] if todas else None,
                              "volta_tarde": tarde[0] if tarde else None,
                              "calculado_em": iso(momento)}
    por_origem = {}
    for o in todas:
        c = o["cidade_ida"]
        atual = por_origem.get(c)
        # prefere voltar para a mesma cidade; depois volta à tarde; depois a mais barata
        if atual is None or (o["mesma_cidade"], o["tarde"], -o["total"]) > (atual["mesma_cidade"], atual["tarde"], -atual["total"]):
            por_origem[c] = o
    # Cidades sem voo dentro das regras: usa a melhor alternativa (ida no dia 27), marcada com ⚠️
    alts = []
    for nome, f in estado["fontes"].items():
        lida = f.get("ultima_leitura")
        if lida and datetime.fromisoformat(lida) >= limite_idade:
            alts += f.get("alternativas") or []
    for o in CFG["origens"]:
        if o["nome"] not in por_origem:
            da_cidade = regras.melhor_alternativa([a for a in alts if a["cidade_ida"] == o["nome"]])
            if da_cidade:
                por_origem[o["nome"]] = da_cidade[0]
    estado["melhor_por_origem"] = {o["nome"]: por_origem.get(o["nome"]) for o in CFG["origens"]}

    # Quadro dos melhores dias: para cada par (ida, volta), a oferta mais barata entre as fontes
    grade = {}
    for nome, f in estado["fontes"].items():
        lida = f.get("ultima_leitura")
        if not lida or datetime.fromisoformat(lida) < limite_idade:
            continue
        for par, o in (f.get("grade") or {}).items():
            if o and (par not in grade or o["total"] < grade[par]["total"]):
                grade[par] = o
    melhores = sorted(grade.values(), key=lambda o: o["total"])
    estado["melhores_dias"] = {
        "idas": regras.datas_ida(CFG), "voltas": regras.datas_volta(CFG),
        "grade": grade, "melhor": melhores[0] if melhores else None,
    }


def guardar_ofertas(ofertas):
    """As 8 mais baratas + a melhor de cada cidade (geral e com volta à tarde)."""
    escolhidas = list(ofertas[:8])
    vistos = set()
    for o in ofertas:
        for chave_c in ((o["cidade_ida"], "geral"), (o["cidade_ida"], o["tarde"])):
            if chave_c not in vistos:
                vistos.add(chave_c)
                if o not in escolhidas:
                    escolhidas.append(o)
    return escolhidas


def guardar_alternativas(alts):
    """A melhor alternativa de cada cidade (e a melhor com volta à tarde)."""
    escolhidas = []
    for cidade in {o["cidade_ida"] for o in alts}:
        da_cidade = regras.melhor_alternativa([o for o in alts if o["cidade_ida"] == cidade])
        escolhidas.append(da_cidade[0])
        baratas = sorted(da_cidade, key=lambda o: o["total"])
        if baratas[0] not in escolhidas:
            escolhidas.append(baratas[0])
    return escolhidas


def montar_grade(ofertas):
    """Melhor oferta para cada par de datas (prefere voltar para a mesma cidade/região)."""
    grade = {}
    for o in ofertas:
        par = f"{o['ida']['data']}|{o['volta']['data']}"
        atual = grade.get(par)
        if atual is None or (not o["mesma_cidade"], o["total"]) < (not atual["mesma_cidade"], atual["total"]):
            grade[par] = o
    return grade


def melhores_pares(ofertas, n=10):
    """Os pares (cidade, ida, volta) mais baratos, voltando para a mesma cidade/região."""
    vistos, pares = set(), []
    for o in sorted(ofertas, key=lambda o: o["total"]):
        k = (o["cidade_ida"], o["ida"]["data"], o["volta"]["data"])
        if o["mesma_cidade"] and k not in vistos:
            vistos.add(k)
            pares.append([*k, o["total"]])
        if len(pares) >= n:
            break
    return pares


def rodar_fonte(nome, nav, estado, origens, prazo, momento, pares=()):
    f = info_fonte(estado, nome)
    f["ultima_tentativa"] = iso(momento)
    f["primeira_tentativa"] = f["primeira_tentativa"] or iso(momento)
    ctx = base.novo_contexto(nav)
    inicio = time.time()
    try:
        mod = importlib.import_module(MODULOS[nome])
        if nome == "google":
            cache = ler_json(CACHE_ARQ, {})
            brutas, detalhes = mod.pesquisar(ctx, CFG, origens, log, cache)
            salvar_json(CACHE_ARQ, cache, compacto=True)
        else:
            cache_mm = ler_json(CACHE_MM_ARQ, {})
            brutas, detalhes = mod.pesquisar(ctx, CFG, origens, log, prazo, pares, cache_mm)
            salvar_json(CACHE_MM_ARQ, cache_mm, compacto=True)
        ofertas, alternativas = [], []
        for o in brutas:
            c = regras.classificar(o, CFG)
            if c:
                (alternativas if c.get("alternativa") else ofertas).append(c)
        ofertas = regras.ordenar(ofertas)
        tarde = [o for o in ofertas if o["tarde"]]
        parcial = bool(detalhes.get("paginas_com_falha"))
        bloqueio = detalhes.get("bloqueio")
        f.update({
            "status": ("bloqueada" if bloqueio else "ok (parcial)" if parcial else "ok"),
            "ultima_leitura": iso(momento), "dados_de": detalhes.get("leitura_mais_antiga"),
            **({"ultima_ok": iso(momento), "ultimo_erro": None, "alerta_sem_funcionar_enviado": False}
               if not bloqueio else {"ultimo_erro": f"{iso(momento)} — {bloqueio} (usando leituras guardadas)"}),
            "ofertas": guardar_ofertas(ofertas),
            "alternativas": guardar_alternativas(alternativas),
            "grade": montar_grade(ofertas + alternativas),
            "melhores_pares": melhores_pares(ofertas + alternativas),
            "melhor": ofertas[0] if ofertas else None,
            "melhor_tarde": tarde[0] if tarde else None,
            "total_ofertas_lidas": len(brutas), "total_ofertas_validas": len(ofertas),
            "detalhes": detalhes, "duracao_segundos": int(time.time() - inicio),
        })
        if nome == "google":
            f["cidades_com_ida_valida"] = sorted({o["cidade_ida"] for o in ofertas})
        if alternativas:
            top = regras.melhor_alternativa(alternativas)[:3]
            log("    ⚠️ Mais baratas mudando datas/horários: " + "; ".join(
                f"{o['cidade_ida']} {reais(o['total'])} (ida {_dm(o['ida']['data'])} {o['ida']['saida']}, "
                f"volta {_dm(o['volta']['data'])} {o['volta']['saida']})" for o in top))
        log(f"  ✔ {ROTULOS[nome]}: {len(brutas)} ofertas lidas, {len(ofertas)} dentro das regras; "
            f"melhor {reais(f['melhor']['total']) if f['melhor'] else '—'} "
            f"(com volta à tarde: {reais(f['melhor_tarde']['total']) if f['melhor_tarde'] else '—'})")
        # para os avisos: as regras + a melhor alternativa de cada cidade em cada par de datas
        melhores_alt = {}
        for o in regras.melhor_alternativa(alternativas):
            k = (o["cidade_ida"], o["ida"]["data"], o["volta"]["data"])
            melhores_alt.setdefault(k, o)
        return ofertas + list(melhores_alt.values())
    except base.FonteBloqueada as e:
        f.update({"status": "bloqueada", "ultimo_erro": f"{iso(momento)} — {e}"})
        log(f"  ✖ {ROTULOS[nome]}: BLOQUEADA ({e}). Seguindo para a próxima fonte.")
    except Exception as e:  # noqa: BLE001
        f.update({"status": "com erro", "ultimo_erro": f"{iso(momento)} — {str(e)[:300]}"})
        log(f"  ✖ {ROTULOS[nome]}: ERRO — {str(e)[:300]}")
        log("    " + traceback.format_exc(limit=3).replace("\n", "\n    ")[:1500])
    finally:
        try:
            ctx.close()
        except Exception:  # noqa: BLE001
            pass
    return None


def pausar_google(estado, momento):
    """Se o Google bloqueou há pouco (tráfego incomum), dá um tempo para não piorar."""
    f = estado["fontes"].get("google") or {}
    if f.get("status") != "bloqueada" or not f.get("ultima_tentativa"):
        return False
    espera = timedelta(minutes=CFG.get("google_pausa_apos_bloqueio_minutos", 90))
    if momento - datetime.fromisoformat(f["ultima_tentativa"]) < espera:
        log(f"\n⏸ Google Voos bloqueou a última busca ({f['ultima_tentativa'][11:16]}); "
            f"pausa de {int(espera.total_seconds() // 60)} min para não insistir.")
        return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modo", choices=["google", "extras"], default="google")
    ap.add_argument("--motivo", default="agendado")
    ap.add_argument("--fontes", default="")
    ap.add_argument("--forcar", action="store_true", help="ignora a pausa depois de um bloqueio")
    args = ap.parse_args()

    momento = agora()
    log(f"Rodada {args.modo} ({args.motivo}) em {momento:%d/%m/%Y %H:%M} (Brasília)")
    if momento.date() >= date.fromisoformat(CFG["data_ida"]):
        log("A data da viagem chegou; o monitor não pesquisa mais.")
        return

    estado = ler_json(ESTADO_ARQ, estado_padrao())
    if estado.get("versao") != 2:
        estado = estado_padrao()
    hist = ler_json(HIST_ARQ, {"registros": []})

    if args.modo == "google":
        fontes = ["google"]
    else:
        fontes = [f.strip() for f in (args.fontes or ",".join(CFG["fontes_extras"])).split(",") if f.strip()]
    ativas = ["google"] + CFG["fontes_extras"]
    for nome in list(estado["fontes"]):
        if nome not in ativas:  # fonte retirada do config.json: sai do estado e do site
            del estado["fontes"][nome]
    for nome in ativas:
        info_fonte(estado, nome)

    prazo = time.time() + CFG["tempo_maximo_rodada_minutos"] * 60
    resultados = {}
    with sync_playwright() as p:
        nav = p.chromium.launch(headless=True)
        for nome in fontes:
            if time.time() > prazo - 60:
                log(f"  ⏱ {ROTULOS[nome]}: pulada nesta rodada (tempo máximo atingido)")
                continue
            origens, pares = (CFG["origens"], []) if nome == "google" else origens_extras(estado)
            if nome == "google" and not args.forcar and pausar_google(estado, momento):
                continue
            log(f"\n▶ {ROTULOS[nome]} — origens: {', '.join(o['nome'] for o in origens)}"
                + (f"; conferindo também os dias mais baratos do Google" if pares else ""))
            resultados[nome] = rodar_fonte(nome, nav, estado, origens, prazo, momento, pares)
            if nome != fontes[-1]:
                time.sleep(CFG["pausa_entre_pesquisas_segundos"])
        nav.close()

    # Histórico (uma linha por fonte que funcionou)
    for nome, ofertas in resultados.items():
        if ofertas is None:
            continue
        flex = [o for o in ofertas if o.get("alternativa")]
        ofertas = [o for o in ofertas if not o.get("alternativa")]
        tarde = [o for o in ofertas if o["tarde"]]
        hist["registros"].append([iso(momento), nome,
                                  ofertas[0]["total"] if ofertas else None,
                                  tarde[0]["total"] if tarde else None,
                                  min(o["total"] for o in ofertas + flex) if ofertas + flex else None])

    recalcular_melhores(estado, momento)
    encontrou = any(not x.get("alternativa") for o in resultados.values() if o for x in o)
    if not isinstance(estado.get("ultima_busca"), dict) or "quando" in estado["ultima_busca"]:
        estado["ultima_busca"] = {}
    estado["ultima_busca"][args.modo] = {
        "quando": iso(momento),
        "fontes": {n: (o is not None) for n, o in resultados.items()},
        "encontrou_voos": bool(encontrou)}

    # ---------- Avisos ----------
    limite = CFG["preco_maximo_total"]
    novos = []
    for nome, ofertas in resultados.items():
        for o in ofertas or []:
            if not o["dentro_do_limite"]:
                continue
            k = regras.chave(o)
            if k not in estado["avisados"] or o["total"] < estado["avisados"][k]:
                estado["avisados"][k] = o["total"]
                novos.append(o)
    disparar_comparacao = False
    if novos:
        novos.sort(key=lambda o: (bool(o.get("alternativa")), not o["tarde"], o["total"]))
        if all(o.get("alternativa") for o in novos):
            partes = [f"⚠️ **ACHEI PASSAGEM ATÉ {reais(limite)}, mas em OUTRAS DATAS ou horários** "
                      f"(fora da ida {_dm(CFG['data_ida'])} à noite / volta {_dm(CFG['data_volta'])})"]
        else:
            partes = [f"✈️ **ACHEI PASSAGEM ATÉ {reais(limite)}** para o Rio ({CFG['data_ida'][8:10]} a "
                      f"{CFG['data_volta'][8:10]}/{CFG['data_volta'][5:7]})"]
        partes += [descrever_oferta(o) for o in novos[:3]]
        fontes_novos = {o["fonte"] for o in novos[:3]}
        partes.append("**Preço em cada site:**\n" +
                      melhor_preco_por_fonte(estado, exceto=next(iter(fontes_novos)) if len(fontes_novos) == 1 else None))
        if args.modo == "google":
            partes.append("Vou pesquisar agora na MaxMilhas para comparar e te mando o resultado.")
            disparar_comparacao = True
        partes.append("Preço por 1 adulto. Confira no site antes de comprar.")
        discord.enviar("\n\n".join(partes), CFG, log)

    if args.motivo == "comparacao" and args.modo == "extras" and not novos:
        g = estado["fontes"].get("google", {}).get("melhor_tarde") or estado["fontes"].get("google", {}).get("melhor")
        txt = ["🔎 **Comparação com a MaxMilhas** (pedida porque o Google achou preço até o limite)"]
        if g:
            txt.append("Oferta do Google:\n" + descrever_oferta(g))
        txt.append("**Melhor preço em cada fonte:**\n" + melhor_preco_por_fonte(estado))
        discord.enviar("\n\n".join(txt), CFG, log)

    # Resumo diário (~21h)
    hoje = momento.date().isoformat()
    if momento.hour >= CFG["hora_resumo_diario"] and estado.get("ultimo_resumo") != hoje:
        m = estado["melhor_atual"]
        txt = ["📋 **Resumo diário — passagens para o Rio**"]
        if m.get("volta_tarde"):
            txt.append("Melhor com volta à tarde:\n" + descrever_oferta(m["volta_tarde"]))
        if m.get("geral") and m.get("geral") != m.get("volta_tarde"):
            txt.append("Melhor de todas:\n" + descrever_oferta(m["geral"]))
        if not m.get("geral"):
            txt.append("Nenhuma combinação dentro das regras foi encontrada nas últimas leituras.")
        txt.append("**Por fonte:**\n" + melhor_preco_por_fonte(estado))
        txt.append("**Por cidade de partida:**\n" + resumo_por_cidade(estado))
        md = (estado.get("melhores_dias") or {}).get("melhor")
        if md:
            txt.append("**Dia mais barato para ir e voltar** ⚠️\n" + descrever_oferta(md))
        txt.append(f"Limite: {reais(limite)}. ⚠️ = fora do horário ou da cidade que você pediu.")
        if discord.enviar("\n\n".join(txt), CFG, log) or not os.getenv("DISCORD_WEBHOOK_URL"):
            estado["ultimo_resumo"] = hoje

    # Fonte sem funcionar há mais de 24h (avisa uma vez)
    horas = CFG["horas_sem_funcionar_para_avisar"]
    for nome in ["google"] + CFG["fontes_extras"]:
        f = estado["fontes"].get(nome) or {}
        if f.get("status") in ("ok", "ok (parcial)", "ainda não rodou") or f.get("alerta_sem_funcionar_enviado"):
            continue
        ref = f.get("ultima_ok") or f.get("primeira_tentativa")
        if ref and momento - datetime.fromisoformat(ref) >= timedelta(hours=horas):
            desde = "nunca funcionou" if not f.get("ultima_ok") else f"último sucesso em {f['ultima_ok'][8:10]}/{f['ultima_ok'][5:7]} às {f['ultima_ok'][11:16]}"
            discord.enviar(f"🛠️ **{ROTULOS[nome]} está sem funcionar há mais de {horas}h** ({desde}).\n"
                           f"Situação: {f.get('status')}. Último erro: {f.get('ultimo_erro') or '—'}\n"
                           "A outra fonte continua funcionando normalmente.", CFG, log)
            f["alerta_sem_funcionar_enviado"] = True

    estado["atualizado_em"] = iso(momento)
    estado["publico"] = {  # só o que o site precisa; nada de tokens, webhooks ou IDs
        "limite": limite, "data_ida": CFG["data_ida"], "data_volta": CFG["data_volta"],
        "fontes": ["google"] + CFG["fontes_extras"],
    }
    salvar_json(ESTADO_ARQ, estado)
    salvar_json(HIST_ARQ, hist, compacto=True)

    out = os.getenv("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"disparar_comparacao={'true' if disparar_comparacao else 'false'}\n")

    log("\nResumo: " + "; ".join(f"{ROTULOS[n]}={'ok' if o is not None else estado['fontes'][n]['status']}"
                                 for n, o in resultados.items()))
    m = estado["melhor_atual"]
    if m.get("geral"):
        log("Melhor agora:\n" + descrever_oferta(m.get("volta_tarde") or m["geral"]))
    LOG_DIR.mkdir(exist_ok=True)
    (LOG_DIR / f"ultima_{args.modo}.log").write_text("\n".join(_linhas_log), encoding="utf-8")

    if resultados and all(o is None for o in resultados.values()) and args.modo == "google":
        sys.exit(1)


if __name__ == "__main__":
    main()
