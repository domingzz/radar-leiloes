import json, re
from playwright.sync_api import sync_playwright
import robo
def show(t, x, n=3000):
    print(f"@@ {t}: " + re.sub(r"\s*\n\s*", " | ", x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))[:n])
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(locale="pt-BR", user_agent=robo.UA)
    pg = ctx.new_page(); reqs = []
    def on(r):
        if r.request.resource_type in ("xhr", "fetch", "websocket") and "freitas" in r.url:
            try: t = r.text()
            except Exception: t = ""
            reqs.append((r.request.method, r.url, (r.request.post_data or "")[:200], t[:500]))
    pg.on("response", on); pg.on("websocket", lambda w: show("WS", w.url))
    B = "https://www.freitasleiloeiro.com.br"
    parou = False
    for n in (1, 2, 4, 7, 12, 60):
        reqs.clear()
        r = pg.goto(f"{B}/Leiloes/LoteDetalhes?leilaoId=8237&loteNumero={n}", wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(5000)
        t = pg.inner_text("body")
        if r.status >= 400 or re.search("verifica[cç][aã]o de seguran", t, re.I): show("PAROU", f"{r.status} {t[:300]}"); parou = True; break
        i = t.find("Leiloes"); show(f"LOTE {n} {r.status} {pg.url}", t, 3500 if n in (1, 7) else 1800)
        if n in (1, 60):
            show("REQS", reqs, 3500)
            show("LINKS", pg.evaluate("()=>[...document.querySelectorAll('a')].map(a=>a.innerText.trim().slice(0,30)+'=>'+a.getAttribute('href')).filter(s=>/leil|lote|result|vend|ao ?vivo|audit/i.test(s)).slice(0,40)"), 3000)
        pg.wait_for_timeout(5000)
    if not parou:
        for u in ("/Leiloes/Lotes?leilaoId=8237", "/Leiloes/Leilao?leilaoId=8237"):
            r = pg.goto(B + u, wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(5000); show(f"PAG {u} {r.status}", pg.inner_text("body"), 1500)
            if r.status in (403, 429): break
