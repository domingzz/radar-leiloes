"""Diagnóstico: registra as chamadas JSON e o HTML das páginas de cada site (não altera o painel)."""
import json, sys
from pathlib import Path
from playwright.sync_api import sync_playwright

PAGINAS = {
    "copart_busca": "https://www.copart.com.br/lotSearchResults/?free=true&query=fiorino",
    "copart_lote": "https://www.copart.com.br/lot/1174090",
    "sodre_busca": "https://www.sodresantoro.com.br/veiculos/lotes",
    "sodre_lote": "https://leilao.sodresantoro.com.br/leilao/29338/lote/2840181/",
    "freitas_busca": "https://www.freitasleiloeiro.com.br/Leiloes/Pesquisar?Categoria=1",
    "freitas_lote": "https://www.freitasleiloeiro.com.br/Leiloes/LoteDetalhes?leilaoId=8232&loteNumero=3",
}
OUT = Path("diag"); OUT.mkdir(exist_ok=True)

with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    ctx = b.new_context(locale="pt-BR", viewport={"width": 1400, "height": 1000}, user_agent=(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"))
    for nome, url in PAGINAS.items():
        page = ctx.new_page()
        reqs = []
        def on_resp(r, reqs=reqs):
            try:
                rt = r.request.resource_type
                ct = r.headers.get("content-type", "")
                if rt in ("xhr", "fetch") or "json" in ct:
                    try: body = r.text()[:30000]
                    except Exception: body = ""
                    reqs.append({"url": r.url, "method": r.request.method, "post": (r.request.post_data or "")[:3000],
                                 "status": r.status, "ct": ct, "body": body})
            except Exception as e:
                pass
        page.on("response", on_resp)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(7000)
            page.mouse.wheel(0, 5000); page.wait_for_timeout(2500)
            html = page.content()
            imgs = page.evaluate("() => [...document.images].map(i => [i.src, i.naturalWidth, i.naturalHeight]).slice(0,80)")
        except Exception as e:
            html, imgs = f"ERRO {e}", []
        (OUT / f"{nome}.html").write_text(html, encoding="utf-8")
        (OUT / f"{nome}.json").write_text(json.dumps({"url": url, "imgs": imgs, "reqs": reqs}, ensure_ascii=False, indent=1), encoding="utf-8")
        import re as _re
        red = lambda x: _re.sub(r"(AIza[\w-]{20,}|eyJ[\w.-]{20,}|[A-Za-z0-9_-]{40,})", "<RED>", x)
        print("#####", nome, len(html), "bytes html,", len(reqs), "reqs")
        for r in reqs:
            print("REQ", r["method"], r["status"], red(r["url"])[:300], "| POST:", red(r["post"])[:800])
            print("BODY", red(r["body"])[:6000].replace("\n", " "))
        print("IMGS", json.dumps(imgs[:40]))
        txt = _re.sub(r"<script.*?</script>|<style.*?</style>|<svg.*?</svg>", "", html, flags=_re.S)
        print("HTML", red(_re.sub(r"\s+", " ", txt))[:40000])
        page.close()
    b.close()
