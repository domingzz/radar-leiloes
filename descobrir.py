import json, re, subprocess
from playwright.sync_api import sync_playwright
import robo
db = json.load(open(robo.DB_PATH))
def show(t, x, n=6000):
    print(f"@@ {t}: " + (x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))[:n].replace("\n", " | "))
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(locale="pt-BR", user_agent=robo.UA)
    try:
        q = ctx.new_page(); caps = []
        def on(r):
            if r.request.resource_type in ("xhr", "fetch") and "palaciodosleiloes" in r.url:
                try: t = r.text()
                except Exception: t = ""
                caps.append((r.request.method, r.url, (r.request.post_data or "")[:300], len(t), "FUNCIONANDO" in t or "descricao" in t, t[:200] if "FUNCIONANDO" in t else ""))
        q.on("response", on)
        q.goto("https://www.palaciodosleiloes.com.br/site/auditorio_virtual/index.php?lote=9022_301", wait_until="domcontentloaded"); q.wait_for_timeout(9000)
        show("URL", q.url); show("XHR", caps, 5000)
        show("GRADE", (q.evaluate("()=>document.querySelector('.grade-detalhes')?.textContent||''")).replace("  ", ""), 3000)
        show("DESC", q.evaluate("()=>document.querySelector('.descricao-detalhada')?.textContent||''"))
        show("NFOTOS", str(q.evaluate("()=>document.querySelectorAll('.miniatura-foto-lote').length")))
    except Exception as e: show("ERRO palacio", str(e)[:500])
    try:
        pg = ctx.new_page(); pg.goto("https://www.copart.com.br/", wait_until="domcontentloaded"); pg.wait_for_timeout(3000)
        ids = {}
        L = [r for r in db.values() if r["site"] == "copart" and r["status"] != "encerrado" and not r.get("fora_filtro")][::4]
        r = pg.evaluate(robo.JS_FETCH_MUITOS, [["https://www.copart.com.br/public/data/lotdetails/solr/" + l["id"] for l in L], 3, "include"])
        for t in r.values():
            try: d = json.loads(t)["data"]["lotDetails"]
            except Exception: continue
            ids.setdefault(d.get("scl"), []).append((d.get("scn") or "")[:25])
        show("IDS", {str(k)[-45:]: [len(v), v[0]] for k, v in sorted(ids.items(), key=lambda x: -len(x[1]))}, 4000)
        for u in [k for k, v in sorted(ids.items(), key=lambda x: -len(x[1])) if k][:12]:
            r = ctx.request.get(u, timeout=40000); open("/tmp/c.bin", "wb").write(r.body())
            t = re.sub(r"\s+", " ", subprocess.run(["pdftotext", "-layout", "/tmp/c.bin", "-"], capture_output=True, text=True).stdout)
            i = t.find("DSAL"); k = [x.start() for x in re.finditer(r"PASSEIO|LEVES|DOCUMENTAÇÃO O VALOR", t)][:3]
            show("PDF " + u[-20:], f"len {len(t)} DSAL: {t[i:i+1500] if i >= 0 else '-'} PASSEIO: " + " ## ".join(t[max(0, a-160):a+130] for a in k), 2600)
            pg.wait_for_timeout(800)
    except Exception as e: show("ERRO copart", str(e)[:500])
