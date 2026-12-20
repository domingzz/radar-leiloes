import json, re
from playwright.sync_api import sync_playwright
red = lambda x: re.sub(r"(AIza[\w-]{20,}|eyJ[\w.-]{20,}|[A-Za-z0-9_-]{60,})", "<RED>", x or "")
URL = "https://www.sodresantoro.com.br/leilao/29430/lotes-encerrados/2840401"
with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    pg = b.new_context(locale="pt-BR", user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36").new_page()
    reqs = []
    def on(r):
        try:
            if r.request.resource_type in ("xhr", "fetch") and not re.search(r"google|facebook|hotjar|clarity|tiktok|gtm|analytics|onesignal", r.url):
                try: body = r.text()[:5000]
                except Exception: body = ""
                reqs.append((r.request.method, r.status, r.url, (r.request.post_data or "")[:1500], body))
        except Exception: pass
    pg.on("response", on)
    pg.goto(URL, wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(9000)
    print("TITULO", pg.title(), pg.url)
    print("TEXTO", red(re.sub(r"\s+", " ", pg.inner_text("body")))[:3000])
    for m, s, u, pd, body in reqs:
        print("REQ", m, s, red(u)[:300], "| POST:", red(pd)[:1200])
        print("BODY", red(re.sub(r"\s+", " ", body))[:3500])
    b.close()
