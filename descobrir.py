"""Diagnóstico de novos sites: o que a página carrega (JSON), se há bloqueio anti-robô e onde ficam os veículos."""
import json, re
from playwright.sync_api import sync_playwright

SITES = {
    "vip": "https://www.vipleiloes.com.br/",
    "sold": "https://www.sold.com.br/",
    "superbid": "https://www.superbid.net/",
    "sato": "https://www.satoleiloes.com.br/",
    "palacio": "https://www.palaciodosleiloes.com.br/",
}
BLOQ = re.compile(r"(just a moment|verifica[cç][aã]o de seguran|captcha|cf-chl|access denied|attention required|are you a robot|incapsula|perimeterx|datadome)", re.I)
red = lambda x: re.sub(r"(AIza[\w-]{20,}|eyJ[\w.-]{20,}|[A-Za-z0-9_-]{40,})", "<RED>", x or "")

def visitar(ctx, nome, url, rotulo):
    page = ctx.new_page(); reqs = []
    def on_resp(r):
        try:
            rt = r.request.resource_type; ct = r.headers.get("content-type", "")
            if (rt in ("xhr", "fetch") or "json" in ct) and not re.search(r"google|facebook|doubleclick|hotjar|clarity|tiktok|insider|onetrust|cookielaw|rdstation|analytics|gtm", r.url):
                try: body = r.text()[:4000]
                except Exception: body = ""
                reqs.append((r.request.method, r.status, r.url, (r.request.post_data or "")[:600], ct, body))
        except Exception: pass
    page.on("response", on_resp)
    st = 0
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=60000); st = resp.status if resp else 0
        page.wait_for_timeout(8000); page.mouse.wheel(0, 4000); page.wait_for_timeout(2500)
    except Exception as e:
        print(f"##### {nome}/{rotulo} ERRO {e}"); page.close(); return []
    titulo = page.title(); html = page.content(); txt = page.inner_text("body")[:200000] if page.query_selector("body") else ""
    bloq = BLOQ.search(titulo + " " + html[:20000])
    links = page.evaluate("""() => [...document.querySelectorAll('a[href]')].map(a => [a.href, (a.innerText||'').trim().slice(0,60)])""")
    imgs = page.evaluate("() => [...document.images].filter(i=>i.naturalWidth>200).map(i=>[i.src,i.naturalWidth,i.naturalHeight]).slice(0,8)")
    print(f"##### {nome}/{rotulo} url={page.url} status={st} titulo={titulo!r} bloqueio={bool(bloq)} {bloq.group(0) if bloq else ''}")
    print(f"TEXTO {red(re.sub(chr(10)+'+',' | ',txt))[:1500]}")
    print(f"IMGS {json.dumps(imgs)}")
    for m, s, u, p, ct, b in reqs[:25]:
        print(f"REQ {m} {s} {red(u)[:250]} | ct={ct[:30]} | POST: {red(p)[:400]}")
        if "json" in ct or b[:1] in "{[":
            print(f"BODY {red(b)[:1800]}")
    veic = [l for l in links if re.search(r"ve[ií]cul|carro|automo|autom[oó]ve", l[0] + " " + l[1], re.I)]
    lotes = [l for l in links if re.search(r"lote|/item|/produto|/oferta|/offer", l[0], re.I)]
    print(f"LINKS_VEIC {json.dumps(veic[:20], ensure_ascii=False)}")
    print(f"LINKS_LOTE {json.dumps(lotes[:10], ensure_ascii=False)}")
    page.close()
    return veic

with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    ctx = b.new_context(locale="pt-BR", viewport={"width": 1400, "height": 1000}, user_agent=(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"))
    for nome, url in SITES.items():
        veic = visitar(ctx, nome, url, "home")
        vistos = set()
        for href, _ in veic:
            base = href.split("#")[0]
            if base in vistos or base.rstrip("/") == url.rstrip("/"): continue
            vistos.add(base); visitar(ctx, nome, base, "veiculos"); break
    b.close()
