import re, json, collections
from playwright.sync_api import sync_playwright
import robo
db = json.load(open(robo.DB_PATH))
def show(t, x, n=3000): print(f"@@ {t}: " + re.sub(r"\s+", " ", x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))[:n])
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(locale="pt-BR", user_agent=robo.UA)
    try:
        pg = ctx.new_page(); pg.goto("https://www.sold.com.br/", wait_until="domcontentloaded", timeout=60000)
        S = sorted((r for r in db.values() if r["site"] == "sold" and r["status"] == "encerrado"), key=lambda r: r.get("data_leilao") or "", reverse=True)
        show("SOLD n", [len(S), S[-1]["data_leilao"] if S else None])
        for r in S[:25]:
            x = pg.evaluate(robo.JS_FETCH, [f"https://offer-query.superbid.net/offers/?filter=id:{r['id']}&locale=pt_BR&pageNumber=1&pageSize=1&portalId=[2,15]&requestOrigin=store&searchType=closed", {"credentials": "omit"}, "json"])
            o = ((json.loads(x["txt"]).get("offers") or [None])[0]) or {}
            d = o.get("offerDetail") or {}; st = o.get("offerStatus") or {}
            show("S", [r["id"], r["titulo"][:22], o.get("endDate"), "st", o.get("statusId"), [k for k, v in st.items() if v is True], "bids", o.get("totalBids"), "ini", d.get("initialBidValue"), "max", d.get("currentMaxBid"), "res", d.get("reservedPrice"), "price", o.get("price"), "win", sorted((o.get("winnerBid") or {}).keys()), "qs", o.get("quantitySold")], 420)
            pg.wait_for_timeout(1500)
    except Exception as e: show("ERRO sold", str(e)[:300])
    try:
        q = ctx.new_page(); got = {}
        def cap(r):
            m = re.search(r"opcao_log=(listar_historico_leilao|exibir_lote_selecionado)", r.url)
            if m:
                try: got[m[1]] = r.text()
                except Exception: pass
        q.on("response", cap)
        q.goto("https://www.palaciodosleiloes.com.br/site/auditorio_virtual/index.php?lote=9030_800", wait_until="domcontentloaded", timeout=60000); q.wait_for_timeout(8000)
        h = got.get("listar_historico_leilao", ""); show(f"PAL HIST {len(h)}", h, 5000)
        e = got.get("exibir_lote_selecionado", ""); show(f"PAL LOTE {len(e)}", re.sub(r"<(script|style)[\s\S]*?</\1>|data:image[^\"']+", "", e), 4500)
    except Exception as e: show("ERRO palacio", str(e)[:300])
