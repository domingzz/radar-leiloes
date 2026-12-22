import re, json
from playwright.sync_api import sync_playwright
import robo
def show(t, x, n=3000): print(f"@@ {t}: " + re.sub(r"\s+", " ", x)[:n])
base = "https://www.palaciodosleiloes.com.br/site/"
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(locale="pt-BR", user_agent=robo.UA); pg = ctx.new_page(); cap = {}
    pg.on("request", lambda r: cap.update(body=r.post_data, url=r.url) if "opcao=listar_lote" in (r.post_data or "") else None)
    pg.goto(base, wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(6000)
    ls = pg.evaluate("""() => [...document.querySelectorAll('a[href*="leilao_pesquisa="]')].map(a => a.getAttribute('href').replace(/.*leilao_pesquisa=/,'') +' | '+ (a.innerText||'').replace(/\\s+/g,' ').trim().slice(0,120))""")
    show("LEILOES", " ## ".join(ls), 4000)
    sc = ctx.new_page()
    for lid in ("9030", "9034", "9022"):
        cap.clear(); z = pg.goto(f"{base}index.php?leilao_pesquisa={lid}", wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(9000)
        show(f"{lid} {z.status} CORPO", (cap.get("body") or "-"), 700)
        if "body" not in cap: show("TXT", pg.inner_text("body"), 500); continue
        r = pg.evaluate(robo.JS_FETCH, [cap["url"], {"method": "POST", "headers": {"content-type": "application/x-www-form-urlencoded; charset=UTF-8", "x-requested-with": "XMLHttpRequest"}, "body": re.sub(r"paginacao=\d+", "paginacao=0", cap["body"])}, "html"])
        sc.set_content(r["txt"], wait_until="domcontentloaded"); cs = sc.evaluate(robo.JS_PALACIO); show("N", f"{r['status']} {len(cs)}")
        for c in cs[:3]: show("CARD", json.dumps(c, ensure_ascii=False), 1100)
        pg.wait_for_timeout(6000)
