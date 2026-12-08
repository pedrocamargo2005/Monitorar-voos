#!/usr/bin/env python3
"""
Monitor de passagens para o Rio de Janeiro.

Pesquisa no Google Voos os trechos de ida (noite) e volta (tarde),
monta as combinações e avisa por Telegram e/ou e-mail quando achar
ida + volta até o preço máximo definido em config.json.
"""
import json
import os
import smtplib
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, date
from email.mime.text import MIMEText
from pathlib import Path
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

BASE = Path(__file__).resolve().parent
CONFIG = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
ESTADO_ARQ = BASE / "estado.json"
DEBUG_DIR = BASE / "debug"
FUSO = ZoneInfo("America/Sao_Paulo")

# Script que roda dentro da página do Google Voos e devolve os voos listados.
EXTRAIR_JS = r"""
async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const botao = [...document.querySelectorAll('button, [role=button]')]
    .find(e => /Mostrar mais voos|more flights/i.test(e.innerText || e.getAttribute('aria-label') || ''));
  if (botao) { botao.click(); await sleep(3500); }
  const linhas = [...document.querySelectorAll('li')]
    .filter(li => !li.querySelector('li'))
    .map(li => li.innerText.split('\n').map(s => s.trim()).filter(Boolean))
    .filter(a => a.some(s => /^R\$/.test(s)) && /^\d\d:\d\d$/.test(a[0]));
  return linhas.map(a => ({
    saida: a[0],
    chegada: a[2] || '',
    companhia: (a[3] || '').replace(/Operado.*/, '').trim(),
    rota: a.find(s => /^[A-Z]{3}[–-][A-Z]{3}$/.test(s)) || '',
    paradas_txt: a.find(s => /parada|Sem escalas|Direto|Nonstop|stop/i.test(s)) || '',
    preco: parseInt((a.find(s => /^R\$/.test(s)) || '0').replace(/\D/g, ''), 10)
  }));
}
"""


def url_busca(origem: str, destino: str, data: str) -> str:
    q = f"One way flights from {origem} to {destino} on {data}"
    return ("https://www.google.com/travel/flights?q=" + urllib.parse.quote(q)
            + "&curr=BRL&hl=pt-BR&gl=BR")


def url_ida_e_volta(origem: str) -> str:
    q = (f"Flights from {origem} to Rio de Janeiro on {CONFIG['data_ida']} "
         f"through {CONFIG['data_volta']}")
    return ("https://www.google.com/travel/flights?q=" + urllib.parse.quote(q)
            + "&curr=BRL&hl=pt-BR&gl=BR")


def n_paradas(txt: str) -> int:
    t = txt.lower()
    if "sem escala" in t or "direto" in t or "nonstop" in t:
        return 0
    for ch in t:
        if ch.isdigit():
            return int(ch)
    return 0


def limpar(voos):
    """Remove duplicados (mesmo voo aparece várias vezes) e guarda o menor preço."""
    unicos = {}
    for v in voos:
        if not v["preco"]:
            continue
        v["paradas"] = n_paradas(v["paradas_txt"])
        chave = (v["saida"], v["chegada"], v["companhia"], v["rota"], v["paradas"])
        if chave not in unicos or unicos[chave]["preco"] > v["preco"]:
            unicos[chave] = v
    return list(unicos.values())


def buscar(page, origem, destino, data, rotulo):
    url = url_busca(origem, destino, data)
    time.sleep(6)  # pausa entre pesquisas para o Google não bloquear
    for tentativa in range(4):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            # Página de consentimento de cookies (aparece em alguns servidores)
            for texto in ("Rejeitar tudo", "Reject all"):
                botao = page.get_by_role("button", name=texto)
                if botao.count():
                    botao.first.click()
                    page.wait_for_load_state("domcontentloaded")
                    break
            try:
                page.wait_for_selector("li:has-text('R$'), :text('Algo deu errado')", timeout=25000)
            except Exception:
                pass
            if page.get_by_text("Algo deu errado").count():
                print(f"  {rotulo}: Google respondeu 'Algo deu errado' (tentativa {tentativa + 1}), tentando de novo")
                time.sleep(15 * (tentativa + 1))
                continue
            time.sleep(2)
            voos = limpar(page.evaluate(EXTRAIR_JS))
            if voos:
                print(f"  {rotulo}: {len(voos)} voos")
                return voos
        except Exception as e:  # noqa: BLE001
            print(f"  {rotulo}: erro na tentativa {tentativa + 1}: {e}")
        time.sleep(10 * (tentativa + 1))
    # Nada encontrado: guarda print e HTML para depuração
    DEBUG_DIR.mkdir(exist_ok=True)
    nome = "".join(c if c.isalnum() else "_" for c in rotulo)
    try:
        page.screenshot(path=str(DEBUG_DIR / f"{nome}.png"), full_page=True)
        (DEBUG_DIR / f"{nome}.html").write_text(page.content(), encoding="utf-8")
    except Exception:
        pass
    print(f"  {rotulo}: nenhum voo lido")
    return []


def hhmm(v):
    return v[:5]


def formatar(v):
    return (f"{v['companhia']} {v['rota']} {v['saida']}→{v['chegada']} "
            f"({'direto' if v['paradas'] == 0 else str(v['paradas']) + ' parada'}) R$ {v['preco']:,}".replace(",", "."))


def montar_combinacoes(idas, voltas):
    """idas/voltas: dict nome_cidade -> lista de voos válidos."""
    combos = []
    for cid_ida, lista_ida in idas.items():
        for cid_volta, lista_volta in voltas.items():
            mesma = cid_ida == cid_volta or ({cid_ida, cid_volta} <= {"São Paulo / Campinas", "Campinas"})
            if not mesma and not CONFIG["aceitar_volta_para_outra_cidade"]:
                continue
            for i in lista_ida[:5]:
                for v in lista_volta[:5]:
                    combos.append({
                        "ida": i, "volta": v, "cid_ida": cid_ida, "cid_volta": cid_volta,
                        "mesma_cidade": mesma, "tarde": v["tarde"],
                        "total": i["preco"] + v["preco"],
                    })
    combos.sort(key=lambda c: (c["total"], not c["mesma_cidade"]))
    return combos


def enviar_telegram(texto):
    token, chat = os.getenv("TELEGRAM_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not (token and chat):
        return False
    dados = urllib.parse.urlencode({"chat_id": chat, "text": texto,
                                    "disable_web_page_preview": "true"}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", dados, timeout=30)
    return True


def enviar_email(assunto, texto):
    usuario, senha = os.getenv("EMAIL_USER"), os.getenv("EMAIL_APP_PASSWORD")
    para = os.getenv("EMAIL_TO") or usuario
    if not (usuario and senha):
        return False
    msg = MIMEText(texto, "plain", "utf-8")
    msg["Subject"], msg["From"], msg["To"] = assunto, usuario, para
    with smtplib.SMTP_SSL(os.getenv("SMTP_HOST", "smtp.gmail.com"), 465, timeout=30) as s:
        s.login(usuario, senha)
        s.send_message(msg)
    return True


def avisar(assunto, texto):
    print("\n" + assunto + "\n" + texto)
    enviados = []
    try:
        if enviar_telegram(assunto + "\n\n" + texto):
            enviados.append("Telegram")
    except Exception as e:  # noqa: BLE001
        print("Falha no Telegram:", e)
    try:
        if enviar_email(assunto, texto):
            enviados.append("e-mail")
    except Exception as e:  # noqa: BLE001
        print("Falha no e-mail:", e)
    print("Aviso enviado por:", ", ".join(enviados) or "NENHUM canal configurado")


def carregar_estado():
    if ESTADO_ARQ.exists():
        return json.loads(ESTADO_ARQ.read_text(encoding="utf-8"))
    return {"avisados": {}, "ultimo_resumo": "", "historico": []}


def main():
    agora = datetime.now(FUSO)
    if agora.date() >= date.fromisoformat(CONFIG["data_ida"]):
        print("A data da viagem já chegou; nada a fazer.")
        return

    limite = CONFIG["preco_maximo_total"]
    max_p = CONFIG["max_paradas"]
    t_ini, t_fim = CONFIG["volta_tarde_inicio"], CONFIG["volta_tarde_fim"]

    idas, voltas = {}, {}
    with sync_playwright() as p:
        nav = p.chromium.launch(
            headless=True,
            executable_path=os.getenv("CHROME_PATH") or None,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        ctx = nav.new_context(
            locale="pt-BR", timezone_id="America/Sao_Paulo",
            viewport={"width": 1366, "height": 900},
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
        )
        page = ctx.new_page()

        print("IDA", CONFIG["data_ida"])
        for o in CONFIG["origens"]:
            voos = buscar(page, o["busca"], "Rio de Janeiro", CONFIG["data_ida"], "ida " + o["nome"])
            cheg_max = CONFIG.get("ida_chegada_max_madrugada", "02:00")
            validos = [v for v in voos
                       if hhmm(v["saida"]) >= o["ida_a_partir_de"]
                       and v["paradas"] <= max_p
                       and ("+" not in v["chegada"] or hhmm(v["chegada"]) <= cheg_max)]
            validos.sort(key=lambda v: v["preco"])
            if validos:
                idas[o["nome"]] = validos
                print("   melhor válido:", formatar(validos[0]))

        print("VOLTA", CONFIG["data_volta"])
        for o in CONFIG["origens"]:
            voos = buscar(page, "Rio de Janeiro", o["busca"], CONFIG["data_volta"], "volta " + o["nome"])
            validos = []
            for v in voos:
                if v["paradas"] > max_p or "+" in v["chegada"]:
                    continue
                v["tarde"] = t_ini <= hhmm(v["saida"]) <= t_fim
                if v["tarde"] or CONFIG["avisar_tambem_volta_fora_da_tarde"]:
                    validos.append(v)
            validos.sort(key=lambda v: (not v["tarde"], v["preco"]))
            if validos:
                voltas[o["nome"]] = validos
        nav.close()

    combos = montar_combinacoes(idas, voltas)
    estado = carregar_estado()
    melhor = combos[0] if combos else None
    melhor_tarde = next((c for c in combos if c["tarde"]), None)

    estado["historico"] = (estado.get("historico", []) + [{
        "quando": agora.isoformat(timespec="minutes"),
        "melhor_total": melhor["total"] if melhor else None,
        "melhor_total_volta_tarde": melhor_tarde["total"] if melhor_tarde else None,
    }])[-200:]

    achados = [c for c in combos if c["total"] <= limite]
    novos = []
    for c in achados:
        chave = f"{c['ida']['rota']} {c['ida']['saida']} | {c['volta']['rota']} {c['volta']['saida']}"
        anterior = estado["avisados"].get(chave)
        if anterior is None or c["total"] < anterior:
            novos.append(c)
            estado["avisados"][chave] = c["total"]

    def bloco(c):
        obs = []
        if not c["tarde"]:
            obs.append("volta FORA da tarde")
        if not c["mesma_cidade"]:
            obs.append(f"volta para {c['cid_volta']}")
        extra = f"  ⚠️ {', '.join(obs)}" if obs else ""
        return (f"💰 TOTAL R$ {c['total']:,}".replace(",", ".") + extra + "\n"
                f"  Ida 26/05: {formatar(c['ida'])}\n"
                f"  Volta 30/05: {formatar(c['volta'])}\n"
                f"  Ver: {url_ida_e_volta(c['cid_ida'].split(' /')[0])}")

    if novos:
        novos.sort(key=lambda c: (not c["tarde"], c["total"]))
        corpo = "\n\n".join(bloco(c) for c in novos[:3])
        corpo += "\n\nPreços por 1 adulto, ida + volta somadas, no Google Voos agora. Confira antes de comprar."
        avisar(f"✈️ ACHEI PASSAGEM ATÉ R$ {limite:,} para o Rio (26 a 30/05/2027)".replace(",", "."), corpo)
    else:
        print(f"\nNenhuma combinação nova até R$ {limite:,}.".replace(",", "."))
        if melhor:
            print("Melhor no momento:\n" + bloco(melhor_tarde or melhor))

    # Resumo diário para você saber que o monitor está vivo
    hoje = agora.date().isoformat()
    if (CONFIG.get("resumo_diario") and agora.hour >= CONFIG.get("hora_resumo_diario", 20)
            and estado.get("ultimo_resumo") != hoje and not novos):
        if melhor:
            txt = ("Ainda nada até R$ %d. Melhor combinação válida agora:\n\n" % limite) + bloco(melhor_tarde or melhor)
        else:
            txt = ("Não consegui ler voos válidos hoje (o Google pode ter mudado a página). "
                   "Veja os prints na aba Actions do GitHub.")
        avisar("📋 Resumo diário – monitor de passagens Rio", txt)
        estado["ultimo_resumo"] = hoje

    ESTADO_ARQ.write_text(json.dumps(estado, ensure_ascii=False, indent=2), encoding="utf-8")

    if not idas and not voltas:
        print("ERRO: nenhuma página retornou voos.")
        sys.exit(1)


if __name__ == "__main__":
    main()
