import re, json
from playwright.sync_api import sync_playwright
import robo
db = json.load(open(robo.DB_PATH))
def show(t, x, n=3000): print(f"@@ {t}: " + re.sub(r"\s+", " ", x)[:n])
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(locale="pt-BR", user_agent=robo.UA); pg = ctx.new_page()
    for d in ("2026-12-22", "2026-12-23", "2026-12-19"):
        r = next(x for x in db.values() if x["site"] == "palacio" and x["data_leilao"].startswith(d) and "lote=" in x["url"])
        z = pg.goto(r["url"], wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(8000)
        t = pg.inner_text("body"); show(f"{d} {z.status} {pg.url}", t, 2600)
        if z.status >= 400: break
        for m in list(re.finditer(r"arrematad|vendid|Lance atual|lance final|encerrad", t, re.I))[:5]: show("CTX", t[max(0, m.start()-150):m.end()+120], 300)
        pg.wait_for_timeout(8000)
