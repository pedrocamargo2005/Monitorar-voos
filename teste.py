import time, json
from playwright.sync_api import sync_playwright
URLS = {
 "momondo_SAO": "https://www.momondo.com.br/flight-search/SAO-RIO/2027-05-26/2027-05-30?sort=price_a",
 "momondo_SJP_flex": "https://www.momondo.com.br/flight-search/SJP-RIO/2027-05-26-flexible-3days/2027-05-30-flexible-3days?sort=price_a",
}
with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    for nome, url in URLS.items():
        ctx = b.new_context(locale="pt-BR", timezone_id="America/Sao_Paulo", viewport={"width":1366,"height":900})
        pg = ctx.new_page(); jsons=[]
        pg.on("response", lambda r: jsons.append((r.url[:120], r.status)) if "json" in (r.headers.get("content-type") or "") else None)
        r = pg.goto(url, wait_until="domcontentloaded", timeout=60000)
        time.sleep(40)
        txt = pg.evaluate("document.body ? document.body.innerText : ''")
        print(json.dumps({"nome": nome, "status": r.status if r else None, "titulo": pg.title()[:100], "url": pg.url[:150],
                          "texto": txt[:1500], "json": jsons[:15]}, ensure_ascii=False), flush=True)
        ctx.close()
