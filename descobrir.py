import re, json
from playwright.sync_api import sync_playwright
import robo
def show(t, x, n=3000): print(f"@@ {t}: " + re.sub(r"\s+", " ", x)[:n])
base = "https://www.palaciodosleiloes.com.br/site/"
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(locale="pt-BR", user_agent=robo.UA); pg = ctx.new_page(); cap = {}
    pg.on("request", lambda r: cap.update(body=r.post_data, url=r.url) if "opcao=listar_lote" in (r.post_data or "") else None)
    pg.goto(f"{base}index.php?leilao_pesquisa=9034", wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(9000)
    show("PAGINACAO", pg.evaluate("()=>[...document.querySelectorAll('[onclick*=pagina],[class*=pagina]')].map(e=>(e.getAttribute('onclick')||'')+' '+e.className+' '+e.textContent.trim().slice(0,40)).slice(0,25).join(' ## ')"), 2500)
    sc = ctx.new_page(); vis = set()
    for tot in ("99",):
        for pag in range(0, 9):
            t0 = pg.evaluate("()=>Date.now()")
            c = re.sub(r"total_paginas=\d+", f"total_paginas={tot}", re.sub(r"paginacao=\d+", f"paginacao={pag}", cap["body"]))
            r = pg.evaluate(robo.JS_FETCH, [cap["url"], {"method": "POST", "headers": {"content-type": "application/x-www-form-urlencoded; charset=UTF-8", "x-requested-with": "XMLHttpRequest"}, "body": c}, "html"])
            sc.set_content(r["txt"], wait_until="domcontentloaded"); cs = sc.evaluate(robo.JS_PALACIO); ids = [x["ids"][-1] for x in cs]
            show(f"pag {pag}", f"{r['status']} n={len(cs)} novos={len({x['lote_id'] for x in cs}-vis)} ms={pg.evaluate('()=>Date.now()')-t0} {ids} {'' if cs else r['txt'][:300]}", 700); vis |= {x["lote_id"] for x in cs}
            pg.wait_for_timeout(3000)
