import re, json
from playwright.sync_api import sync_playwright
import robo
def show(t, x, n=3000): print(f"@@ {t}: " + re.sub(r"\s+", " ", x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))[:n])
lim = lambda e: re.sub(r"<(script|style|svg)[\s\S]*?</\1>|<img[^>]*>|<i [^>]*></i>", "", e)
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(locale="pt-BR", user_agent=robo.UA)
    q = ctx.new_page(); got = {}
    def cap(r):
        m = re.search(r"opcao_log=(\w+)", r.url)
        if m:
            try: got.setdefault(m[1], []).append(r.text())
            except Exception: pass
    q.on("response", cap)
    q.goto("https://www.palaciodosleiloes.com.br/site/auditorio_virtual/index.php?lote=9030_895", wait_until="domcontentloaded", timeout=60000); q.wait_for_timeout(75000)
    show("OPS", {k: [len(v), len(v[0])] for k, v in got.items()})
    e = lim(got.get("exibir_lote_selecionado", [""])[0]); i = e.find("descricao-detalhada"); show("FICHA FINAL", e[i:], 3500)
    show("VALORES", re.findall(r".{60}(?:R\$|valor|arremat|lance)[^<]{0,80}", e, re.I)[:20], 2500)
    l = lim(got.get("listar_lotes", [""])[0]); show(f"LOTES {len(l)}", l, 6000)
    for k in got:
        if len(got[k]) > 1 and k not in ("listar_lotes", "exibir_lote_selecionado"): show("REP " + k, lim(got[k][-1]), 1200)
    show("LOTES ULT", lim(got.get("listar_lotes", [""])[-1]), 1500)
