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
    def seguro(f):
        try: f()
        except Exception as e: show("ERRO " + f.__name__, str(e)[:400])
    def palacio():
        pg = ctx.new_page(); caps = []
        pg.on("request", lambda r: caps.append((r.method, r.url, (r.post_data or "")[:600])) if r.resource_type in ("xhr", "fetch") else None)
        pg.goto(lotes("palacio", 2)[1]["url"], wait_until="domcontentloaded"); pg.wait_for_selector("article.resultado-lote-card", timeout=30000); pg.wait_for_timeout(3000)
        show("palacio CARD", pg.evaluate("()=>document.querySelector('article.resultado-lote-card').outerHTML"), 5000)
        caps.clear()
        pg.evaluate("()=>{const c=document.querySelector('article.resultado-lote-card');(c.querySelector('img')||c).click()}"); pg.wait_for_timeout(8000)
        show("palacio REQ", caps, 4000)
        show("palacio URL", " ; ".join(x.url for x in ctx.pages))
        q = ctx.pages[-1]
        t = q.inner_text("body"); show("palacio DET", t[max(0, t.find("GM SPIN") - 300):], 7000)
        show("palacio FOTOS", q.evaluate("()=>[...document.querySelectorAll('img')].map(i=>i.src).filter(s=>/imagens_lote/.test(s))"), 4000)
    def copart():
        ids = {}
        pg = ctx.new_page(); pg.goto("https://www.copart.com.br/", wait_until="domcontentloaded"); pg.wait_for_timeout(4000)
        L = lotes("copart", 60)[::4]
        r = pg.evaluate(robo.JS_FETCH_MUITOS, [["https://www.copart.com.br/public/data/lotdetails/solr/" + l["id"] for l in L], 3, "include"])
        for t in r.values():
            try: d = json.loads(t)["data"]["lotDetails"]
            except Exception: continue
            ids.setdefault(d.get("scl"), []).append((d.get("scn"), d.get("yn"), d.get("pyn"), d.get("stt"), d.get("hk"), d.get("ft"), d.get("drvr"), d.get("cmmnts")))
        show("copart SCL", {str(k): v[:3] for k, v in ids.items()}, 5000)
        for u in [k for k in ids if k][:3]:
            q = ctx.new_page(); q.goto(u, wait_until="domcontentloaded", timeout=40000); q.wait_for_timeout(3000); t = q.inner_text("body")
            for m in list(re.finditer(r"R\$|taxa|comiss", t, re.I))[:1]: show("copart COND " + u, t[max(0, m.start() - 300):], 7000)
            q.close()
    def sodre():
        pg = ctx.new_page(); cap = {}
        def rq(r):
            if "/api/search-lots" in r.url and '"size":0' not in (r.post_data or ""): cap["b"], cap["h"] = r.post_data, r.headers
        pg.on("request", rq); pg.goto("https://www.sodresantoro.com.br/veiculos/lotes", wait_until="domcontentloaded"); pg.wait_for_timeout(12000)
        bd = json.loads(cap["b"]); bd.pop("aggs", None); bd["from"], bd["size"] = 0, 3; h = robo.hdr_util(cap["h"]); h.setdefault("content-type", "application/json")
        j = robo.fetch_json(pg, "/api/search-lots", {"method": "POST", "headers": h, "body": json.dumps(bd)}, "sodre")
        x = j["results"][0]; x["lot_pictures"] = len(x.get("lot_pictures") or []); show("sodre LOT", x, 9000)
    for f in (palacio, copart, sodre): seguro(f)
