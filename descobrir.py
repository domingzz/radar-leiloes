import re, json
from playwright.sync_api import sync_playwright
import robo
def show(t, x, n=3000): print(f"@@ {t}: " + re.sub(r"\s+", " ", x)[:n])
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(locale="pt-BR", user_agent=robo.UA); pg = ctx.new_page()
    reqs = []
    pg.on("response", lambda r: reqs.append((r.request.method, r.url, (r.request.post_data or "")[:900])) if r.request.resource_type in ("xhr", "fetch") and "palacio" in r.url else None)
    pg.goto("https://www.palaciodosleiloes.com.br/site/index.php", wait_until="domcontentloaded", timeout=60000); pg.wait_for_selector("article.resultado-lote-card", timeout=30000); pg.wait_for_timeout(4000)
    show("REQS", json.dumps(reqs), 3500)
    cs = pg.evaluate("()=>[...document.querySelectorAll('article.resultado-lote-card')].map(c=>c.outerHTML)")
    show("N", str(len(cs)), 50); show("CARD0", re.sub(r"<svg[\s\S]*?</svg>", "", cs[0]), 4500); show("CARD3", re.sub(r"<svg[\s\S]*?</svg>", "", cs[3]), 3000)
    show("LEILOES", pg.evaluate("()=>[...document.querySelectorAll('[onclick*=leilao],[data-leilao],[href*=leilao]')].map(e=>(e.getAttribute('onclick')||e.getAttribute('href')||e.dataset.leilao)+' => '+e.textContent.replace(/\\s+/g,' ').trim().slice(0,110)).slice(0,40).join(' ## ')"), 5000)
