import re, json, time
from playwright.sync_api import sync_playwright
import robo
def show(t, x, n=3000): print(f"@@ {t}: " + re.sub(r"\s+", " ", x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))[:n])
B = "https://www.palaciodosleiloes.com.br/site/auditorio_virtual/"
CARDS = """() => [...document.querySelectorAll('article.cartao-lote-galeria')].map(a => [a.dataset.codigoLote, a.dataset.numeroLote, a.dataset.sequenciaLote, a.dataset.horarioEncerramento, a.dataset.lanceAtual, a.querySelector('.ano-veiculo-galeria')?.innerText, a.querySelector('.hora-prevista')?.value, a.querySelector('.descricao-lote-galeria')?.innerText, a.querySelector('.local-lote-galeria')?.innerText])"""
DET = """() => ({lote: document.querySelector('.selo-lote')?.innerText, seq: document.querySelector('.resumo-lote')?.innerText, linhas: [...document.querySelectorAll('.linha-descricao-detalhada')].map(e=>e.textContent.trim()), itens: [...document.querySelectorAll('.lista-informacoes-vistoria span')].map(e=>e.textContent.trim()), grade: [...document.querySelectorAll('.grade-detalhes .item-detalhe')].map(e=>e.textContent.replace(/\\s+/g,' ').trim()), fotos: new Set([...document.querySelectorAll('[data-url-foto]')].map(b=>b.dataset.urlFoto)).size, est: document.querySelector('.estatisticas-lote-selecionado')?.innerText})"""
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(locale="pt-BR", user_agent=robo.UA, viewport={"width": 1400, "height": 1000})
    q = ctx.new_page(); nreq = [0]; st = []
    q.on("response", lambda r: (nreq.__setitem__(0, nreq[0] + 1), st.append((r.status, r.url[-60:])) if r.status >= 400 else None))
    for alvo in ("9034_710", "9033_"):
        try:
            if alvo == "9033_":
                db = json.load(open(robo.DB_PATH)); alvo = next((r["url"].split("lote=")[1] for r in db.values() if r["site"] == "palacio" and "9033_" in r["url"]), "9025_376")
            q.goto(B + "index.php?lote=" + alvo, wait_until="domcontentloaded", timeout=60000); q.wait_for_timeout(9000)
            c = q.evaluate(CARDS); show(f"{alvo} CARDS {len(c)} req {nreq[0]}", c[:6], 1500)
            show("RESUMO", q.evaluate("() => document.querySelector('.dados-resumo-galeria')?.outerHTML || ''"), 500)
            show("PAGIN", q.evaluate("""() => [...document.querySelectorAll('[class*=pagina], [class*=carregar], [id*=pagina], [class*=sentinela]')].map(e => e.outerHTML.slice(0,220)).slice(0,10)"""), 2200)
            show("DET", q.evaluate(DET), 1800)
            for i in range(5):
                n0, t0 = nreq[0], time.time(); antes = q.evaluate(DET)["lote"]
                q.click(".botao-navegacao-lote-proximo", timeout=8000)
                q.wait_for_function("a => { const s = document.querySelector('.selo-lote'); return s && s.innerText !== a }", arg=antes, timeout=12000); q.wait_for_timeout(2500)
                show(f"PROX {i} {round(time.time()-t0,1)}s req {nreq[0]-n0}", q.evaluate(DET), 1500)
            q.evaluate("() => { const l=[...document.querySelectorAll('article.cartao-lote-galeria')].pop(); l && l.scrollIntoView() }"); q.wait_for_timeout(5000)
            c = q.evaluate(CARDS); show(f"DEPOIS DE ROLAR {len(c)}", c[-2:], 600)
        except Exception as e: show("ERRO " + alvo, str(e)[:400])
    show("4xx", st[:10])
