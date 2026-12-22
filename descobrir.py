"""Diagnóstico temporário: o que cada site mostra na página de um lote (2 lotes por site)."""
import json, re
from playwright.sync_api import sync_playwright
import robo
db = json.load(open(robo.DB_PATH))
def lotes(s, n=2, f=lambda r: True):
    return [r for r in db.values() if r["site"] == s and r["status"] != "encerrado" and not r.get("fora_filtro") and f(r)][:n]
def show(t, x, n=6000):
    print(f"@@ {t}: " + (x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))[:n].replace("\n", " | "))
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(locale="pt-BR", user_agent=robo.UA, viewport={"width": 1400, "height": 1000})
    def abre(url, rot, rede=False, n=6000):
        pg = ctx.new_page(); caps = []
        def on(r):
            if rede and r.request.resource_type in ("xhr", "fetch") and "json" in (r.headers.get("content-type") or ""):
                try: caps.append((r.url, r.text()))
                except Exception: pass
        pg.on("response", on)
        try:
            pg.goto(url, wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(8000)
            show(rot + " TEXTO " + pg.url, pg.inner_text("body"), n)
            show(rot + " IMGS", list(dict.fromkeys(pg.evaluate("()=>[...document.querySelectorAll('img')].map(i=>i.src).filter(s=>s.startsWith('http'))")))[:40], 3500)
            show(rot + " LINKS", pg.evaluate("()=>[...document.querySelectorAll('a')].filter(a=>/edital|taxa|condi|laudo|pdf|lote/i.test(a.href+a.innerText)).map(a=>a.innerText.trim().slice(0,40)+' => '+a.href).slice(0,25)"), 2500)
            for u, t in caps[:14]: show(rot + " API " + u[:160], t, 3500)
        except Exception as e: show(rot + " ERRO", str(e)[:300])
        return pg
    for r in lotes("copart", 2, lambda r: r["condicao"] == "media_monta"):
        pg = abre(r["url"], "copart", True, 5000)
        pg.close()
    for r in lotes("sodre_santoro", 2): abre(r["url"], "sodre", True, 5000).close()
    for r in lotes("freitas", 2, lambda r: not r.get("condicao_txt")) + lotes("freitas", 1, lambda r: r["condicao"] == "media_monta"): abre(r["url"], "freitas", False, 6000).close()
    for r in lotes("palacio", 2): abre(r["url"], "palacio", True, 4000).close()
    for r in lotes("sold", 1): abre(r["url"], "sold", False, 5000).close()
    pg = ctx.new_page(); pg.goto("https://www.sold.com.br/", wait_until="domcontentloaded")
    i = lotes("sold", 1)[0]["id"]
    x = pg.evaluate(robo.JS_FETCH, [f"https://offer-query.superbid.net/offers/?filter=id:{i}&locale=pt_BR&pageNumber=1&pageSize=1&portalId=[2,15]&requestOrigin=store&searchType=opened", {"credentials": "omit"}, "json"])
    show("sold API", x["txt"], 9000)
