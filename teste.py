import time, json
from playwright.sync_api import sync_playwright
url = "https://www.maxmilhas.com.br/busca-passagens-aereas/RT/SJP/RIO/2027-05-27/2027-05-30/1/0/0/EC"
with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    ctx = b.new_context(locale="pt-BR", timezone_id="America/Sao_Paulo", viewport={"width":1366,"height":900})
    pg = ctx.new_page(); caps=[]
    def on(r):
        if "maxmilhas" in r.url and "json" in (r.headers.get("content-type") or ""):
            try: caps.append((r.url, r.text()))
            except Exception: pass
    pg.on("response", on)
    pg.goto(url, wait_until="domcontentloaded", timeout=60000); time.sleep(60)
    for u, t in caps:
        if "/offers/" in u:
            try: d = json.loads(t)
            except Exception: d = None
            keys = list(d.keys()) if isinstance(d, dict) else type(d).__name__
            o = (d.get("offers") or [None])[0] if isinstance(d, dict) else None
            print(json.dumps({"url": u[-60:], "len": len(t), "keys": keys,
                              "offer_keys": list(o.keys()) if isinstance(o, dict) else None,
                              "amostra": t[:2500]}, ensure_ascii=False), flush=True)
