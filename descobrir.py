import re, json, time
from playwright.sync_api import sync_playwright
import robo
def show(t, x, n=3000): print(f"@@ {t}: " + re.sub(r"\s+", " ", x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))[:n])
lim = lambda e: re.sub(r"<(script|style|svg)[\s\S]*?</\1>|<img[^>]*>|<i [^>]*></i>", "", e)
B = "https://www.palaciodosleiloes.com.br/site/auditorio_virtual/"
AJ = B + "ajax/auditorio_virtual.php?opcao_log="
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(locale="pt-BR", user_agent=robo.UA)
    q = ctx.new_page(); reqs = []
    q.on("request", lambda r: reqs.append((r.url[-70:], (r.post_data or "")[:300])) if "opcao_log=listar_lotes&" in r.url or "exibir_lote" in r.url else None)
    q.goto(B + "index.php?lote=9034_710", wait_until="domcontentloaded", timeout=60000); q.wait_for_timeout(8000)
    show("REQS", reqs)
    H = {"content-type": "application/x-www-form-urlencoded; charset=UTF-8", "x-requested-with": "XMLHttpRequest"}
    post = lambda op, cl, body: q.evaluate(robo.JS_FETCH, [f"{AJ}{op}&cl_log={cl}", {"method": "POST", "headers": H, "body": body}, "html"])
    for cl in ("9034", "9022", "9025", "9033"):
        for pag in (1, 2):
            x = post("listar_lotes", cl, f"opcao=listar_lotes&cl={cl}&pagina_lotes={pag}&foco_automatico=0&registros_por_pagina=24&sincronizacao_incremental=0&revisao_galeria=&codigos_conhecidos=&busca=")
            t = x["txt"]; arts = re.findall(r"<article class=\"cartao-lote-galeria[\s\S]*?</article>", t)
            res = re.search(r'dados-resumo-galeria"([^>]*)', t)
            show(f"LISTA {cl} p{pag} {x['status']} {len(t)} arts {len(arts)}", res[1] if res else t[:300], 400)
            for a in arts[:4]:
                show("  c", [re.search(rf'data-{k}="([^"]*)"', a)[1] if re.search(rf'data-{k}="([^"]*)"', a) else None for k in ("codigo-lote", "numero-lote", "situacao-lote", "horario-encerramento", "lance-atual", "lance-inicial")] + [robo.norm(re.sub(r"<[^>]+>", " ", a[a.find("corpo-lote-galeria"):]))[:400]], 600)
            q.wait_for_timeout(2500)
    ids = re.findall(r'data-codigo-lote="(\d+)"', t)[:1]
    for cl, cod in (("9033", ids[0] if ids else ""), ("9034", "")):
        if not cod:
            t2 = post("listar_lotes", cl, f"opcao=listar_lotes&cl={cl}&pagina_lotes=1&foco_automatico=0&registros_por_pagina=24&sincronizacao_incremental=0&revisao_galeria=&codigos_conhecidos=&busca=")["txt"]
            cod = (re.findall(r'<article[^>]*data-codigo-lote="(\d+)"', t2) or [""])[0]
        x = post("exibir_lote_selecionado", cl, f"opcao=exibir_lote_selecionado&cl={cl}&codigo_lote={cod}&registrar_visualizacao=0&usar_video_lote=0&manter_live_lote=0&url_live_preservada=")
        t = lim(x["txt"]); show(f"FICHA {cl} {cod} {x['status']} {len(t)} fotos {len(set(re.findall('data-url-foto=.([^ >]+)', x['txt'])))}", re.sub(r"<[^>]+>", " | ", t[t.find("descricao-principal"):]), 3500); q.wait_for_timeout(3000)
    # cartão da listagem comum sem ano
    q.goto("https://www.palaciodosleiloes.com.br/site/index.php?leilao_pesquisa=9034", wait_until="domcontentloaded", timeout=60000)
    try: q.wait_for_selector("article.resultado-lote-card", timeout=25000)
    except Exception: pass
    for c in q.evaluate(robo.JS_PALACIO)[:8]: show("CARD", c, 700)
    r = ctx.request.get("https://www.palaciodosleiloes.com.br/robots.txt"); show(f"ROBOTS {r.status}", r.text(), 800)
