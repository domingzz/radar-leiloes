import re, json, time
from playwright.sync_api import sync_playwright
import robo
def show(t, x, n=3000): print(f"@@ {t}: " + re.sub(r"\s+", " ", x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))[:n])
B = "https://www.palaciodosleiloes.com.br/site/auditorio_virtual/"
TOPO = """() => { const a = document.querySelectorAll('article.cartao-lote-galeria')[1]; a.scrollIntoView({block:'center'}); const r = a.getBoundingClientRect(); const e = document.elementFromPoint(r.x + r.width/2, r.y + r.height/2);
 const c = []; let x = e; while (x && c.length < 6) { c.push(x.tagName + '.' + (x.className||'') + '#' + x.id); x = x.parentElement } return {ret: [r.x, r.y, r.width, r.height], pilha: c, vis: getComputedStyle(a).visibility}; }"""
FECHAR = """() => [...document.querySelectorAll('button')].filter(b => /fechar|ok|entendi|ciente|continuar/i.test(b.className + b.innerText + (b.getAttribute('aria-label')||''))).map(b => [b.className, (b.innerText||'').trim().slice(0,40), b.getAttribute('aria-label'), b.offsetParent !== null]).slice(0,15)"""
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(locale="pt-BR", user_agent=robo.UA, viewport={"width": 1400, "height": 1000})
    q = ctx.new_page(); q.route(re.compile("/imagens_lote/"), lambda r: r.abort())
    q.goto(B + "index.php?lote=9034_710", wait_until="domcontentloaded", timeout=60000); q.wait_for_timeout(8000)
    show("TOPO", q.evaluate(TOPO), 1500); show("BOTOES", q.evaluate(FECHAR), 2000)
    f = q.locator(".botao-fechar-lote-selecionado:visible"); show("fechar visiveis", str(f.count()))
    if f.count():
        try: f.first.click(timeout=5000); q.wait_for_timeout(2500)
        except Exception as e: show("ERRO fechar", str(e)[:900])
    show("TOPO2", q.evaluate(TOPO), 1500)
    for i in (1, 2, 3):
        cid = q.evaluate("i => document.querySelectorAll('article.cartao-lote-galeria')[i]?.dataset.codigoLote", i)
        try:
            t0 = time.time(); q.click(f"article.cartao-lote-galeria[data-codigo-lote='{cid}'] .descricao-lote-galeria", timeout=6000); q.wait_for_timeout(3000)
            d = q.evaluate(robo.JS_PAL_FICHA); show(f"CLIQUE {cid} {round(time.time()-t0,1)}", robo.palacio_ficha(d) | {"id": d["id"], "fotos": len(d["fotos"])}, 1300)
        except Exception as e: show("ERRO clique", str(e)[:900]); show("TOPO3", q.evaluate(TOPO), 900)
        f = q.locator(".botao-fechar-lote-selecionado:visible"); show("fechar visiveis", str(f.count()))
        if f.count():
            try: f.first.click(timeout=5000)
            except Exception as e: show("ERRO fechar", str(e)[:500])
        q.wait_for_timeout(2000)
    try:
        q.click("nav.paginacao-auditorio:not(.paginacao-historico-compacta) button[aria-label='Próxima página']", timeout=8000); q.wait_for_timeout(4000); x = q.evaluate(robo.JS_PAL_CARTOES); show("PAG", [x["pagina"], len(x["lotes"])])
    except Exception as e: show("ERRO pag", str(e)[:900])
