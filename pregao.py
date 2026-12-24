"""Acompanha o pregão do Palácio dos Leilões.

O Palácio fecha um lote por minuto e o valor some da página assim que o lote encerra. Então, em dia de leilão,
este script deixa a página pública do auditório aberta (uma aba por leilão, como qualquer visitante, sem login)
e anota o último lance e o horário de encerramento de cada lote. O robo.py lê data/pregao_palacio.json depois.

  python pregao.py --precisa   -> sai com 0 se há pregão do Palácio hoje ainda sem valor final
  python pregao.py             -> acompanha até acabar (ou até o limite de tempo)
"""
import datetime as dt
import json
import pathlib
import re
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

ARQ = pathlib.Path("data/pregao_palacio.json")
SP = ZoneInfo("America/Sao_Paulo")
LIMITE_H = 5.2            # o GitHub encerra qualquer tarefa com 6 h
LER_A_CADA = 15           # segundos entre leituras da tela já aberta (não faz pedido novo ao site)
SALVAR_A_CADA = 600
ESPERA_MAX_MIN = 50       # se o próximo encerramento está mais longe que isso, sai e a próxima rodada do robô tenta de novo
AUDITORIO = "https://www.palaciodosleiloes.com.br/site/auditorio_virtual/index.php?lote="

JS = r"""
() => ({servidor: document.querySelector('.dados-resumo-galeria')?.getAttribute('data-horario-servidor') || '',
  pagina: +(document.querySelector('nav.paginacao-auditorio')?.dataset.paginaAtual || 1), paginas: +(document.querySelector('nav.paginacao-auditorio')?.dataset.totalPaginas || 1),
  disponiveis: +(document.querySelector('.dados-resumo-galeria')?.getAttribute('data-total-disponiveis') || -1),
  lotes: [...document.querySelectorAll('article.cartao-lote-galeria[data-codigo-lote]')].map(a => ({
    id: a.getAttribute('data-codigo-lote'), n: a.getAttribute('data-numero-lote'), seq: +a.getAttribute('data-sequencia-lote'),
    fim: a.getAttribute('data-horario-encerramento') || '', prazo: a.getAttribute('data-prazo-ativo') === '1',
    atributo: +(a.getAttribute('data-lance-atual') || 0), rotulo: (a.querySelector('.resumo-lance-lote > span')?.textContent || '').trim(),
    tela: (a.querySelector('.linha-valor-lance-galeria strong')?.textContent || '').trim(),
    com_lance: !!(a.getAttribute('data-usuario-lance') || '').trim()}))})
"""


def agora():
    return dt.datetime.now(SP)


def leiloes_de_hoje():
    """Um lote qualquer de cada leilão do Palácio de hoje que ainda tem lote sem resultado."""
    db = json.loads(pathlib.Path("data/lotes.json").read_text(encoding="utf-8"))
    feito = ler().get("lotes", {})
    alvo = {}
    for r in db.values():
        if r["site"] != "palacio" or r.get("martelo") or (r.get("data_leilao") or "")[:10] != agora().strftime("%Y-%m-%d"):
            continue
        m = re.search(r"lote=(\d+)_(\d+)", r["url"])
        if m and not feito.get(r["id"], {}).get("final"):
            alvo.setdefault(m[1], m[2])
    return alvo


def ler():
    try:
        return json.loads(ARQ.read_text(encoding="utf-8"))
    except Exception:
        return {"lotes": {}}


def salvar(d):
    corte = (agora() - dt.timedelta(days=6)).isoformat()
    d["lotes"] = {k: v for k, v in d["lotes"].items() if v.get("fim", "9") > corte or not v.get("fim")}
    ARQ.write_text(json.dumps(d, ensure_ascii=False, indent=0), encoding="utf-8")
    if "--local" in sys.argv:
        return
    git = lambda *a: subprocess.run(["git", *a], capture_output=True, text=True)
    git("add", str(ARQ))
    if git("diff", "--cached", "--quiet").returncode:
        git("commit", "-m", "Pregão do Palácio " + agora().strftime("%H:%M"))
        for _ in range(4):
            git("pull", "--rebase", "-q")
            if git("push", "-q").returncode == 0:
                return
            time.sleep(6)
        print("[pregao] não consegui salvar agora, tento de novo depois")


def reais(txt):
    """"R$ 35.500,00" -> 35500. Os centavos não podem virar milhares."""
    m = re.search(r"(\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2})?(?!\d)", txt or "")
    return int(m[1].replace(".", "")) if m else 0


def anota(d, lei, x):
    """Guarda o que a tela mostra. Devolve os segundos que faltam para o próximo encerramento."""
    faltam = []
    na_tela = set()
    for l in x["lotes"]:
        na_tela.add(l["id"])
        v = d["lotes"].setdefault(l["id"], {"leilao": lei, "n": l["n"]})
        com = l["com_lance"] or bool(re.search(r"lance atual|ltimo lance", l["rotulo"], re.I))
        valor = max(l["atributo"], reais(l["tela"])) if com else 0
        v.update(pag=x.get("pagina", 1), valor=max(valor, v.get("valor") or 0), visto=agora().isoformat(timespec="seconds"))
        if l["prazo"] and l["fim"]:
            if l["fim"] != v.get("fim"):      # lance no fim estica o prazo: volta a ser lote em disputa
                v.pop("final", None)
            v["fim"] = l["fim"]
            f = (dt.datetime.fromisoformat(l["fim"]) - agora()).total_seconds()
            if f < -20:      # fechado, mas ainda na galeria: o lance que ela mostra é o último
                v["final"], v["folga_s"] = True, 0
            if f > -60:      # alguns ficam na tela com o horário vencido: não contam como próximo
                faltam.append(f)
    for i, v in d["lotes"].items():
        # sumiu da tela depois da hora de fechar, e foi visto até o finalzinho: o último lance é o valor de fechamento
        if v["leilao"] == lei and i not in na_tela and not v.get("final") and v.get("fim") and x["lotes"] \
                and v.get("pag", 1) - x.get("pagina", 1) in (0, 1):      # só vale se a página dele é a que está aberta
            fim, visto = dt.datetime.fromisoformat(v["fim"]), dt.datetime.fromisoformat(v["visto"])
            if agora() > fim + dt.timedelta(seconds=20):
                v["final"] = True
                v["folga_s"] = max(0, int((fim - visto).total_seconds()))
    return min(faltam) if faltam else None


def vira(pg, destino):
    """Vai para uma página de cartões clicando nas setas, como um visitante."""
    for _ in range(16):
        x = pg.evaluate(JS)
        if x["pagina"] == destino or not 1 <= destino <= x["paginas"]:
            break
        f = pg.locator(".botao-fechar-lote-selecionado:visible")
        if f.count():
            f.first.click(timeout=4000)
            pg.wait_for_timeout(400)
        nome = "Próxima página" if destino > x["pagina"] else "Página anterior"
        pg.click(f"nav.paginacao-auditorio:not(.paginacao-historico-compacta) button[aria-label='{nome}']", timeout=6000)
        pg.wait_for_function("p => +(document.querySelector('nav.paginacao-auditorio')?.dataset.paginaAtual || 1) !== p", arg=x["pagina"], timeout=9000)
        pg.wait_for_timeout(1200)
    return pg.evaluate(JS)


def acha_proximo(d, lei, a, x):
    """O próximo lote a fechar tem de estar na tela. Se está em outra página, vai até ela; de tempos em tempos relê todas."""
    t = agora()
    na_tela = {l["id"] for l in x["lotes"]}
    perto = sorted((dt.datetime.fromisoformat(v["fim"]), i, v) for i, v in d["lotes"].items() if v["leilao"] == lei and not v.get("final") and v.get("fim")
                   and -15 < (dt.datetime.fromisoformat(v["fim"]) - t).total_seconds() < 45)
    fora = [(i, v) for _, i, v in perto if i not in na_tela and a["busca"].get(i, 0) < 2]
    if perto and perto[0][1] in na_tela:
        return x
    if fora:
        i, v = fora[0]
        a["busca"][i] = a["busca"].get(i, 0) + 1
        return vira(a["pg"], max(1, v.get("pag", 1) - (a["busca"][i] - 1)))
    if x["paginas"] > 1 and time.time() - a["varreu"] > 300 and not perto:
        a["varreu"] = time.time()
        a["busca"] = {}
        for n in range(1, x["paginas"] + 1):
            x = vira(a["pg"], n)
            anota(d, lei, x)
        prox = min((v for v in d["lotes"].values() if v["leilao"] == lei and not v.get("final") and v.get("fim", "") > t.isoformat()), key=lambda v: v["fim"], default=None)
        if prox:
            x = vira(a["pg"], prox.get("pag", 1))
    return x


def main():
    alvo = leiloes_de_hoje()
    if "--precisa" in sys.argv:
        sys.exit(0 if alvo and agora().hour >= 7 else 1)
    if not alvo:
        return print("[pregao] nada para acompanhar")
    from playwright.sync_api import sync_playwright
    import robo
    d, ini, salvo = ler(), time.time(), time.time()
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(locale="pt-BR", user_agent=robo.UA, viewport={"width": 1400, "height": 1000})
        abas = {}
        for lei, n in list(alvo.items())[:4]:
            pg = ctx.new_page()
            r = pg.goto(f"{AUDITORIO}{lei}_{n}", wait_until="domcontentloaded", timeout=60000)
            if r and r.status >= 400:
                print(f"[pregao] {lei}: o site respondeu {r.status}, não insisto")
                pg.close()
                continue
            abas[lei] = {"pg": pg, "vazio": 0, "sem": 0, "varreu": 0, "busca": {}}
            pg.wait_for_timeout(9000)
        while abas and time.time() - ini < LIMITE_H * 3600:
            for lei in list(abas):
                a = abas[lei]
                try:
                    x = acha_proximo(d, lei, a, a["pg"].evaluate(JS))
                except Exception as e:
                    x = {"servidor": "", "pagina": 1, "paginas": 1, "disponiveis": -1, "lotes": []}
                    print(f"[pregao] {lei}: {str(e)[:120]}")
                falta = anota(d, lei, x)
                a["falta"] = falta
                if not a.get("dito"):
                    a["dito"] = True
                    print(f"[pregao] {lei}: {len(x['lotes'])} lotes na tela, {x['disponiveis']} disponíveis, próximo encerramento em "
                          f"{'?' if falta is None else round(falta / 60)} min")
                a["vazio"] = a["vazio"] + 1 if not x["lotes"] else 0
                fut = [(dt.datetime.fromisoformat(v["fim"]) - agora()).total_seconds() for v in d["lotes"].values() if v["leilao"] == lei and not v.get("final") and v.get("fim")]
                fut = [f for f in fut if f > -60]
                a["sem"] = a["sem"] + 1 if not fut else 0
                a["falta"] = min(fut) if fut else None
                longe = x["lotes"] and (a["sem"] >= 12 or (fut and min(fut) > ESPERA_MAX_MIN * 60))
                if a["sem"] == 6:      # nenhum horário à frente: confere numa página nova antes de desistir
                    a["pg"].reload(wait_until="domcontentloaded", timeout=60000)
                    a["pg"].wait_for_timeout(8000)
                    a["varreu"] = 0
                if longe or a["vazio"] >= 8:
                    if a["vazio"] >= 8:      # acabou: os últimos lotes não têm quem os suceda na tela
                        for v in d["lotes"].values():
                            if v["leilao"] == lei and v.get("fim") and not v.get("final") and dt.datetime.fromisoformat(v["fim"]) < agora():
                                v["final"] = True
                                v["folga_s"] = max(0, int((dt.datetime.fromisoformat(v["fim"]) - dt.datetime.fromisoformat(v["visto"])).total_seconds()))
                    fs = [v for v in d["lotes"].values() if v["leilao"] == lei]
                    print(f"[pregao] {lei}: encerro o acompanhamento, {sum(bool(v.get('final')) for v in fs)} com valor final de {len(fs)} vistos")
                    a["pg"].close()
                    del abas[lei]
            if time.time() - salvo > SALVAR_A_CADA:
                salvar(d)
                salvo = time.time()
                print(f"[pregao] {agora():%H:%M} {sum(bool(v.get('final')) for v in d['lotes'].values())} lotes com valor final")
            if abas:      # perto do fechamento de um lote, olha a tela de 2 em 2 segundos
                fs = [a["falta"] for a in abas.values() if a.get("falta") is not None]
                prox = min(fs) if fs else 999
                time.sleep(2 if prox < 20 else min(LER_A_CADA, max(2, prox - 15)))
        b.close()
    salvar(d)


if __name__ == "__main__":
    main()
