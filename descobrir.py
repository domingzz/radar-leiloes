import re, json
from playwright.sync_api import sync_playwright
import robo
db = json.load(open(robo.DB_PATH))
def show(t, x, n=3000): print(f"@@ {t}: " + re.sub(r"\s+", " ", x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))[:n])
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(locale="pt-BR", user_agent=robo.UA)
    try:
        pg = ctx.new_page(); pg.goto("https://www.sold.com.br/", wait_until="domcontentloaded", timeout=60000)
        S = sorted((r for r in db.values() if r["site"] == "sold" and r["status"] == "encerrado"), key=lambda r: r.get("data_leilao") or "", reverse=True)[:2]
        show("SOLD LOTES", [(r["id"], r["titulo"], r["data_leilao"], r["lance"], r["url"]) for r in S])
        for r in S:
            for st in ("closed", "opened"):
                x = pg.evaluate(robo.JS_FETCH, [f"https://offer-query.superbid.net/offers/?filter=id:{r['id']}&locale=pt_BR&pageNumber=1&pageSize=1&portalId=[2,15]&requestOrigin=store&searchType={st}", {"credentials": "omit"}, "json"])
                try:
                    o = json.loads(x["txt"]); of = (o.get("offers") or [None])[0]
                    show(f"SOLD {st} {r['id']} {x['status']} total {o.get('total')}", {k: v for k, v in (of or {}).items() if re.search(r"status|bid|price|winner|end|sold|detail", k, re.I) and k != "product"}, 2200)
                except Exception as e: show("SOLD x", x["txt"][:300])
    except Exception as e: show("ERRO sold", str(e)[:300])
    try:
        q = ctx.new_page(); reqs = []
        q.on("response", lambda r: reqs.append((r.request.method, r.url[-90:], (r.request.post_data or "")[:260])) if r.request.resource_type in ("xhr", "fetch") and "palacio" in r.url else None)
        P = [r for r in db.values() if r["site"] == "palacio" and (r.get("data_leilao") or "").startswith("2026-12-22") and "9030_" in r["url"]]
        show("PAL", [(r["url"], r["titulo"], r["lance"], r["status"], r["status_txt"]) for r in P[:2]])
        z = q.goto(P[0]["url"], wait_until="domcontentloaded", timeout=60000); q.wait_for_timeout(9000); t = q.inner_text("body")
        show(f"PAL {z.status} {q.url}", t, 2500); i = t.find("Histórico do leilão"); show("PAL HIST", t[i:i + 1500] if i >= 0 else "-"); show("PAL REQS", reqs, 3500)
    except Exception as e: show("ERRO palacio", str(e)[:300])
