"""
Fontes que, no teste de 08/12/2026 a partir do GitHub, mostraram CAPTCHA ou bloqueio
anti-robô (Kayak, Skyscanner, Decolar, 123milhas).

O monitor NÃO tenta contornar essas proteções. A cada rodada ele abre a busca de
ida e volta uma vez: se aparecer bloqueio, a fonte fica marcada como "bloqueada" e
o monitor segue para a próxima. Se um dia a página abrir normalmente, a fonte fica
"com erro" e um print é guardado, para que o leitor de preços seja escrito com base
na página real (sem chutar o formato).
"""
import time

from . import base


def pesquisar_simples(nome, rotulo, montar_url, ctx, cfg, origens, log, prazo):
    o = origens[0]
    url = montar_url(o["codigo_busca"], cfg)
    page = ctx.new_page()
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=60000)
        time.sleep(12)
        if resp is not None and resp.status in (403, 429):
            base.salvar_print(page, f"{nome}_http{resp.status}")
            raise base.FonteBloqueada(f"o site recusou o acesso (HTTP {resp.status})")
        try:
            base.checar_bloqueio(page)
        except base.FonteBloqueada:
            base.salvar_print(page, f"{nome}_bloqueio")
            raise
        resp_txt = page.evaluate("document.body ? document.body.innerText.length : 0")
        if resp_txt < 200:
            base.salvar_print(page, f"{nome}_vazia")
            raise base.FonteBloqueada("a página veio vazia (o site recusou o acesso)")
        base.salvar_print(page, f"{nome}_pagina")
        raise RuntimeError(f"a página da {rotulo} abriu sem bloqueio, mas o leitor de preços desta "
                           "fonte ainda não foi escrito (veja o print em Actions → Artifacts)")
    finally:
        page.close()
