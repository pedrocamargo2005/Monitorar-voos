import time, json, urllib.parse
from playwright.sync_api import sync_playwright
from tfs import url
U = {"tfs": url([("2027-05-26", ["GRU","CGH","VCP"], ["GIG","SDU"])]),
     "q": "https://www.google.com/travel/flights?q=" + urllib.parse.quote("One way flights from São Paulo to Rio de Janeiro on 2027-05-26") + "&curr=BRL&hl=pt-BR&gl=BR"}
with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    for nome, u in U.items():
        ctx = b.new_context(locale="pt-BR", timezone_id="America/Sao_Paulo", viewport={"width":1366,"height":900})
        pg = ctx.new_page(); pg.goto(u, wait_until="domcontentloaded", timeout=60000); time.sleep(20)
        info = pg.evaluate("""() => ({li: document.querySelectorAll('li').length,
            liPreco: [...document.querySelectorAll('li')].filter(l => /R\\$/.test(l.innerText)).length,
            amostraLi: [...document.querySelectorAll('li')].filter(l => /R\\$/.test(l.innerText)).slice(0,2).map(l => l.innerText.slice(0,300)),
            role: [...document.querySelectorAll('[role=listitem],[role=option],[jsname]')].filter(e => /R\\$/.test(e.innerText) && /\\d\\d:\\d\\d/.test(e.innerText)).slice(0,2).map(e => e.tagName + ' ' + (e.getAttribute('role')||'') + ' | ' + e.innerText.slice(0,250)),
            texto: document.body.innerText.slice(0, 2500)})""")
        info.update({"nome": nome, "url": pg.url[:120], "titulo": pg.title()})
        print(json.dumps(info, ensure_ascii=False), flush=True)
        ctx.close()
