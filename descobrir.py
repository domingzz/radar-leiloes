import json, re
from playwright.sync_api import sync_playwright
red = lambda x: re.sub(r"(AIza[\w-]{20,}|eyJ[\w.-]{20,}|[A-Za-z0-9_-]{60,})", "<RED>", x or "")
NOISE = r"google|facebook|doubleclick|hotjar|clarity|tiktok|insider|onetrust|cookielaw|rdstation|analytics|gtm|applicationinsights|linkedin|cdn-cgi|nr-data|wbot|mzworkspace|exchange-metrics|wtfismyip"
def cap(page):
    reqs = []
    def on(r):
        try:
            if r.request.resource_type in ("xhr", "fetch") and not re.search(NOISE, r.url):
                try: b = r.text()[:6000]
                except Exception: b = ""
                reqs.append((r.request.method, r.status, r.url, (r.request.post_data or "")[:800], dict(r.request.headers), b))
        except Exception: pass
    page.on("response", on); return reqs
sq = lambda s: re.sub(r"\s+", " ", s or "")

with sync_playwright() as pw:
    br = pw.chromium.launch(headless=True)
    ctx = br.new_context(locale="pt-BR", viewport={"width": 1400, "height": 1000}, user_agent=(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"))

    # SOLD: campos do produto
    pg = ctx.new_page()
    pg.goto("https://www.sold.com.br/categorias/carros-motos", wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(5000)
    t = pg.evaluate("""async () => (await fetch('https://offer-query.superbid.net/offers/?filter=product.productType.description:carros-motos;stores.id:[1161,1741]&locale=pt_BR&orderBy=endDate:asc&pageNumber=1&pageSize=1&portalId=[2,15]&requestOrigin=store&searchType=opened')).text()""")
    try:
        o = json.loads(t, strict=False)["offers"][0]
        for k in list(o):
            if k not in ("product", "auction", "offerDescription", "seller"): o.pop(k)
        print("SOLD_PRODUCT", red(sq(json.dumps(o, ensure_ascii=False)))[:9000])
    except Exception as e: print("SOLD erro", e, t[:500])
    pg.close()

    # VIP: card completo + headers da busca
    pg = ctx.new_page(); r = cap(pg)
    pg.goto("https://www.vipleiloes.com.br/pesquisa?classificacao=Usados", wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(8000)
    card = pg.evaluate("() => { const c=document.querySelector('.filter-grid .card-anuncio'); return c? c.outerHTML: '' }")
    print("VIP_CARD", red(sq(re.sub(r"<svg.*?</svg>", "", card, flags=re.S)))[:7000])
    for m, s, u, p, h, b in r:
        if "handler=pesquisar" in u:
            print("VIP_REQ", m, s, u, "HEADERS", json.dumps({k: (v[:20] + '…') for k, v in h.items() if k.lower() not in ('cookie', 'user-agent')}))
            print("VIP_POST_FULL", red(p)[:800]); break
    pag = pg.evaluate("() => [...document.querySelectorAll('.pagination a, [data-page], .page-link')].slice(0,12).map(a=>a.outerHTML.slice(0,200))")
    print("VIP_PAGINACAO", json.dumps(pag))
    pg.close()

    # PALÁCIO: card de lote
    pg = ctx.new_page()
    pg.goto("https://www.palaciodosleiloes.com.br/site/index.php?leilao_pesquisa=9017", wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(8000)
    card = pg.evaluate("""() => { const el=[...document.querySelectorAll('div')].find(e=>/^\\s*Sequ[eê]ncia\\s*\\d/.test(e.innerText||'') && /[ÚU]ltimo lance|Lance inicial|lances/.test(e.innerText||'') && (e.innerText||'').length<700); return el? el.outerHTML.slice(0,6000):'' }""")
    print("PALACIO_CARD", red(sq(card))[:6000])
    pg.close()

    # SATO: navegação SPA
    pg = ctx.new_page(); r = cap(pg)
    pg.goto("https://satoleiloes.com.br/", wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(7000)
    for alvo in ["text=Carros", "text=Todos os Leilões"]:
        el = pg.query_selector(alvo)
        print("SATO alvo", alvo, bool(el))
        if el:
            r.clear()
            try: el.click(timeout=5000)
            except Exception as e: print("click erro", e)
            pg.wait_for_timeout(8000)
            print("##### SATO apos", alvo, "->", pg.url)
            for m, s, u, p, h, b in r[:12]:
                print("SATO_REQ", m, s, red(u)[:300], "|", red(p)[:300]); print("SATO_BODY", red(sq(b))[:2500])
            break
    el = pg.query_selector("text=VER LEILÃO") or pg.query_selector("text=Ver leilão")
    if el:
        r.clear()
        try: el.click(timeout=5000)
        except Exception as e: print("click erro", e)
        pg.wait_for_timeout(8000)
        print("##### SATO leilao ->", pg.url)
        for m, s, u, p, h, b in r[:12]:
            print("SATO_REQ2", m, s, red(u)[:300], "|", red(p)[:300]); print("SATO_BODY2", red(sq(b))[:2500])
    pg.close()
    br.close()
