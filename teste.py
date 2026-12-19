import time, json
from playwright.sync_api import sync_playwright
url = "https://www.maxmilhas.com.br/busca-passagens-aereas/RT/SAO/RIO/2027-05-26/2027-05-30/1/0/0/EC"
with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    ctx = b.new_context(locale="pt-BR", timezone_id="America/Sao_Paulo", viewport={"width":1366,"height":900})
    pg = ctx.new_page(); reqs=[]
    pg.on("response", lambda r: reqs.append((r.status, r.url[:110])) if r.request.resource_type in ("xhr","fetch","document") else None)
    r = pg.goto(url, wait_until="domcontentloaded", timeout=60000); time.sleep(50)
    print(json.dumps({"status": r.status if r else None, "url": pg.url, "titulo": pg.title(),
                      "texto": pg.evaluate("document.body ? document.body.innerText.slice(0,2500) : ''"),
                      "reqs": reqs[:40]}, ensure_ascii=False), flush=True)
