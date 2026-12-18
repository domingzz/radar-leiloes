import json, re
from playwright.sync_api import sync_playwright
red = lambda x: re.sub(r"(AIza[\w-]{20,}|eyJ[\w.-]{20,}|[A-Za-z0-9_-]{40,})", "<RED>", x or "")
NOISE = r"google|facebook|doubleclick|hotjar|clarity|tiktok|insider|onetrust|cookielaw|rdstation|analytics|gtm|applicationinsights|linkedin|cdn-cgi|nr-data|wbot|mzworkspace|exchange-metrics"

def cap(page):
    reqs = []
    def on(r):
        try:
            rt = r.request.resource_type
            if rt in ("xhr", "fetch") and not re.search(NOISE, r.url):
                try: b = r.text()[:7000]
                except Exception: b = ""
                reqs.append((r.request.method, r.status, r.url, (r.request.post_data or "")[:1500], r.headers.get("content-type", ""), b))
        except Exception: pass
    page.on("response", on); return reqs

def dump(tag, reqs, n=20, blen=3500):
    for m, s, u, p, ct, b in reqs[:n]:
        print(f"REQ[{tag}] {m} {s} {red(u)[:400]} | POST: {red(p)[:1000]}")
        print(f"BODY[{tag}] {red(re.sub(r'\s+',' ',b))[:blen]}")

with sync_playwright() as pw:
    br = pw.chromium.launch(headless=True)
    ctx = br.new_context(locale="pt-BR", viewport={"width": 1400, "height": 1000}, user_agent=(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"))

    # ---------- VIP
    pg = ctx.new_page(); r = cap(pg)
    pg.goto("https://www.vipleiloes.com.br/", wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(8000)
    links = pg.evaluate("() => [...new Set([...document.querySelectorAll('a[href]')].map(a => a.href))].filter(h => h.includes('vipleiloes')).slice(0,120)")
    print("##### VIP LINKS", json.dumps(links))
    card = pg.evaluate("""() => { const el=[...document.querySelectorAll('*')].find(e=>/Valor Atual/.test(e.innerText||'') && (e.innerText||'').length<600 && e.querySelector('img')); let c=el; for(let i=0;i<3&&c;i++) c=c.parentElement; return c? c.outerHTML.slice(0,5000):'' }""")
    print("VIP_CARD", red(re.sub(r"\s+", " ", card)))
    dump("vip-home", r, 10, 800)
    for alvo in ["Seminovos", "Usados", "Sinistrados"]:
        el = pg.query_selector(f"text={alvo}")
        if el:
            r.clear()
            try:
                el.click(timeout=5000); pg.wait_for_timeout(7000)
                print(f"##### VIP click {alvo} -> {pg.url}")
                dump("vip-"+alvo, r, 12, 4000)
                print("VIP_TEXTO", red(pg.inner_text('body'))[:1500].replace("\n", " | "))
            except Exception as e: print("VIP click erro", e)
            break
    pg.close()

    # ---------- SATO
    pg = ctx.new_page(); r = cap(pg)
    pg.goto("https://satoleiloes.com.br/", wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(6000)
    links = pg.evaluate("() => [...new Set([...document.querySelectorAll('a[href]')].map(a => a.href+' :: '+(a.innerText||'').trim().slice(0,40)))].slice(0,150)")
    print("##### SATO LINKS", json.dumps(links, ensure_ascii=False))
    el = pg.query_selector("a:has-text('Carros')")
    if el:
        r.clear(); el.click(); pg.wait_for_timeout(8000)
        print("##### SATO carros ->", pg.url)
        dump("sato-carros", r, 15, 4500)
        print("SATO_TEXTO", red(pg.inner_text('body'))[:2000].replace("\n", " | "))
        lk = pg.evaluate("() => [...new Set([...document.querySelectorAll('a[href]')].map(a => a.href))].filter(h=>/lote|leilao/.test(h)).slice(0,30)")
        print("SATO_LOTE_LINKS", json.dumps(lk))
        if lk:
            r.clear(); pg.goto(lk[0], wait_until="domcontentloaded"); pg.wait_for_timeout(7000)
            print("##### SATO lote/leilao ->", pg.url); dump("sato-det", r, 15, 4500)
    pg.close()

    # ---------- PALÁCIO
    pg = ctx.new_page(); r = cap(pg)
    pg.goto("https://www.palaciodosleiloes.com.br/site/", wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(7000)
    for m, s, u, p, ct, b in r:
        if "carregar_leilao_em_andamento" in p or "listar_lote" in p:
            print(f"##### PALACIO {p[:200]}"); print("BODY", red(re.sub(r'\s+',' ',b))[:6000])
    links = pg.evaluate("() => [...new Set([...document.querySelectorAll('a[href]')].map(a => a.href+' :: '+(a.innerText||'').trim().slice(0,40)))].filter(x=>/leilao|lote/.test(x)).slice(0,60)")
    print("PALACIO_LINKS", json.dumps(links, ensure_ascii=False))
    pg.goto("https://www.palaciodosleiloes.com.br/site/index.php?leilao_pesquisa=9017", wait_until="domcontentloaded"); r.clear(); pg.wait_for_timeout(8000)
    for m, s, u, p, ct, b in r:
        if "listar_lote" in p:
            print("##### PALACIO listar_lote POST:", p); print("BODY", red(re.sub(r'\s+',' ',b))[:7000])
    lk = pg.evaluate("() => [...new Set([...document.querySelectorAll('a[href]')].map(a => a.href))].filter(h=>/lote/.test(h)).slice(0,10)")
    print("PALACIO_LOTE_LINKS", json.dumps(lk))
    pg.close()

    # ---------- SOLD (uma oferta completa)
    pg = ctx.new_page(); r = cap(pg)
    pg.goto("https://www.sold.com.br/categorias/carros-motos?searchType=opened&pageNumber=1&pageSize=30", wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(8000)
    for m, s, u, p, ct, b in r:
        if "offer-query" in u and "pageSize=30" in u:
            print("##### SOLD URL", u)
            try:
                j = json.loads(b + "") if b.endswith("}") else None
            except Exception: j = None
    full = pg.evaluate("""async () => { const r = await fetch('https://offer-query.superbid.net/offers/?filter=product.productType.description:carros-motos;stores.id:[1161,1741]&locale=pt_BR&orderBy=endDate:asc&pageNumber=1&pageSize=2&portalId=[2,15]&requestOrigin=store&searchType=opened'); return await r.text(); }""")
    print("SOLD_OFFER", red(full)[:9000])
    pg.close()
    br.close()
