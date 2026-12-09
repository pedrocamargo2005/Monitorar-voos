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
        obs.append(f"ida no dia {_dm(of['ida']['data'])}" + ("" if of.get("ida_cedo") else f" às {of['ida']['saida']}")
                   + " (fora do horário pedido)")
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
            marcas.append(f"ida dia {_dm(o['ida']['data'])} às {o['ida']['saida']}")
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
    Devolve (cidades com ida na noite do dia 26, cidades pesquisadas no dia alternativo).
    Usa a última leitura do Google para saber quais cidades têm voo à noite.
    """
    g = estado["fontes"].get("google", {})
    cidades = set(g.get("cidades_com_ida_valida") or [])
    if CFG.get("fontes_extras_origens") == "todas" or not cidades:
        return CFG["origens"], []
    normais = [o for o in CFG["origens"] if o["nome"] in cidades]
    alternativas = [o for o in CFG["origens"] if o["nome"] not in cidades]
    return normais, alternativas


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


def recalcular_melhores(estado, momento):
    limite_idade = momento - timedelta(hours=26)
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
        # prefere volta à tarde; entre iguais, a mais barata
        if atual is None or (o["tarde"], -o["total"]) > (atual["tarde"], -atual["total"]):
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


def rodar_fonte(nome, nav, estado, origens, prazo, momento, origens_alt=()):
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
            brutas, detalhes = mod.pesquisar(ctx, CFG, origens, log, prazo, origens_alt)
        ofertas, alternativas = [], []
        for o in brutas:
            c = regras.classificar(o, CFG)
            if c:
                (alternativas if c.get("alternativa") else ofertas).append(c)
        ofertas = regras.ordenar(ofertas)
        tarde = [o for o in ofertas if o["tarde"]]
        parcial = bool(detalhes.get("paginas_com_falha"))
        f.update({
            "status": "ok (parcial)" if parcial else "ok", "ultima_ok": iso(momento), "ultima_leitura": iso(momento),
            "ultimo_erro": None, "alerta_sem_funcionar_enviado": False,
            "ofertas": guardar_ofertas(ofertas),
            "alternativas": guardar_alternativas(alternativas),
            "melhor": ofertas[0] if ofertas else None,
            "melhor_tarde": tarde[0] if tarde else None,
            "total_ofertas_lidas": len(brutas), "total_ofertas_validas": len(ofertas),
            "detalhes": detalhes, "duracao_segundos": int(time.time() - inicio),
        })
        if nome == "google":
            f["cidades_com_ida_valida"] = sorted({o["cidade_ida"] for o in ofertas})
        if alternativas:
            log(f"    ⚠️ Alternativas com ida no dia {alternativas[0]['ida']['data'][8:10]}: " + "; ".join(
                f"{o['cidade_ida']} {reais(o['total'])} (ida {o['ida']['saida']})"
                for o in sorted(guardar_alternativas(alternativas), key=lambda o: o['cidade_ida'])))
        log(f"  ✔ {ROTULOS[nome]}: {len(brutas)} ofertas lidas, {len(ofertas)} dentro das regras; "
            f"melhor {reais(f['melhor']['total']) if f['melhor'] else '—'} "
            f"(com volta à tarde: {reais(f['melhor_tarde']['total']) if f['melhor_tarde'] else '—'})")
        return ofertas + regras.melhor_alternativa(alternativas)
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modo", choices=["google", "extras"], default="google")
    ap.add_argument("--motivo", default="agendado")
    ap.add_argument("--fontes", default="")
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
            origens, origens_alt = (CFG["origens"], []) if nome == "google" else origens_extras(estado)
            log(f"\n▶ {ROTULOS[nome]} — origens: {', '.join(o['nome'] for o in origens)}"
                + (f"; ida no dia alternativo: {', '.join(o['nome'] for o in origens_alt)}" if origens_alt else ""))
            resultados[nome] = rodar_fonte(nome, nav, estado, origens, prazo, momento, origens_alt)
            if nome != fontes[-1]:
                time.sleep(CFG["pausa_entre_pesquisas_segundos"])
        nav.close()

    # Histórico (uma linha por fonte que funcionou)
    for nome, ofertas in resultados.items():
        if ofertas is None:
            continue
        ofertas = [o for o in ofertas if not o.get("alternativa")]
        tarde = [o for o in ofertas if o["tarde"]]
        hist["registros"].append([iso(momento), nome,
                                  ofertas[0]["total"] if ofertas else None,
                                  tarde[0]["total"] if tarde else None])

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
            partes = [f"⚠️ **ACHEI PASSAGEM ATÉ {reais(limite)}, mas com a ida FORA do horário pedido** "
                      f"(ida no dia {_dm(novos[0]['ida']['data'])}, sem voo na noite do dia {_dm(CFG['data_ida'])})"]
        else:
            partes = [f"✈️ **ACHEI PASSAGEM ATÉ {reais(limite)}** para o Rio ({CFG['data_ida'][8:10]} a "
                      f"{CFG['data_volta'][8:10]}/{CFG['data_volta'][5:7]})"]
        partes += [descrever_oferta(o) for o in novos[:3]]
        fontes_novos = {o["fonte"] for o in novos[:3]}
        partes.append("**Preço nas outras fontes:**\n" +
                      melhor_preco_por_fonte(estado, exceto=next(iter(fontes_novos)) if len(fontes_novos) == 1 else None))
        if args.modo == "google":
            partes.append("Vou pesquisar agora nas outras fontes para comparar e te mando o resultado.")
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
                           "As outras fontes continuam funcionando normalmente.", CFG, log)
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
