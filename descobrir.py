import json, re, subprocess, sys
from playwright.sync_api import sync_playwright
import robo
db = json.load(open(robo.DB_PATH))
def show(t, x, n=6000):
    print(f"@@ {t}: " + (x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))[:n].replace("\n", " | "))
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(locale="pt-BR", user_agent=robo.UA)
    try:
        L = [r for r in db.values() if r["site"] == "palacio" and r["status"] != "encerrado"][:2]
        pg = ctx.new_page(); pg.goto(L[1]["url"], wait_until="domcontentloaded"); pg.wait_for_timeout(6000)
        show("FN", pg.evaluate("()=>String(window.exibir_lote)"), 2500)
        lid = re.search(r"leilao_pesquisa=(\d+)", L[1]["url"]).group(1)
        reqs = []
        ctx.on("request", lambda r: reqs.append((r.method, r.url, r.post_data)) if "auditorio_virtual" in r.url and r.is_navigation_request() else None)
        with ctx.expect_page() as np: pg.evaluate(f"()=>exibir_lote({L[1]['id']},{lid})")
        q = np.value; q.wait_for_timeout(6000); show("REQ", reqs, 1500)
        show("HTML", q.evaluate("""()=>{const b=document.body.innerHTML.replace(/<svg[\\s\\S]*?<\\/svg>/g,'').replace(/<script[\\s\\S]*?<\\/script>/g,'');const i=b.indexOf('FUNCIONANDO');return b.slice(Math.max(0,i-9000),i+1500)}"""), 11000)
        m = reqs[0]
        r = pg.evaluate(robo.JS_FETCH, [m[1], {"method": "POST", "headers": {"content-type": "application/x-www-form-urlencoded"}, "body": m[2]}, "html"])
        show("FETCH", f"{r['status']} len {len(r['txt'])} func {'FUNCIONANDO' in r['txt']} fotos {len(re.findall('imagens_lote', r['txt']))}")
    except Exception as e: show("ERRO palacio", str(e)[:500])
    try:
        for idc in (612, 783, 2591, 1805):
            r = ctx.request.get(f"https://erp.copart.com.br/DocsSite/CondicoesEspecificas.aspx?idc={idc}", timeout=40000)
            show(f"COPART {idc}", f"{r.status} {r.headers.get('content-type')} {r.headers.get('content-disposition')}")
            open("/tmp/c.bin", "wb").write(r.body())
            if r.body()[:4] == b"%PDF":
                t = subprocess.run(["pdftotext", "-layout", "/tmp/c.bin", "-"], capture_output=True, text=True).stdout
                t = re.sub(r"\s+", " ", t); show("TAXAS", " ## ".join(t[max(0, m.start()-120):m.end()+160] for m in list(re.finditer(r"R\$ ?\d|\d ?%", t))[:12]), 5000)
    except Exception as e: show("ERRO copart", str(e)[:500])
