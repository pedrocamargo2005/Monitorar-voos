"""
Google Voos — o "radar" principal.

O Google mostra a ida e a volta como trechos separados; para voos nacionais o preço
de ida e volta é a soma dos dois trechos (conferido em 08/12/2026: R$ 890 + R$ 890 =
R$ 1.780 tanto na busca "só ida" quanto na busca "ida e volta"). Por isso pesquisamos
os trechos e montamos as combinações, o que permite também ir por uma cidade e voltar
por outra.
"""
import time
import urllib.parse

from . import base
from regras import mapa_aeroportos, ida_valida, volta_valida

NOME = "google"
ROTULO = "Google Voos"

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
    preco: a.find(s => /^R\$/.test(s)) || ''
  }));
}
"""


def url_trecho(origem, destino, data):
    q = f"One way flights from {origem} to {destino} on {data}"
    return "https://www.google.com/travel/flights?q=" + urllib.parse.quote(q) + "&curr=BRL&hl=pt-BR&gl=BR"


def url_ida_e_volta(origem, cfg):
    q = (f"Flights from {origem} to {cfg['destino']['nome']} on {cfg['data_ida']} "
         f"through {cfg['data_volta']}")
    return "https://www.google.com/travel/flights?q=" + urllib.parse.quote(q) + "&curr=BRL&hl=pt-BR&gl=BR"


def _conexoes(txt):
    t = (txt or "").lower()
    if "sem escala" in t or "direto" in t or "nonstop" in t:
        return 0
    for ch in t:
        if ch.isdigit():
            return int(ch)
    return 0


def _ler_trecho(page, origem, destino, data, rotulo, log):
    url = url_trecho(origem, destino, data)
    for tentativa in range(4):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            for texto in ("Rejeitar tudo", "Reject all"):
                botao = page.get_by_role("button", name=texto)
                if botao.count():
                    botao.first.click()
                    page.wait_for_load_state("domcontentloaded")
                    break
            try:
                page.wait_for_selector("li:has-text('R$'), :text('Algo deu errado')", timeout=25000)
            except Exception:  # noqa: BLE001
                pass
            base.checar_bloqueio(page)
            if page.get_by_text("Algo deu errado").count():
                log(f"    {rotulo}: Google respondeu 'Algo deu errado' (tentativa {tentativa + 1})")
                time.sleep(15 * (tentativa + 1))
                continue
            time.sleep(2)
            brutos = page.evaluate(EXTRAIR_JS)
            if brutos:
                unicos = {}
                for b in brutos:
                    p = base.preco_br(b["preco"])
                    if not p:
                        continue
                    o, d = (b["rota"].replace("–", "-").split("-") + ["", ""])[:2]
                    v = base.voo("google", b["companhia"], o, d, data, b["saida"], b["chegada"],
                                 _conexoes(b["paradas_txt"]), p, url)
                    k = (v["saida"], v["chegada"], v["companhia"], o, d, v["conexoes"])
                    if k not in unicos or unicos[k]["preco"] > p:
                        unicos[k] = v
                log(f"    {rotulo}: {len(unicos)} voos")
                return list(unicos.values())
        except base.FonteBloqueada:
            raise
        except Exception as e:  # noqa: BLE001
            log(f"    {rotulo}: erro na tentativa {tentativa + 1}: {str(e)[:150]}")
        time.sleep(10 * (tentativa + 1))
    base.salvar_print(page, f"google_{rotulo}")
    log(f"    {rotulo}: nenhum voo lido")
    return None  # None = falhou; [] = página sem voos


def pesquisar(ctx, cfg, origens, log):
    """Devolve (ofertas, detalhes). Levanta exceção se nada pôde ser lido."""
    page = ctx.new_page()
    pausa = cfg["pausa_entre_pesquisas_segundos"]
    mapa = mapa_aeroportos(cfg)
    destino = cfg["destino"]["nome"]
    idas, voltas, falhas, lidas = [], [], 0, 0

    for o in origens:
        if not o.get("pesquisar_no_google", True):
            continue
        time.sleep(pausa)
        trechos = _ler_trecho(page, o["busca_google"], destino, cfg["data_ida"], "ida " + o["nome"], log)
        if trechos is None:
            falhas += 1
            continue
        lidas += 1
        for v in trechos:
            if ida_valida(v, mapa.get(v["origem"]), cfg):
                v["link"] = url_ida_e_volta(o["busca_google"], cfg)
                idas.append(v)

    # Volta: só para as cidades que fazem sentido (todas, se aceitar voltar por outra cidade)
    for o in origens:
        if not o.get("pesquisar_no_google", True):
            continue
        time.sleep(pausa)
        trechos = _ler_trecho(page, destino, o["busca_google"], cfg["data_volta"], "volta " + o["nome"], log)
        if trechos is None:
            falhas += 1
            continue
        lidas += 1
        voltas += [v for v in trechos if volta_valida(v, cfg) and v["destino"] in mapa]

    page.close()
    if lidas == 0:
        raise RuntimeError("nenhuma página do Google Voos pôde ser lida")

    # Monta as combinações com os 6 trechos mais baratos de cada cidade
    def top(lista, chave_cidade):
        por = {}
        for v in sorted(lista, key=lambda v: v["preco"]):
            c = mapa[v[chave_cidade]]["nome"]
            por.setdefault(c, [])
            if len(por[c]) < 6:
                por[c].append(v)
        return [v for vs in por.values() for v in vs]

    ofertas = []
    for i in top(idas, "origem"):
        for v in top(voltas, "destino"):
            ofertas.append(base.oferta("google", i, v, i["preco"] + v["preco"], i["link"]))
    detalhes = {"paginas_lidas": lidas, "paginas_com_falha": falhas,
                "idas_validas": len(idas), "voltas_validas": len(voltas)}
    return ofertas, detalhes
