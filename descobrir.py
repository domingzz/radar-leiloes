import re
from playwright.sync_api import sync_playwright
import robo
def show(t, x, n=3000): print(f"@@ {t}: " + re.sub(r"\s+", " ", x)[:n])
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(locale="pt-BR", user_agent=robo.UA); pg = ctx.new_page(); caps = []
    def on(r):
        if r.request.resource_type in ("xhr", "fetch") and "freitasleiloeiro.com.br/" in r.url and "google" not in r.url:
            try: caps.append((r.url, r.text()))
            except Exception as e: caps.append((r.url, str(e)))
    pg.on("response", on)
    u = "https://www.freitasleiloeiro.com.br/Leiloes/LoteDetalhes?leilaoId=8237&loteNumero=1"
    pg.goto(u, wait_until="domcontentloaded"); pg.wait_for_timeout(6000)
    for c in caps: show("XHR " + c[0], c[1], 3500)
    h = pg.evaluate(robo.JS_FETCH, [u, {}, "html"])["txt"]
    for m in list(re.finditer(r"VENDIDO\b|Maior lance|statusLote|RetornarMaiorLance|SituacaoLote|60\.000", h, re.I))[:14]: show(f"RAW {m.start()} {m.group(0)}", h[max(0, m.start()-250):m.end()+250], 520)
    live = pg.content()
    for m in list(re.finditer(r">\s*VENDIDO\s*<|60\.000", live))[:4]: show("DOM", live[max(0, m.start()-500):m.end()+300], 850)
    r = pg.evaluate(robo.JS_FETCH, ["https://www.freitasleiloeiro.com.br/Leiloes/RetornarMaiorLanceLote?leilaoId=8237&loteNumero=2&modeloRecebePropostas=False", {}, "html"]); show("MAIOR 2", str(r["status"]) + " " + r["txt"], 3000)
