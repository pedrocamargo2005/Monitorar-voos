import time, json
from playwright.sync_api import sync_playwright
url = "https://www.maxmilhas.com.br/busca-passagens-aereas/RT/SJP/RIO/2027-05-27/2027-05-30/1/0/0/EC"
with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    ctx = b.new_context(locale="pt-BR", timezone_id="America/Sao_Paulo", viewport={"width":1366,"height":900})
    pg = ctx.new_page(); vistos=[]
    def on(r):
        if "/offers/" in r.url:
            info={"url": r.url[-70:], "status": r.status, "ct": r.headers.get("content-type"), "metodo": r.request.method}
            try:
                t=r.text(); info["len"]=len(t); info["amostra"]=t[:1800]
            except Exception as e:
                info["erro"]=str(e)[:200]
            print(json.dumps(info, ensure_ascii=False), flush=True)
    pg.on("response", on)
    pg.goto(url, wait_until="domcontentloaded", timeout=60000); time.sleep(70)
    txt = pg.evaluate("document.body.innerText")
    print("TEXTO_PAGINA", json.dumps(txt[:3000], ensure_ascii=False))
