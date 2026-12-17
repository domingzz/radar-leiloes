"""
Robô de leilões de carros
- Abre as listagens dos sites (config.yaml) num navegador headless (Playwright)
- Lê os cards de lote de forma genérica (texto + link) e também os JSONs que o site carrega
- Filtra pelos seus critérios, compara com a FIPE e gera:
    data/lotes.json      -> histórico de todos os lotes que passaram no filtro
    docs/index.html      -> painel (GitHub Pages)
    docs/lotes.csv       -> mesma base para abrir no Excel
"""
import json, re, csv, time, unicodedata, datetime as dt
from pathlib import Path

import yaml, requests
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).parent
CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
DB_PATH = ROOT / "data" / "lotes.json"
FIPE_CACHE = ROOT / "data" / "fipe_cache.json"
HOJE = dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))).strftime("%Y-%m-%d %H:%M")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.lower()).strip()


# ---------------------------------------------------------------- extração
JS_CARDS = r"""
() => {
  const out = [];
  const seen = new Set();
  const re = /(lote|lot|veiculo|veículo|item|detalhe|produto)/i;
  for (const a of document.querySelectorAll('a[href]')) {
    const href = a.href;
    if (!re.test(href) || seen.has(href)) continue;
    // sobe até achar um "card" com texto suficiente
    let el = a, txt = '';
    for (let i = 0; i < 6 && el; i++) {
      txt = (el.innerText || '').trim();
      if (txt.length > 60) break;
      el = el.parentElement;
    }
    if (txt.length < 20 || txt.length > 2500) continue;
    seen.add(href);
    const img = (el && el.querySelector('img')) ? el.querySelector('img').src : '';
    out.push({url: href, texto: txt, img});
  }
  return out;
}
"""


def harvest_json(obj, out, depth=0):
    """Procura objetos com cara de lote dentro de respostas JSON."""
    if depth > 6:
        return
    if isinstance(obj, list):
        for x in obj:
            harvest_json(x, out, depth + 1)
    elif isinstance(obj, dict):
        flat = " ".join(str(v) for v in obj.values() if isinstance(v, (str, int, float)))
        keys = " ".join(obj.keys()).lower()
        if re.search(r"(ano|year)", keys) and re.search(r"(lance|bid|valor|price|preco)", keys) and len(flat) > 15:
            url = next((str(v) for k, v in obj.items() if re.search(r"(url|link|slug)", k, re.I) and isinstance(v, str)), "")
            img = next((str(v) for k, v in obj.items() if re.search(r"(img|image|foto|thumb)", k, re.I) and isinstance(v, str)), "")
            out.append({"url": url, "texto": flat, "img": img})
        for v in obj.values():
            if isinstance(v, (dict, list)):
                harvest_json(v, out, depth + 1)


def coletar_site(page, nome, urls):
    brutos, jsons = [], []

    def on_resp(resp):
        try:
            if "json" in (resp.headers.get("content-type") or ""):
                harvest_json(resp.json(), jsons)
        except Exception:
            pass

    page.on("response", on_resp)
    for url in urls:
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(4000)
            for _ in range(CFG.get("paginas_por_site", 5)):
                brutos += page.evaluate(JS_CARDS)
                page.mouse.wheel(0, 6000)
                page.wait_for_timeout(1500)
                nxt = page.query_selector("a[rel=next], button:has-text('Próxima'), a:has-text('Próxima'), a:has-text('próxima'), li.next a")
                if nxt:
                    try:
                        nxt.click(timeout=3000)
                        page.wait_for_timeout(3000)
                    except Exception:
                        pass
            brutos += page.evaluate(JS_CARDS)
        except Exception as e:
            print(f"[{nome}] erro em {url}: {e}")
    page.remove_listener("response", on_resp)
    for x in brutos + jsons:
        x["site"] = nome
    print(f"[{nome}] {len(brutos)} cards + {len(jsons)} itens JSON")
    return brutos + jsons


# ---------------------------------------------------------------- parsing
def parse(item):
    t = norm(item["texto"])
    # tira datas (dd/mm/aaaa) pra não confundir data do leilão com ano do carro
    t_sem_datas = re.sub(r"\d{1,2}/\d{1,2}/\d{2,4}", " ", t)
    m_ano = re.search(r"\b(19[9]\d|20[0-2]\d)\s*/\s*(19[9]\d|20[0-2]\d)\b", t_sem_datas)  # 2015/2016
    if m_ano:
        ano = int(m_ano.group(2))
    else:
        m_ano = re.search(r"\bano[^0-9]{0,15}(19[9]\d|20[0-2]\d)\b", t_sem_datas)        # "Ano: 2018"
        if m_ano:
            ano = int(m_ano.group(1))
        else:
            anos = [int(a) for a in re.findall(r"\b(199\d|20[0-2]\d)\b", t_sem_datas)]
            ano = min(anos) if anos else None   # sem padrão claro: o menor costuma ser o do carro



    
    valores = []
    for m in re.finditer(r"r\$\s*([\d\.]+(?:,\d{2})?)", t):
        v = float(m.group(1).replace(".", "").replace(",", "."))
        if 500 <= v <= 500000:
            valores.append(v)
    lance = min(valores) if valores else None

    if re.search(r"media monta", t):
        cond = "media_monta"
    elif re.search(r"pequena monta", t):
        cond = "pequena_monta"
    elif re.search(r"(sem sinistro|recuperado|financiamento|retomad|frota|conservado)", t):
        cond = "sem_sinistro"
    else:
        cond = "desconhecida"

    uf = None
    m = re.search(r"\b(ac|al|ap|am|ba|ce|df|es|go|ma|mt|ms|mg|pa|pb|pr|pe|pi|rj|rn|rs|ro|rr|sc|sp|se|to)\b(?=[^a-z]|$)", t)
    if m:
        uf = m.group(1).upper()

    titulo = item["texto"].strip().split("\n")[0][:120]
    return {**item, "ano": ano, "lance": lance, "condicao": cond, "uf": uf, "titulo": titulo, "_t": t}


def passa_filtro(lote):
    t = lote["_t"]
    if any(norm(p) in t for p in CFG["excluir"]):
        return None
    if lote["condicao"] not in CFG["condicoes_aceitas"]:
        return None
    for g in CFG["grupos"]:
        mod = next((m for m in g["modelos"] if re.search(rf"\b{re.escape(norm(m))}\b", t)), None)
        if not mod:
            continue
        if lote["ano"] and not (g["ano_min"] <= lote["ano"] <= g["ano_max"]):
            continue
        if lote["lance"] and lote["lance"] > g["lance_max"]:
            continue
        return {"grupo": g["nome"], "modelo": mod}
    return None


# ---------------------------------------------------------------- FIPE
MARCAS = {"fiorino": "fiat", "argo": "fiat", "i30": "hyundai", "hb20": "hyundai", "creta": "hyundai",
          "civic": "honda", "city": "honda", "fit": "honda", "cr-v": "honda", "crv": "honda", "hr-v": "honda", "hrv": "honda",
          "onix": "chevrolet", "cruze": "chevrolet", "tracker": "chevrolet", "polo": "volkswagen", "golf": "volkswagen",
          "t-cross": "volkswagen", "focus": "ford", "yaris": "toyota", "corolla": "toyota", "kicks": "nissan",
          "renegade": "jeep", "compass": "jeep"}
FIPE = "https://parallelum.com.br/fipe/api/v1/carros"


def fipe_media(modelo, ano, cache):
    """Média FIPE das versões do modelo naquele ano (aproximação; versão exata não vem no card)."""
    key = f"{modelo}|{ano}"
    if key in cache:
        return cache[key]
    val = None
    try:
        marcas = requests.get(f"{FIPE}/marcas", timeout=20).json()
        marca = next(m for m in marcas if MARCAS.get(modelo, "~") in norm(m["nome"]))
        modelos = requests.get(f"{FIPE}/marcas/{marca['codigo']}/modelos", timeout=20).json()["modelos"]
        alvo = [m for m in modelos if norm(modelo).replace("-", "") in norm(m["nome"]).replace("-", "")][:6]
        precos = []
        for m in alvo:
            anos = requests.get(f"{FIPE}/marcas/{marca['codigo']}/modelos/{m['codigo']}/anos", timeout=20).json()
            a = next((x for x in anos if x["codigo"].startswith(str(ano))), None)
            if a:
                p = requests.get(f"{FIPE}/marcas/{marca['codigo']}/modelos/{m['codigo']}/anos/{a['codigo']}", timeout=20).json()
                precos.append(float(p["Valor"].replace("R$", "").replace(".", "").replace(",", ".").strip()))
            time.sleep(0.4)
        if precos:
            val = round(sum(precos) / len(precos))
    except Exception as e:
        print(f"FIPE falhou para {key}: {e}")
    cache[key] = val
    return val


# ---------------------------------------------------------------- main
def main():
    db = json.loads(DB_PATH.read_text(encoding="utf-8")) if DB_PATH.exists() else {}
    cache = json.loads(FIPE_CACHE.read_text(encoding="utf-8")) if FIPE_CACHE.exists() else {}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(locale="pt-BR", user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"))
        page = ctx.new_page()
        brutos = []
        for nome, urls in CFG["sites"].items():
            brutos += coletar_site(page, nome, urls)
        browser.close()
        import collections
        amostra = collections.defaultdict(list)
        for x in brutos:
            if len(amostra[x["site"]]) < 15:
                amostra[x["site"]].append({"url": x["url"], "texto": x["texto"][:300]})
        (ROOT / "docs" / "debug.json").parent.mkdir(exist_ok=True)
        (ROOT / "docs" / "debug.json").write_text(json.dumps(amostra, ensure_ascii=False, indent=1), encoding="utf-8")

    vistos_agora = set()
    for item in brutos:
        lote = parse(item)
        ok = passa_filtro(lote)
        if not ok:
            continue
        chave = lote["url"] or f"{lote['site']}|{lote['titulo']}"
        vistos_agora.add(chave)
        reg = db.get(chave, {"primeira_vez": HOJE, "historico_lance": []})
        reg.update({k: lote[k] for k in ("site", "url", "titulo", "ano", "lance", "condicao", "uf", "img")})
        reg.update(ok)
        reg["texto"] = lote["texto"][:600]
        reg["ultima_vez"] = HOJE
        if lote["lance"] and (not reg["historico_lance"] or reg["historico_lance"][-1][1] != lote["lance"]):
            reg["historico_lance"].append([HOJE, lote["lance"]])
        if CFG.get("usar_fipe") and lote["ano"] and "fipe" not in reg:
            reg["fipe"] = fipe_media(ok["modelo"], lote["ano"], cache)
        if reg.get("fipe") and lote["lance"]:
            reg["pct_fipe"] = round(100 * lote["lance"] / reg["fipe"])
        db[chave] = reg

    for k, r in db.items():
        r["ativo"] = k in vistos_agora

    DB_PATH.parent.mkdir(exist_ok=True)
    DB_PATH.write_text(json.dumps(db, ensure_ascii=False, indent=1), encoding="utf-8")
    FIPE_CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    gerar_saidas(db)
    print(f"{len(vistos_agora)} lotes passaram no filtro nesta rodada; {len(db)} no histórico.")


def gerar_saidas(db):
    docs = ROOT / "docs"
    docs.mkdir(exist_ok=True)
    linhas = sorted(db.values(), key=lambda r: (not r.get("ativo"), r.get("pct_fipe") or 999))
    cols = ["ativo", "grupo", "site", "titulo", "ano", "condicao", "lance", "fipe", "pct_fipe", "uf", "primeira_vez", "ultima_vez", "url"]
    with open(docs / "lotes.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", delimiter=";")
        w.writeheader()
        w.writerows(linhas)
    tpl = (ROOT / "painel_template.html").read_text(encoding="utf-8")
    html = tpl.replace("/*__DADOS__*/[]", json.dumps(linhas, ensure_ascii=False)).replace("__ATUALIZADO__", HOJE)
    (docs / "index.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    main()
