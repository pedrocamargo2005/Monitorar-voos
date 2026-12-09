"""
Google Voos — o "radar" principal.

Como funciona:
- As cidades de origem ficam em 3 grupos (campo "grupo_google" no config.json), e cada
  grupo é uma página só, com todos os aeroportos dele (ex.: GRU + CGH + VCP). Assim são
  6 páginas por rodada (3 de ida e 3 de volta) em vez de 10.
- O Google mostra a ida e a volta como trechos separados. Em voos nacionais o preço de
  ida e volta é a soma dos dois trechos (conferido em 08/12/2026: R$ 890 + R$ 890 =
  R$ 1.780 nas duas formas de busca). Por isso lemos os trechos e montamos as
  combinações, o que também permite ir por uma cidade e voltar por outra.
- A partir dos servidores do GitHub o Google às vezes responde "Algo deu errado".
  O robô tenta de novo com uma pausa maior e, se a página continuar falhando, usa a
  última leitura boa daquele trecho (até "google_reaproveitar_leitura_horas" horas).
"""
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import base
from .google_tfs import url as url_tfs
from regras import mapa_aeroportos, ida_valida, volta_valida

NOME = "google"
ROTULO = "Google Voos"
FUSO = ZoneInfo("America/Sao_Paulo")

EXTRAIR_JS = r"""
async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  await sleep(3000);
  const botao = [...document.querySelectorAll('button, [role=button]')]
    .find(e => /Mostrar mais voos|more flights/i.test(e.innerText || e.getAttribute('aria-label') || ''));
  if (botao) { botao.click(); await sleep(4000); }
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


def link_oferta(ida, volta, cfg):
    """Abre no Google a busca de ida e volta exatamente com os aeroportos da oferta."""
    return url_tfs([(cfg["data_ida"], [ida["origem"]], [ida["destino"]]),
                    (cfg["data_volta"], [volta["origem"]], [volta["destino"]])], ida_e_volta=True)


def _conexoes(txt):
    t = (txt or "").lower()
    if "sem escala" in t or "direto" in t or "nonstop" in t:
        return 0
    for ch in t:
        if ch.isdigit():
            return int(ch)
    return 0


def _ler_pagina(page, url, data, rotulo, log, tentativas=2):
    for tentativa in range(tentativas):
        if tentativa:
            time.sleep(30)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            for texto in ("Rejeitar tudo", "Reject all"):
                botao = page.get_by_role("button", name=texto)
                if botao.count():
                    botao.first.click()
                    page.wait_for_load_state("domcontentloaded")
                    break
            try:
                page.wait_for_selector("li:has-text('R$'), :text('Algo deu errado')",
                                       timeout=25000)
            except Exception:  # noqa: BLE001
                pass
            base.checar_bloqueio(page)
            if page.get_by_text("Algo deu errado").count():
                log(f"    {rotulo}: o Google respondeu 'Algo deu errado' (tentativa {tentativa + 1})")
                continue
            brutos = page.evaluate(EXTRAIR_JS)
            unicos = {}
            for b in brutos:
                p = base.preco_br(b["preco"])
                if not p or not b["rota"]:
                    continue
                o, d = (b["rota"].replace("–", "-").split("-") + ["", ""])[:2]
                v = base.voo("google", b["companhia"], o, d, data, b["saida"], b["chegada"],
                             _conexoes(b["paradas_txt"]), p, url)
                k = (v["saida"], v["chegada"], v["companhia"], o, d, v["conexoes"])
                if k not in unicos or unicos[k]["preco"] > p:
                    unicos[k] = v
            if page.get_by_text("Algo deu errado").count():
                log(f"    {rotulo}: o Google respondeu 'Algo deu errado' (tentativa {tentativa + 1})")
                continue
            if unicos:
                log(f"    {rotulo}: {len(unicos)} voos")
                return list(unicos.values())
            # Essas rotas sempre têm voos; página vazia = o Google não carregou os resultados
            log(f"    {rotulo}: a página veio sem voos (tentativa {tentativa + 1})")
        except base.FonteBloqueada:
            raise
        except Exception as e:  # noqa: BLE001
            log(f"    {rotulo}: erro na tentativa {tentativa + 1}: {str(e)[:150]}")
    base.salvar_print(page, f"google_{rotulo}")
    return None  # None = falhou; [] = página sem voos


def pesquisar(ctx, cfg, origens, log, cache):
    """
    Devolve (ofertas, detalhes). `cache` é um dicionário guardado no estado.json com a
    última leitura boa de cada página; ele é atualizado aqui.
    """
    page = ctx.new_page()
    pausa = cfg["pausa_entre_pesquisas_segundos"]
    validade = timedelta(hours=cfg.get("google_reaproveitar_leitura_horas", 3))
    agora = datetime.now(FUSO)
    mapa = mapa_aeroportos(cfg)
    destinos = cfg["destino"]["aeroportos"]

    grupos = {}
    for o in origens:
        grupos.setdefault(o.get("grupo_google", o["nome"]), []).extend(o["aeroportos"])

    paginas = []
    for g, aeros in grupos.items():
        paginas.append((f"ida:{g}", f"ida {'/'.join(aeros)}", cfg["data_ida"], aeros, destinos))
    for g, aeros in grupos.items():
        paginas.append((f"volta:{g}", f"volta {'/'.join(aeros)}", cfg["data_volta"], destinos, aeros))

    trechos = {"ida": [], "volta": []}
    frescas, reaproveitadas, falhas = [], [], []
    inicio = time.time()
    lidas = {}
    pendentes = list(paginas)
    # 1ª passada em todas as páginas; 2ª passada só nas que falharam, depois de uma pausa
    for passada in (1, 2):
        if passada == 2:
            if not pendentes or time.time() - inicio > 6 * 60:
                break
            log(f"    Nova passada nas {len(pendentes)} páginas que falharam, depois de 45 s")
            time.sleep(45)
        falhou = []
        for n, pag in enumerate(pendentes):
            chave, rotulo, data, de, para = pag
            if n:
                time.sleep(pausa)
            voos = _ler_pagina(page, url_tfs([(data, de, para)]), data, rotulo, log,
                               tentativas=2 if passada == 1 else 1)
            if voos is None:
                falhou.append(pag)
            else:
                lidas[chave] = voos
        pendentes = falhou

    for chave, rotulo, data, de, para in paginas:
        voos = lidas.get(chave)
        if voos is not None:
            cache[chave] = {"quando": agora.isoformat(timespec="minutes"), "voos": voos}
            frescas.append(rotulo)
        else:
            antigo = cache.get(chave)
            if antigo and antigo.get("voos") and agora - datetime.fromisoformat(antigo["quando"]) <= validade:
                voos = antigo["voos"]
                reaproveitadas.append(f"{rotulo} (de {antigo['quando'][11:16]})")
                log(f"    {rotulo}: usando a leitura das {antigo['quando'][11:16]}")
            else:
                falhas.append(rotulo)
                continue
        trechos[chave.split(":")[0]] += voos
    page.close()

    if not frescas:
        raise RuntimeError("o Google não deixou ler nenhuma página nesta rodada "
                           f"({len(falhas)} falharam, {len(reaproveitadas)} reaproveitadas)")

    idas = [v for v in trechos["ida"] if ida_valida(v, mapa.get(v["origem"]), cfg)]
    voltas = [v for v in trechos["volta"] if volta_valida(v, cfg) and v["destino"] in mapa]

    def top(lista, campo):
        por = {}
        for v in sorted(lista, key=lambda v: v["preco"]):
            c = mapa[v[campo]]["nome"]
            if len(por.setdefault(c, [])) < 6:
                por[c].append(v)
        return [v for vs in por.values() for v in vs]

    # para a volta, guarda também as 6 mais baratas à tarde de cada cidade
    def top_volta(lista):
        tarde = [v for v in lista if cfg["volta_tarde_inicio"] <= v["saida"][:5] <= cfg["volta_tarde_fim"]]
        res = top(lista, "destino")
        return res + [v for v in top(tarde, "destino") if v not in res]

    ofertas = []
    for i in top(idas, "origem"):
        for v in top_volta(voltas):
            ofertas.append(base.oferta("google", i, v, i["preco"] + v["preco"], link_oferta(i, v, cfg)))
    detalhes = {"paginas_lidas_agora": frescas, "paginas_reaproveitadas": reaproveitadas,
                "paginas_com_falha": falhas, "idas_validas": len(idas), "voltas_validas": len(voltas)}
    if falhas or reaproveitadas:
        log(f"    Resumo Google: {len(frescas)} páginas lidas agora, {len(reaproveitadas)} reaproveitadas, "
            f"{len(falhas)} sem leitura")
    return ofertas, detalhes
