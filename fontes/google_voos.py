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
import urllib.parse
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import base
from regras import mapa_aeroportos, ida_valida, volta_valida, ida_flexivel_valida, datas_ida, datas_volta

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
    """Abre no Google a busca de ida e volta da cidade e das datas da oferta."""
    mapa = mapa_aeroportos(cfg)
    cidade = (mapa.get(ida["origem"]) or {}).get("nome", ida["origem"])
    q = (f"Flights from {cidade} to {cfg['destino']['nome']} on {ida.get('data') or cfg['data_ida']} "
         f"through {volta.get('data') or cfg['data_volta']}")
    return "https://www.google.com/travel/flights?q=" + urllib.parse.quote(q) + "&curr=BRL&hl=pt-BR&gl=BR"


def _conexoes(txt):
    t = (txt or "").lower()
    if "sem escala" in t or "direto" in t or "nonstop" in t:
        return 0
    for ch in t:
        if ch.isdigit():
            return int(ch)
    return 0


def _estabilizar(page, limite=15):
    """Espera a página parar de redirecionar (o Google às vezes troca de endereço logo após abrir)."""
    fim = time.time() + limite
    anterior = None
    while time.time() < fim:
        try:
            page.wait_for_load_state("load", timeout=10000)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1.5)
        if page.url == anterior:
            return
        anterior = page.url


def _consentimento(page, log, rotulo):
    """Página 'Antes de continuar' do Google: escolhe recusar o que não é essencial."""
    if "consent." not in page.url:
        return
    for texto in ("Rejeitar tudo", "Reject all", "Recusar tudo"):
        botao = page.get_by_role("button", name=texto)
        if botao.count():
            log(f"    {rotulo}: página de cookies do Google; recusando o não essencial")
            botao.first.click()
            _estabilizar(page)
            return


def _ler_pagina(page, url, data, rotulo, log, tentativas=2):
    for tentativa in range(tentativas):
        if tentativa:
            time.sleep(30)
        for _ in range(3):  # repete se a página trocar de endereço no meio da leitura
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                _estabilizar(page)
                _consentimento(page, log, rotulo)
                try:
                    page.wait_for_selector("li:has-text('R$'), :text('Algo deu errado')", timeout=25000)
                except Exception:  # noqa: BLE001
                    pass
                base.checar_bloqueio(page)
                if page.get_by_text("Algo deu errado").count():
                    log(f"    {rotulo}: o Google respondeu 'Algo deu errado' (tentativa {tentativa + 1})")
                    break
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
                if unicos:
                    log(f"    {rotulo}: {len(unicos)} voos")
                    return list(unicos.values())
                # Essas rotas sempre têm voos; página vazia = o Google não carregou os resultados
                log(f"    {rotulo}: a página veio sem voos (tentativa {tentativa + 1}); "
                    f"endereço {page.url[:70]}, título {page.title()[:60]!r}")
                break
            except base.FonteBloqueada:
                raise
            except Exception as e:  # noqa: BLE001
                if "Execution context was destroyed" in str(e) or "navigat" in str(e).lower():
                    log(f"    {rotulo}: a página mudou de endereço durante a leitura ({page.url[:70]}); lendo de novo")
                    time.sleep(3)
                    continue
                log(f"    {rotulo}: erro na tentativa {tentativa + 1}: {str(e)[:150]}")
                break
    base.salvar_print(page, f"google_{rotulo}")
    return None  # None = falhou


def _ler_lote(page, paginas, cache, pausa, validade, agora, log, segunda_passada=True):
    """
    Lê uma lista de páginas (chave, rótulo, data, de, para). Faz uma 2ª passada nas que
    falharam e, se ainda assim falhar, usa a última leitura boa guardada em `cache`.
    Devolve ({chave: voos}, frescas, reaproveitadas, falhas).
    """
    inicio = time.time()
    lidas, pendentes = {}, list(paginas)
    bloqueou = None
    for passada in (1, 2):
        if passada == 2:
            if not segunda_passada or not pendentes or time.time() - inicio > 6 * 60:
                break
            log(f"    Nova passada nas {len(pendentes)} páginas que falharam, depois de 45 s")
            time.sleep(45)
        falhou = []
        for n, pag in enumerate(pendentes):
            chave, rotulo, data, url = pag
            if n or passada == 1:
                time.sleep(pausa)
            try:
                voos = _ler_pagina(page, url, data, rotulo, log, tentativas=2 if passada == 1 else 1)
            except base.FonteBloqueada as e:
                bloqueou = str(e)
                log(f"    {rotulo}: o Google bloqueou ({e}); parando de pedir páginas nesta rodada")
                falhou += pendentes[n:]
                break
            if voos is None:
                falhou.append(pag)
            else:
                lidas[chave] = voos
        pendentes = falhou
        if bloqueou:
            break

    resultado, frescas, reaproveitadas, falhas = {}, [], [], []
    for chave, rotulo, data, url in paginas:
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
        resultado[chave] = voos
    if bloqueou:
        falhas.append("BLOQUEIO: " + bloqueou)
    return resultado, frescas, reaproveitadas, falhas


def url_busca(origem, destino, data):
    """Busca 'só ida' pelo nome da cidade (o Google interpreta e abre os resultados)."""
    q = f"One way flights from {origem} to {destino} on {data}"
    return "https://www.google.com/travel/flights?q=" + urllib.parse.quote(q) + "&curr=BRL&hl=pt-BR&gl=BR"


def pesquisar(ctx, cfg, origens, log, cache):
    """
    Devolve (ofertas, detalhes). `cache` guarda a última leitura boa de cada página
    (arquivo cache_google.json) e é atualizado aqui.

    Desde 19/12/2026 o Google não aceita mais o endereço de busca montado à mão, então a
    busca é feita pelo nome da cidade ("São Paulo" já inclui Guarulhos, Congonhas e
    Viracopos). Como o Google recusa muitas páginas vindas do GitHub, tudo é feito em
    rodízio: a cada rodada o robô lê só as páginas que estão há mais tempo sem leitura
    ("google_paginas_por_rodada" das datas principais + as das outras datas) e usa as
    leituras guardadas para o resto.
    """
    page = ctx.new_page()
    pausa = cfg["pausa_entre_pesquisas_segundos"]
    flex = cfg.get("datas_flexiveis") or {}
    validade = timedelta(hours=cfg.get("google_reaproveitar_leitura_horas", 6))
    validade_flex = timedelta(hours=flex.get("validade_horas", 36))
    agora = datetime.now(FUSO)
    mapa = mapa_aeroportos(cfg)
    rio = cfg["destino"]["nome"]

    # Cidades pesquisadas (Campinas vem junto na busca "São Paulo")
    nomes = [o["nome"] for o in origens if not (o["nome"] == "Campinas" and any(x["nome"] == "São Paulo" for x in origens))]

    def pag(tipo, d, cidade):
        if tipo == "ida":
            return (f"q_ida:{d}:{cidade}", f"ida {d[8:10]}/{d[5:7]} {cidade}", d, url_busca(cidade, rio, d))
        return (f"q_volta:{d}:{cidade}", f"volta {d[8:10]}/{d[5:7]} {cidade}", d, url_busca(rio, cidade, d))

    principais = [pag("ida", cfg["data_ida"], c) for c in nomes] + [pag("volta", cfg["data_volta"], c) for c in nomes]
    candidatas = [pag("ida", d, c) for d in datas_ida(cfg) if d != cfg["data_ida"] for c in nomes]
    candidatas += [pag("volta", d, c) for d in datas_volta(cfg) if d != cfg["data_volta"] for c in nomes]
    idade = lambda x: (cache.get(x[0]) or {}).get("quando") or ""
    n_princ = int(cfg.get("google_paginas_principais_por_rodada", 4))
    n_flex = int(flex.get("google_paginas_por_rodada", 2))
    rodizio = sorted(principais, key=idade)[:n_princ] + sorted(candidatas, key=idade)[:n_flex]
    paginas = rodizio
    lidas, frescas, reaproveitadas, falhas = _ler_lote(page, paginas, cache, pausa, validade, agora, log,
                                                       segunda_passada=False)
    page.close()

    trechos = {"ida": [], "volta": []}
    usadas = 0
    datas_leitura = [agora.isoformat(timespec="minutes")] * len(lidas)
    for c in principais + candidatas:
        tipo = "ida" if c[0].startswith("q_ida") else "volta"
        if c[0] in lidas:
            trechos[tipo] += lidas[c[0]]
            continue
        antigo = cache.get(c[0])
        # usa a última leitura boa de cada página (até "google_leitura_maxima_dias"); a data vai junto
        lim = timedelta(days=cfg.get("google_leitura_maxima_dias", 7))
        if antigo and antigo.get("voos") and agora - datetime.fromisoformat(antigo["quando"]) <= lim:
            trechos[tipo] += antigo["voos"]
            usadas += 1
            datas_leitura.append(antigo["quando"])
    bloqueio = next((f[len("BLOQUEIO: "):] for f in falhas if f.startswith("BLOQUEIO: ")), None)
    falhas = [f for f in falhas if not f.startswith("BLOQUEIO: ")]
    if not frescas and not usadas:
        if bloqueio:
            raise base.FonteBloqueada(bloqueio)
        raise RuntimeError("o Google não deixou ler nenhuma página nesta rodada e não há leituras guardadas válidas")
    if not frescas:
        log("    O Google recusou todas as páginas desta rodada; usando só as leituras guardadas.")
    candidatas = principais + candidatas
    usadas_flex = usadas
    for v in trechos["ida"] + trechos["volta"]:
        v.setdefault("data", cfg["data_ida"])

    idas = [v for v in trechos["ida"] if ida_flexivel_valida(v, mapa.get(v["origem"]), cfg)]
    voltas = [v for v in trechos["volta"] if volta_valida(v, cfg) and v["destino"] in mapa]

    def top(lista, campo, n):
        """Os n mais baratos de cada cidade em cada data."""
        por = {}
        for v in sorted(lista, key=lambda v: v["preco"]):
            k = (mapa[v[campo]]["nome"], v["data"])
            if len(por.setdefault(k, [])) < n:
                por[k].append(v)
        return [v for vs in por.values() for v in vs]

    # Ida: os mais baratos de cada cidade/data + os que cumprem a regra da noite do dia 26
    idas_noite = [v for v in idas if ida_valida(v, mapa.get(v["origem"]), cfg)]
    sel_idas = top(idas, "origem", 3)
    sel_idas += [v for v in top(idas_noite, "origem", 4) if v not in sel_idas]
    # Volta: os mais baratos de cada cidade/data + os mais baratos à tarde
    tarde = [v for v in voltas if cfg["volta_tarde_inicio"] <= v["saida"][:5] <= cfg["volta_tarde_fim"]]
    sel_voltas = top(voltas, "destino", 3)
    sel_voltas += [v for v in top(tarde, "destino", 3) if v not in sel_voltas]

    ofertas = []
    for i in sel_idas:
        for v in sel_voltas:
            ofertas.append(base.oferta("google", i, v, i["preco"] + v["preco"], link_oferta(i, v, cfg)))
    detalhes = {"bloqueio": bloqueio, "leitura_mais_antiga": min(datas_leitura) if datas_leitura else None,
                "paginas_lidas_agora": frescas, "paginas_reaproveitadas": reaproveitadas,
                "paginas_com_falha": falhas, "paginas_outras_datas_guardadas": usadas_flex,
                "paginas_outras_datas_total": len(candidatas),
                "idas_validas": len(idas_noite), "idas_todas_as_datas": len(idas), "voltas": len(voltas)}
    log(f"    Resumo Google: {len(frescas)} páginas lidas agora, {len(reaproveitadas)} reaproveitadas, "
        f"{len(falhas)} sem leitura; páginas com leitura válida: {usadas + len(lidas)} de {len(candidatas)}")
    return ofertas, detalhes
