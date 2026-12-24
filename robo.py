"""
Radar de Leilões — coletor
Lê Sodré Santoro, Freitas e Copart usando os dados estruturados de cada site
(as mesmas chamadas que as páginas fazem), filtra por faixa de valor/condição e gera:
  data/lotes.json   -> base completa (histórico, chave = site + id do lote)
  docs/lotes.json   -> dados do painel
  docs/lotes.csv    -> para Excel / Power Query
  docs/index.html   -> painel
"""
import json, re, time, csv, unicodedata, traceback, urllib.parse
import datetime as dt
from pathlib import Path

import yaml
from playwright.sync_api import sync_playwright

from custos import estimar
from fipe import Fipe
from vendidos import Vendidos
import fechados
from nomes import chave_modelo, tipo_modelo
from telegram_bot import Bot

ROOT = Path(__file__).parent
CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
DB_PATH = ROOT / "data" / "lotes.json"
BRT = dt.timezone(dt.timedelta(hours=-3))
AGORA = dt.datetime.now(BRT).replace(tzinfo=None)
HOJE = AGORA.strftime("%Y-%m-%d %H:%M")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
MAXP = CFG.get("max_paginas", 15)

PESADOS = re.compile(r"\b(caminh|onibus|micro-onibus|trator|reboque|semi-?reboque|implemento|empilhadeira|retroescavadeira|"
                     r"motocicleta|motoneta|ciclomotor|quadriciclo|moto|scooter|lancha|jet ?ski|maquina)", re.I)
MOTOS_MODELOS = re.compile(r"\b(cg ?\d+|biz|titan|fan ?\d*|pop ?\d+|nxr|bros|factor|fazer|xre|cb ?\d+|cbr|lander|crosser|"
                           r"neo ?\d+|nmax|pcx|elite ?125|burgman|yes ?125|intruder|dafra|shineray|ybr|xtz|tenere|crf|"
                           r"ninja|z ?\d{3}|mt[- ]?0\d|r[13]|duke|g ?310|f ?800|s ?1000|hornet|twister|tornado|bull)\b", re.I)


def norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.lower()).strip()


def num(v):
    try:
        if v in (None, ""):
            return None
        if isinstance(v, (int, float)):
            return float(v)
        s = str(v).replace("R$", "").replace("BRL", "").strip()
        if "," in s:
            s = s.replace(".", "").replace(",", ".")
        return float(s)
    except Exception:
        return None


def parse_dt(s):
    if not s:
        return None
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y"):
        try:
            return dt.datetime.strptime(str(s).strip()[:19], f).strftime("%Y-%m-%d %H:%M")
        except Exception:
            pass
    return None


def condicao_padrao(txt):
    t = norm(txt)
    if "grande monta" in t or "irrecuper" in t or "sucata" in t:
        return "grande_monta"
    if "media monta" in t:
        return "media_monta"
    if "pequena monta" in t:
        return "pequena_monta"
    if "sem sinistro" in t or "financ" in t or "recuperado" in t or "retomad" in t:
        return "sem_sinistro"
    if "sinistro" in t or "batid" in t or "colisao" in t:
        return "sinistro"
    return "a_classificar"


def cidade_uf(txt):
    """'AV. JUSCELINO KUBITSCHEK, 1360 - STA BÁRBARA DOESTE / SP' -> 'Sta Bárbara Doeste/SP'."""
    t = re.sub(r"\s+", " ", txt or "").strip()
    m = re.search(r"(?:^|-|,)\s*([^,\-/]+?)\s*/\s*([A-Za-z]{2})\s*$", t)
    return f"{m.group(1).strip().title()}/{m.group(2).upper()}" if m else t.title()


def conserta_acento(s):
    try:
        return s.encode("latin-1").decode("utf-8")
    except Exception:
        return s


def lote_base(**kw):
    base = dict(site="", id="", url="", titulo="", marca="", modelo="", versao="", ano_fab=None, ano_mod=None,
                km=None, cor="", combustivel="", condicao="a_classificar", condicao_txt="", dano="", tipo_perda="",
                lance=None, lance_tipo="", lance_inicial=None, valor_ref=None, status="", status_txt="",
                data_leilao=None, local="", uf="", leilao="", comitente="", fotos=[], descricao="", taxas="")
    base.update(kw)
    fix = {"Bmw": "BMW", "Byd": "BYD", "Gm": "Chevrolet", "Vw": "Volkswagen", "Jac": "JAC", "Kia Motors": "Kia", "Gwm": "GWM", "Ram": "RAM"}
    if base["marca"] in fix:
        novo = fix[base["marca"]]
        base["titulo"] = re.sub(rf"^{re.escape(base['marca'])}\b", novo, base["titulo"])
        base["marca"] = novo
    m = re.search(r"\b([A-Z]{2})\s*$", (base["local"] or "").upper().strip())
    if m and not base["uf"]:
        base["uf"] = m.group(1)
    return base


JS_FETCH = r"""
async ([url, opts, tipo]) => {
  const ac = new AbortController(); const t = setTimeout(() => ac.abort(), 40000);
  try {
    const r = await fetch(url, {credentials: 'include', ...opts, signal: ac.signal});
    const buf = await r.arrayBuffer();
    let txt = new TextDecoder('utf-8').decode(buf);
    if (txt.includes('\ufffd')) txt = new TextDecoder('windows-1252').decode(buf);   // site em latin-1 (Palácio)
    return {status: r.status, txt};
  } catch (e) { return {status: 0, txt: String(e)}; } finally { clearTimeout(t); }
}
"""
JS_FETCH_MUITOS = r"""
async ([urls, conc, cred]) => {
  const out = {}; let i = 0;
  async function worker() {
    while (i < urls.length) {
      const u = urls[i++];
      const ac = new AbortController(); const t = setTimeout(() => ac.abort(), 25000);
      try { const r = await fetch(u, {credentials: cred || 'include', signal: ac.signal}); out[u] = await r.text(); }
      catch (e) { out[u] = ''; } finally { clearTimeout(t); }
    }
  }
  await Promise.all(Array.from({length: conc}, worker));
  return out;
}
"""


def fetch_json(page, url, opts, onde):
    r = page.evaluate(JS_FETCH, [url, opts, "json"])
    try:
        return json.loads(r["txt"])
    except Exception:
        raise RuntimeError(f"{onde}: resposta não-JSON (HTTP {r['status']}): {r['txt'][:200]!r}")


def hdr_util(h):
    return {k: v for k, v in (h or {}).items()
            if k.lower() in ("content-type", "accept", "x-requested-with", "x-xsrf-token", "authorization") }


# =================================================================== SODRÉ SANTORO
ESPERAS_H = [0.4, 1, 2, 4, 8, 12, 24]   # espera crescente entre tentativas de ler o resultado de um lote


COPART_HORAS_FINAL = 5    # horas depois do início para confiar num resultado que a Copart não classifica


def limpa_martelos(db, vend):
    """Desfaz 'martelos' da Copart lidos com o pregão em andamento (eram pré-lances)."""
    ruins = set()
    for r in db.values():
        if r["site"] == "freitas" and "repasse" in ((r.get("martelo") or {}).get("lss") or ""):     # ainda será oferecido de novo
            for k in ("martelo", "_martelo_tentativas", "_martelo_prox"):
                r.pop(k, None)
        m = r.get("martelo") or {}
        d = r.get("data_leilao") or ""
        if r["site"] != "copart" or m.get("lss") not in ("", "UNKNOWN") or not d or not m.get("visto") or m["visto"] < d:
            continue
        lido = dt.datetime.strptime(m["visto"][:16], "%Y-%m-%d %H:%M") - dt.datetime.strptime(d[:16], "%Y-%m-%d %H:%M")
        if lido < dt.timedelta(hours=2, minutes=30):
            for k in ("martelo", "_martelo_tentativas", "_martelo_prox"):
                r.pop(k, None)
            r["lance_tipo"], r["status"], r["status_txt"] = "Pré-lance", "aguardando", "Em leilão, aguardando resultado"
            ruins.add((r["site"], str(r["id"]), d[:10]))
    if ruins:
        n = len(vend.lista)
        vend.lista[:] = [v for v in vend.lista if (v["site"], str(v["id"]), (v.get("data") or "")[:10]) not in ruins]
        print(f"[copart] desfeitos {len(ruins)} martelos lidos cedo demais, {n - len(vend.lista)} tirados do histórico")


def pode_tentar(r):
    return r.get("_martelo_tentativas", 0) <= len(ESPERAS_H) and (r.get("_martelo_prox") or "") <= HOJE


def anota_tentativa(r):
    n = r.get("_martelo_tentativas", 0)
    r["_martelo_tentativas"] = n + 1
    r["_martelo_prox"] = (AGORA + dt.timedelta(hours=ESPERAS_H[min(n, len(ESPERAS_H) - 1)])).strftime("%Y-%m-%d %H:%M")


ESTADO_PATH = Path(__file__).parent / "data" / "estado.json"


def na_hora(site):
    """Alguns sites pedem ritmo menor que o do robô: respeita o intervalo mínimo entre leituras."""
    horas = CFG.get("intervalo_minimo_horas", {}).get(site, 0)
    if not horas:
        return True
    est = json.loads(ESTADO_PATH.read_text()) if ESTADO_PATH.exists() else {}
    if (est.get(site) or "") > (AGORA - dt.timedelta(hours=horas)).strftime("%Y-%m-%d %H:%M"):
        print(f"[{site}] lido às {est[site][11:]}, próxima leitura após {horas}h de intervalo")
        return False
    est[site] = HOJE
    ESTADO_PATH.write_text(json.dumps(est))
    return True


def coletar_sodre(ctx, db):
    page = ctx.new_page()
    cap = {}

    def on_req(r):
        if "/api/search-lots" in r.url and r.method == "POST" and '"size":0' not in (r.post_data or ""):
            cap["body"], cap["headers"] = r.post_data, r.headers
    page.on("request", on_req)
    page.goto("https://www.sodresantoro.com.br/veiculos/lotes", wait_until="domcontentloaded", timeout=60000)
    for _ in range(20):
        if "body" in cap:
            break
        page.wait_for_timeout(1000)
    if "body" not in cap:
        raise RuntimeError("não capturei a busca da Sodré")
    body = json.loads(cap["body"])
    body.pop("aggs", None)
    hdr = hdr_util(cap["headers"])
    hdr.setdefault("content-type", "application/json")
    out, size = [], 100
    for p in range(MAXP):
        body["from"], body["size"] = p * size, size
        j = fetch_json(page, "/api/search-lots", {"method": "POST", "headers": hdr, "body": json.dumps(body)}, "sodre")
        res = j.get("results", [])
        out += res
        if len(res) < size:
            break
    # depois do pregão: resultado oficial de cada lote (vendido / condicional / não vendido e o lance vencedor),
    # na mesma consulta pública que a página "lotes encerrados" usa
    corte = (AGORA - dt.timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M")
    pos = [r for r in db.values() if r["site"] == "sodre_santoro" and not r.get("martelo") and r.get("data_leilao")
           and r["data_leilao"] < corte and pode_tentar(r)][:CFG.get("sodre_resultados_por_rodada", 500)]
    def leilao_de(r):
        m = re.search(r"/leilao/(\d+)/", r.get("url") or "")
        return m.group(1) if m else ""
    urls = {f"https://prd-api.sodresantoro.com.br/api/v1/lots-finished/{r['id']}?auctionId={leilao_de(r)}": r for r in pos if leilao_de(r)}
    resp = page.evaluate(JS_FETCH_MUITOS, [list(urls), 3, "omit"]) if urls else {}
    page.close()
    nm = nr = 0
    for u, r in urls.items():
        anota_tentativa(r)
        try:
            d = json.loads(resp.get(u) or "{}").get("data") or {}
        except Exception:
            continue
        stt = norm(d.get("lot_status"))
        if not stt:
            continue
        nr += 1
        lance = num(d.get("bid_actual"))
        lances = d.get("lot_bids") or []
        hora = (lances[0].get("date") or "")[:16] if lances else ""
        sit = {"vendido": "Vendido", "condicional": "Condicional (depende do comitente)", "nao vendido": "Não vendido"}.get(stt, stt.capitalize())
        r["status"] = "encerrado"
        r["url"] = f"https://www.sodresantoro.com.br/leilao/{leilao_de(r)}/lotes-encerrados/{r['id']}"
        if lance and ("vendid" in stt and "nao" not in stt or "condicional" in stt):
            r["martelo"] = {"valor": lance, "situacao": sit, "lss": stt, "visto": HOJE, "hora": hora, "lances": len(lances)}
            r["lance"], r["lance_tipo"] = lance, "Martelo"
            r["status_txt"] = f"{sit} por {lance:,.0f}".replace(",", ".") + (f" às {hora[11:16]} de {hora[8:10]}/{hora[5:7]}" if hora else "")
            COPART_MARTELOS.append(r)
            nm += 1
        else:
            r["martelo"] = {"valor": None, "situacao": sit, "lss": stt, "visto": HOJE}
            r["status_txt"] = sit + (f", maior lance {lance:,.0f}".replace(",", ".") if lance else ", sem lance")
    print(f"[sodre_santoro] {len(out)} lotes brutos · resultados lidos: {nr}/{len(urls)} encerrados, {nm} vendidos ou condicionais com valor")
    return sodre_lotes(out)


SODRE_VENDIDOS = []
PARCIAIS = set()   # sites lidos só em parte nesta rodada: não encerrar lotes futuros que não apareceram
COPART_MARTELOS = []   # lotes (Copart e Sodré) cujo resultado oficial foi lido nesta rodada


def sodre_lotes(out):
    lotes = []
    for x in out:
        cat = norm(x.get("lot_category"))
        if any(k in cat for k in ("moto", "caminh", "implement", "onibus", "maquin")):
            continue
        pics = [p for p in (x.get("lot_pictures") or []) if isinstance(p, str) and p.startswith("http") and p.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]
        st_a, st_l = norm(x.get("auction_status")), norm(x.get("lot_status"))
        if st_a == "encerrado" or st_l in ("vendido", "encerrado", "retirado", "cancelado", "nao vendido"):
            status = "encerrado"
        elif st_a == "online":
            status = "ao_vivo"
        elif st_a == "aberto":
            status = "aberto"
        else:
            status = "aguardando"
        lance = num(x.get("bid_actual")) if x.get("bid_has_bid") else None
        marca, modelo = (x.get("lot_brand") or "").title(), (x.get("lot_model") or "").upper()
        desc = re.sub(r"\s+", " ", x.get("lot_description") or "").strip()
        lotes.append(lote_base(
            site="sodre_santoro", id=str(x.get("lot_id")),
            url=f"https://leilao.sodresantoro.com.br/leilao/{x.get('auction_id')}/lote/{x.get('lot_id')}/",
            titulo=f"{marca} {modelo}".strip(), marca=marca, modelo=modelo,
            ano_fab=x.get("lot_year_manufacture") or None, ano_mod=x.get("lot_year_model") or None,
            km=x.get("lot_km") or None, cor=(x.get("lot_color") or "").title(), combustivel=(x.get("lot_fuel") or "").title(),
            condicao=condicao_padrao(x.get("lot_sinister")), condicao_txt=(x.get("lot_sinister") or "").title(),
            lance=lance, lance_tipo="Lance atual" if lance else "Sem lance",
            lance_inicial=num(x.get("bid_initial")) or None,
            status=status, status_txt=f"{(x.get('auction_status') or '').title()} · {(x.get('lot_status') or '').title()}",
            data_leilao=parse_dt(x.get("lot_date_end") or x.get("auction_date_init")),
            local=re.sub(r"/(\w\w)$", lambda m: "/" + m.group(1).upper(), (x.get("lot_location") or "").title()), leilao=x.get("auction_name") or "",
            comitente=(x.get("client_name") or "").title(), fotos=pics[:20], descricao=desc[:1500],
            taxas=conserta_acento(x.get("lot_rate_information") or "")[:300], cambio=(x.get("lot_transmission") or "").title(),
        ))
    return lotes


# =================================================================== FREITAS
JS_FREITAS = r"""
() => [...document.querySelectorAll('.cardlote')].map(c => {
  const q = s => (c.querySelector(s)?.innerText || '').trim();
  const a = c.querySelector('a[href*="LoteDetalhes"]');
  return {lote: q('.cardLote-lote'), data: q('.cardLote-data'), desc: q('.cardLote-descVeic'),
          vlr: q('.cardLote-vlr'), tipo: q('.cardLote-lance'), det: q('.cardLote-details'),
          status: q('.cardLote-btn'), img: c.querySelector('img.cardLote-img')?.src || '',
          href: a ? a.href : ''};
})
"""
JS_FREITAS_DET = r"""
(html) => {
  const doc = new DOMParser().parseFromString(html, 'text/html');
  const t = (doc.body ? doc.body.textContent : '').replace(/[ \t]+/g, ' ').replace(/\n\s*/g, '\n');
  const g = re => { const m = t.match(re); return m ? m[1].trim() : ''; };
  const fotos = [...new Set([...doc.querySelectorAll('img, a')].map(i => i.getAttribute('src') || i.getAttribute('href') || '').filter(s => /\/FOTOS\/.*\.(jpe?g|png)/i.test(s)))];
  return {local: g(/Local do leil[aã]o:\s*([^\n]+)/i), patio: g(/P[aá]tio:\s*([^\n]+)/i),
          completa: g(/Descri[cç][aã]o completa:\s*([^\n]+)/i), obs: g(/participar do leil[aã]o:\s*([\s\S]{0,900})/i),
          info: g(/Informa[cç][oõ]es importantes:\s*([\s\S]{0,1200}?)Abertura p\/ lances/i), retirada: g(/Visita[cç][aã]o\/Retirada:\s*([^\n]+)/i),
          inicial: g(/R\$\s*([\d\.,]+)\s*\n?\s*Lance Inicial/i), fotos};
}
"""


def freitas_resultados(page, db, abertos):
    """Lote que já passou pelo pregão: situação (VENDIDO/CONDICIONAL...) e maior lance, nas consultas que a página pública do lote usa."""
    agora = AGORA.strftime("%Y-%m-%d %H:%M")
    pos = [r for r in db.values() if r["site"] == "freitas" and not r.get("martelo") and r.get("data_leilao") and r["data_leilao"] < agora
           and r["id"] not in abertos and pode_tentar(r)]
    pos.sort(key=lambda r: r.get("_martelo_tentativas", 0))
    pos = pos[:CFG.get("freitas_resultados_por_rodada", 120)]
    base = "https://www.freitasleiloeiro.com.br/Leiloes/"
    par = lambda r: "leilaoId={}&loteNumero={}".format(*r["id"].split("-"))
    u_st = {r["id"]: f"{base}RetornarLoteStatus?{par(r)}" for r in pos}
    u_mx = {r["id"]: f"{base}RetornarMaiorLanceLote?{par(r)}&modeloRecebePropostas=False" for r in pos}
    r_st = page.evaluate(JS_FETCH_MUITOS, [list(u_st.values()), 2]) if pos else {}
    sits = {}
    for r in pos:
        try:
            sits[r["id"]] = json.loads(r_st.get(u_st[r["id"]]) or "{}")["message"]["nome"]
        except Exception:
            pass
    final = lambda st: re.search(r"vendid|condicional|baixa oferta|sem licitante|sem lance|retirad|cancelad|encerrad", st)
    r_mx = page.evaluate(JS_FETCH_MUITOS, [[u_mx[i] for i, n in sits.items() if final(norm(n))], 2]) if sits else {}
    nm, cont = 0, {}
    for r in pos:
        st = norm(sits.get(r["id"]))
        cont[st or "?"] = cont.get(st or "?", 0) + 1
        if st and not final(st):
            r["_martelo_prox"] = (AGORA + dt.timedelta(minutes=20)).strftime("%Y-%m-%d %H:%M")   # ainda não foi a pregão: não gasta tentativa
            continue
        anota_tentativa(r)
        if not st:
            continue
        h = r_mx.get(u_mx[r["id"]]) or ""
        mv, mq = re.search(r'hdMaiorLance"\s+value="([\d\.]+)', h), re.search(r"(\d\d/\d\d/\d{4} \d\d:\d\d(?::\d\d)?)", h)
        d = {"maior": float(mv.group(1)) if mv else 0, "quando": mq.group(1) if mq else "", "sit": sits[r["id"]]}
        lance, q = d["maior"], re.match(r"(\d\d)/(\d\d)/(\d{4}) (\d\d:\d\d(?::\d\d)?)", d["quando"] or "")
        hora = f"{q.group(3)}-{q.group(2)}-{q.group(1)} {q.group(4)}" if q else ""
        sit = {"vendido": "Vendido", "condicional": "Condicional (depende do comitente)", "nao vendido": "Não vendido",
               "baixa oferta": "Não vendido (oferta baixa)", "sem licitantes": "Não vendido (sem lances)"}.get(st, d["sit"].capitalize())
        r["status"] = "encerrado"
        if lance and st in ("vendido", "condicional"):
            r["martelo"] = {"valor": lance, "situacao": sit, "lss": st, "visto": HOJE, "hora": hora}
            r["lance"], r["lance_tipo"] = lance, "Martelo"
            r["status_txt"] = f"{sit} por {lance:,.0f}".replace(",", ".") + (f" às {hora[11:16]} de {hora[8:10]}/{hora[5:7]}" if hora else "")
            COPART_MARTELOS.append(r)
            nm += 1
        elif st in ("vendido", "condicional"):
            r["status_txt"] = f"{sit}, valor não informado"
        else:
            r["martelo"] = {"valor": None, "situacao": sit, "lss": st, "visto": HOJE, "hora": hora}
            r["status_txt"] = sit + (f", maior lance {lance:,.0f}".replace(",", ".") if lance else "")
    print(f"[freitas] resultados: {cont}, {nm} com valor")


def coletar_freitas(ctx, db):
    page = ctx.new_page()
    page.goto("https://www.freitasleiloeiro.com.br/Leiloes/Pesquisar?Categoria=1", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3000)
    scratch = ctx.new_page()
    cards = []
    for p in range(1, MAXP + 1):
        url = ("https://www.freitasleiloeiro.com.br/Leiloes/PesquisarLotes?Nome=&Categoria=1&TipoLoteId=0&FaixaValor=0&Condicao="
               f"&PatioId=0&AnoModeloMin=0&AnoModeloMax=0&ArCondicionado=false&DirecaoAssistida=false&Tag=&ClienteSclId=0&PageNumber={p}&TopRows=48")
        html = page.evaluate(JS_FETCH, [url, {"headers": {"x-requested-with": "XMLHttpRequest"}}, "html"])["txt"]
        scratch.set_content(f"<base href='https://www.freitasleiloeiro.com.br/'>{html}", wait_until="domcontentloaded")
        got = scratch.evaluate(JS_FREITAS)
        if not got:
            break
        cards += got
    scratch.close()
    print(f"[freitas] {len(cards)} lotes brutos")

    lotes = []
    for c in cards:
        m = re.search(r"leilaoId=(\d+)&loteNumero=(\d+)", c["href"])
        if not m:
            continue
        lid = f"{m.group(1)}-{m.group(2)}"
        desc = c["desc"]
        if PESADOS.search(desc) or MOTOS_MODELOS.search(desc.split(",")[0]):
            continue
        partes = [p.strip() for p in desc.split(",")]
        p0 = re.sub(r"^(I|IMP)/", "", partes[0].strip())
        mm = p0.split("/", 1)
        if len(mm) == 1 and " " in p0:       # importado: 'I/PEUGEOT 408 ALLURE'
            mm = p0.split(" ", 1)
        marca, modelo = (mm[0].title(), mm[1].upper()) if len(mm) == 2 else ("", p0.upper())
        anos = re.search(r"\b(\d{2})/(\d{2})\b", desc)
        af, am = (2000 + int(anos.group(1)), 2000 + int(anos.group(2))) if anos else (None, None)
        st = norm(c["status"])
        status = "aberto" if "aberto" in st else "encerrado" if any(k in st for k in ("encerr", "vendid", "retirad", "cancel")) else "aguardando"
        valor = num(re.sub(r"[^\d,\.]", "", c["vlr"]))
        tipo = c["tipo"].strip()
        tags = c["det"].replace("\n", " · ")
        lotes.append(lote_base(
            site="freitas", id=lid, url=c["href"], titulo=f"{marca} {modelo}".strip(), marca=marca, modelo=modelo,
            ano_fab=af, ano_mod=am, combustivel=partes[3].title() if len(partes) > 3 else "",
            cor=partes[4].title() if len(partes) > 4 else "",
            condicao="sinistro" if "sinistro" in norm(tags) else ("sem_sinistro" if "financ" in norm(tags) else "a_classificar"),
            condicao_txt=tags, lance=valor if "maior" in norm(tipo) else None, lance_tipo=tipo or "Lance",
            lance_inicial=valor if "inicial" in norm(tipo) else None,
            status=status, status_txt=c["status"].title(), data_leilao=parse_dt(re.sub(r"\s+", " ", c["data"])),
            fotos=[c["img"]] if c["img"] else [], descricao=desc,
        ))

    # detalhes (local, observações) só para lotes no filtro ainda sem detalhe; galeria devagar, poucas por rodada
    faltam_det, faltam_fotos, refazer = [], [], []
    for l in lotes:
        if not passa_filtro(l):
            continue
        antigo = db.get(f"freitas|{l['id']}", {})
        if antigo.get("_det"):
            for k in ("local", "uf", "descricao", "taxas", "condicao", "lance_inicial"):
                l[k] = antigo.get(k) if antigo.get(k) is not None else l[k]
            l["_det"] = antigo["_det"]
            if antigo["_det"] != 3:
                refazer.append(l)      # detalhe antigo, sem taxas nem observações completas
        else:
            faltam_det.append(l)
        if len(antigo.get("fotos", [])) > 1:
            l["fotos"], l["_fotos"] = antigo["fotos"], True
        elif not antigo.get("_fotos"):
            faltam_fotos.append(l)
    refazer.sort(key=lambda l: l.get("data_leilao") or "9")
    faltam_det = (faltam_det + refazer)[:CFG.get("freitas_detalhes_por_rodada", 250)]
    htmls = page.evaluate(JS_FETCH_MUITOS, [[l["url"] for l in faltam_det], 3]) if faltam_det else {}
    for l in faltam_det:
        html = htmls.get(l["url"]) or ""
        if not html or "Verificação de segurança" in html:
            continue
        d = page.evaluate(JS_FREITAS_DET, html)
        l["local"] = cidade_uf(d["patio"] or d["local"])
        mu = re.search(r"/([A-Z]{2})\b", l["local"].upper())
        l["uf"] = mu.group(1) if mu else ""
        if d["completa"]:
            l["descricao"] = d["completa"]
        info = re.sub(r"\s+", " ", d["info"])
        obs = re.sub(r"\s+", " ", d["obs"])
        if norm(obs).startswith("- lance inicial"):
            obs = ""
        # corta o texto jurídico padrão, que cita sinistro e monta em todo lote
        obs = re.split(r"VE[IÍ]CULO VENDIDO NO ESTADO|A CONCRETIZA[CÇ][AÃ]O|O COMPRADOR DECLARA|A ENTREGA DO ATPV|SEM GARANTIAS|Lance Inicial", obs, flags=re.I)[0].strip(" /-")
        itens = [[n.strip().capitalize(), num(v)] for n, v in re.findall(r"(Despesas?(?:(?! no valor)[^;])*?) no valor de R\$\s*([\d\.]+,\d{2})", info, re.I)]
        pct = re.search(r"(\d+(?:[\.,]\d+)?)\s*% referente [àa] comiss", info, re.I)
        l["_ext"] = {"obs": obs, "local_veiculo": cidade_uf(d["retirada"])}
        if itens or pct:
            l["_ext"]["taxas"] = {"pct": num(pct.group(1)) if pct else None, "itens": itens, "origem": "site" if itens else "estimada"}
        l["taxas"] = ""
        if l["condicao"] != "sem_sinistro":
            l["condicao"] = condicao_padrao(l["condicao_txt"] + " " + obs)
        if l["lance_inicial"] is None:
            l["lance_inicial"] = num(d["inicial"])
        l["_det"] = 3
    print(f"[freitas] detalhes baixados: {sum(1 for l in faltam_det if l.get('_det') == 3)}/{len(faltam_det)}")

    freitas_resultados(page, db, {l["id"] for l in lotes if l["status"] == "aberto"})

    # galeria: uma chamada por vez, com pausa; para se o site pedir verificação
    ok = 0
    for l in faltam_fotos[:CFG.get("freitas_galerias_por_rodada", 60)]:
        r = page.evaluate(JS_FETCH, [l["url"].replace("LoteDetalhes", "ListarFotosLote"), {}, "html"])
        if "Verificação de segurança" in r["txt"] or r["status"] in (403, 429):
            print("[freitas] site pediu verificação — paro as galerias por esta rodada")
            break
        achadas = re.findall(r"LEILOES/\d+/FOTOS/[^\"'\s<>()]+?\.(?:jpe?g|png)", r["txt"], re.I)
        achadas = list(dict.fromkeys("https://cdn3.freitasleiloeiro.com.br/" + f for f in achadas))
        achadas.sort(key=lambda u: ("FOTO_KM" in u.upper(), u))
        if achadas:
            l["fotos"] = achadas[:20]
            ok += 1
        l["_fotos"] = True
        page.wait_for_timeout(1500)
    print(f"[freitas] galerias baixadas nesta rodada: {ok} (faltam {max(0, len(faltam_fotos) - ok)})")
    page.close()
    return lotes


# =================================================================== COPART
def copart_img(u, tipo="vga"):
    base = re.sub(r"\?.*$", "", u or "")
    return f"{base}?imageType={tipo}" if base and tipo else base


def copart_data(v):
    """A Copart informa a data do leilão em UTC (texto ou epoch em ms). Converte para horário de Brasília."""
    if v in (None, "", 0):
        return None
    try:
        if isinstance(v, (int, float)) or str(v).isdigit():
            d = dt.datetime.fromtimestamp(int(v) / 1000, dt.timezone.utc)
        else:
            d = dt.datetime.strptime(str(v)[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc)
        return d.astimezone(BRT).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return parse_dt(v)


def cond_copart(cls, perda):
    c, p = norm(cls), norm(perda)
    if any(k in c for k in ("pequena", "media", "grande", "irrecuper", "sucata")):
        return condicao_padrao(cls)
    if any(k in p for k in ("financiamento", "frota", "consorcio", "uso normal")):
        return "sem_sinistro"
    return "a_classificar"


TAXAS_PATH = Path(__file__).parent / "data" / "copart_taxas.json"
_copart_docs = None


def copart_taxas(ctx, url, tipo):
    """Lê as despesas no PDF de condições específicas do vendedor (público, um por vendedor, guardado em cache)."""
    global _copart_docs
    if _copart_docs is None:
        _copart_docs = json.loads(TAXAS_PATH.read_text()) if TAXAS_PATH.exists() else {}
    if not url or "copart.com.br" not in url:
        return None
    if url not in _copart_docs:
        d = {}
        try:
            import io
            from pypdf import PdfReader
            r = ctx.request.get(url, timeout=30000)
            t = re.sub(r"\s+", " ", " ".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(r.body())).pages))
            bloco = re.split(r"IRRECUPER[AÁ]VEIS", t)[0]
            for k, alvo in (("passeio", "DE PASSEIO"), ("intermediario", "INTERMEDI")):
                m = re.search(r"R\$\s*([\d\.]+,\d{2})(?:(?!R\$).){0,90}?PARA VE[IÍ]CULOS " + alvo, bloco, re.I)
                if m:
                    d[k] = num(m.group(1))
            m = re.search(r"DOCUMENTA[CÇ][AÃ]O,? O VALOR DE:?\s*R\$\s*([\d\.]+,\d{2})", t, re.I)
            if m:
                d["doc"] = num(m.group(1))
        except Exception as e:
            print(f"[copart] condições não lidas em {url[-30:]}: {str(e)[:80]}")
            return None
        _copart_docs[url] = d
        TAXAS_PATH.write_text(json.dumps(_copart_docs, ensure_ascii=False, indent=0))
    d = _copart_docs[url]
    grande = re.search(r"picape|utilit|van|furg", norm(tipo))
    desp = d.get("intermediario") if grande and d.get("intermediario") else d.get("passeio")
    if not desp:
        return None
    return {"pct": 5, "itens": [["Despesas diversas", desp]] + ([["Documentação da Copart", d["doc"]]] if d.get("doc") else []), "origem": "site"}


def coletar_copart(ctx, db):
    page = ctx.new_page()
    cap = {}

    def on_req(r):
        if "/public/lots/search" in r.url and r.method == "POST":
            cap["body"], cap["headers"] = r.post_data, r.headers
    page.on("request", on_req)
    page.goto("https://www.copart.com.br/lotSearchResults/?free=true&query=fiat", wait_until="domcontentloaded", timeout=60000)
    for _ in range(25):
        if "body" in cap:
            break
        page.wait_for_timeout(1000)
    if "body" not in cap:
        raise RuntimeError("não capturei a busca da Copart")
    form = dict(urllib.parse.parse_qsl(cap["body"], keep_blank_values=True))
    hdr = hdr_util(cap["headers"])
    hdr.setdefault("content-type", "application/x-www-form-urlencoded; charset=UTF-8")
    t0 = dt.datetime.now()

    brutos, size = {}, 100
    for busca in CFG.get("copart_buscas", []):
        for p in range(MAXP):
            f = dict(form)
            f.update({"query": busca, "start": str(p * size), "length": str(size), "page": str(p), "size": str(size), "draw": str(p + 2)})
            if (dt.datetime.now() - t0).seconds > CFG.get("copart_minutos", 12) * 60:
                print("[copart] limite de tempo atingido, seguindo com o que já tenho")
                break
            try:
                j = fetch_json(page, "/public/lots/search", {"method": "POST", "headers": hdr, "body": urllib.parse.urlencode(f)}, "copart")
                res = j["data"]["results"]
                content = res.get("content", [])
            except Exception as e:
                print(f"[copart] busca {busca} pág {p} falhou: {e}")
                break
            for x in content:
                brutos[x["ln"]] = x
            if len(content) < size or (p + 1) * size >= res.get("totalElements", 0):
                break
    print(f"[copart] {len(brutos)} lotes brutos")

    lotes = []
    for x in brutos.values():
        vt = x.get("vehicleType") or ""
        if PESADOS.search(vt) or "moto" in norm(vt):
            continue
        cls = x.get("damageClassification") or x.get("stt") or ""
        lance = num(x.get("hb")) or None
        ad = copart_data(x.get("ad"))
        if ad and ad < HOJE[:16] and not x.get("upcoming"):
            status = "encerrado"
        elif ad:
            status = "aberto"          # Copart aceita pré-lance até o leilão
        else:
            status = "aguardando"      # venda futura, ainda sem data
        local = x.get("yn") or ""
        lotes.append(lote_base(
            site="copart", id=str(x["ln"]), url=f"https://www.copart.com.br/lot/{x['ln']}",
            titulo=f"{(x.get('mkn') or '').title()} {x.get('lm') or ''}".strip(), marca=(x.get("mkn") or "").title(),
            modelo=x.get("lm") or "", versao=x.get("eng") or "",
            ano_fab=int(x["manufactureYear"]) if str(x.get("manufactureYear") or "").isdigit() else None,
            ano_mod=int(x["lcy"]) if str(x.get("lcy") or "").isdigit() else None,
            km=num(x.get("orr")) or None,
            condicao=cond_copart(cls, x.get("lossType")),
            condicao_txt=cls.title(), dano=(x.get("dd") or "").title(), tipo_perda=(x.get("lossType") or "").title(),
            lance=lance, lance_tipo="Lance atual" if lance else "Sem lance", valor_ref=num(x.get("la")) or None,
            status=status, status_txt=("Venda futura" if not ad else "Pré-lance aberto") + (f" · {x.get('saleType')}" if x.get("saleType") else ""),
            data_leilao=ad, local=re.sub(r"/(\w\w)$", lambda m: "/" + m.group(1).upper(), local.title().replace(" - ", "/")), uf=local[-2:].upper() if re.search(r"- [A-Z]{2}$", local) else "",
            comitente=(x.get("sellerName") or "").title(),
            fotos=[copart_img(x.get("tims"))] if x.get("tims") else [],
            descricao=" · ".join(s for s in [x.get("ld"), x.get("eng"), (x.get("vinType") or "")] if s),
        ))

    # galeria completa só para quem passa no filtro (e reaproveita o que já foi baixado)
    faltam = []
    for l in lotes:
        if not passa_filtro(l):
            continue
        antigo = db.get(f"copart|{l['id']}", {})
        if len(antigo.get("fotos", [])) > 1:
            l["fotos"] = antigo["fotos"]
        else:
            faltam.append(l)
    faltam = faltam[:CFG.get("max_detalhes_por_rodada", 120) * 3]
    urls = {f"https://www.copart.com.br/public/data/lotdetails/solr/lotImages/{l['id']}": l for l in faltam}
    resp = page.evaluate(JS_FETCH_MUITOS, [list(urls), 8]) if urls else {}
    ok = 0
    for u, l in urls.items():
        try:
            il = json.loads(resp.get(u) or "{}")["data"]["imagesList"]
            lst = il.get("FULL_IMAGE") or il.get("HIGH_RESOLUTION_IMAGE") or il.get("THUMBNAIL_IMAGE") or []
            fotos = [copart_img(i["url"], "vga") for i in sorted(lst, key=lambda i: i.get("sequenceNumber", 0))]
            if fotos:
                l["fotos"] = fotos[:20]
                ok += 1
        except Exception:
            pass
    print(f"[copart] galerias baixadas: {ok}/{len(urls)}")

    # versão completa e detalhes (motor dá partida, tipo de perda) dos lotes no filtro que ainda não têm
    det_url = "https://www.copart.com.br/public/data/lotdetails/solr/"
    sem_versao = sorted((l for l in lotes if passa_filtro(l) and not db.get(f"copart|{l['id']}", {}).get("_ext")),
                        key=lambda l: l.get("data_leilao") or "9")[:CFG.get("copart_detalhes_por_rodada", 250)]
    # depois do pregão: valor do martelo de quem já passou pelo leilão (fica na página pública do lote)
    corte = (AGORA - dt.timedelta(minutes=90)).strftime("%Y-%m-%d %H:%M")
    corte_final = (AGORA - dt.timedelta(hours=COPART_HORAS_FINAL)).strftime("%Y-%m-%d %H:%M")
    pos = [r for r in db.values() if r["site"] == "copart" and not r.get("martelo") and r.get("data_leilao")
           and r["data_leilao"] < corte and pode_tentar(r)][:CFG.get("copart_martelos_por_rodada", 500)]
    urls = list(dict.fromkeys([det_url + l["id"] for l in sem_versao] + [det_url + r["id"] for r in pos]))
    resp = page.evaluate(JS_FETCH_MUITOS, [urls, 4]) if urls else {}

    def detalhe(i):
        try:
            return json.loads(resp.get(det_url + i) or "{}")["data"]["lotDetails"]
        except Exception:
            return None
    nv = 0
    for l in sem_versao:
        d = detalhe(l["id"])
        if not d:
            continue
        nv += 1
        fis = (d.get("pyn") or "").strip()      # onde o carro está (pode ser outro estado, longe do pátio do leilão)
        l["_ext"] = {"versao": d.get("version") or "", "km": num(d.get("orr")) or None, "combustivel": (d.get("ft") or "").capitalize(),
                     "chave": {"Y": True, "N": False}.get(d.get("hk")), "func": "" if "desconhec" in norm(d.get("drvr")) else (d.get("drvr") or ""),
                     "obs": re.sub(r"\s+", " ", d.get("cmmnts") or "").strip()[:600], "vaga": f"{d.get('aan') or ''}",
                     "local_veiculo": re.sub(r"\s+-\s+(\w\w)$", lambda m: "/" + m.group(1).upper(), fis)}
        tx = copart_taxas(ctx, d.get("scl"), d.get("vehTypDesc"))
        if tx:
            l["_ext"]["taxas"] = tx
    SIT = {"ON_APPROVAL": "Martelo batido, aguardando aprovação do comitente", "SOLD": "Vendido", "PAID": "Vendido e pago",
           "NOT_SOLD": "Não vendido", "NO_SALE": "Não vendido", "NOT_ON_SALE": "Não foi a leilão",
           "UNKNOWN": "Martelo batido, situação final não informada"}
    nm = 0
    for r in pos:
        d = detalhe(r["id"])
        lss = (d or {}).get("lss") or ""
        lss = lss.upper()
        # antes de o lote ser vendido a página mostra UNKNOWN com o pré-lance: só vale como final bem depois do início
        if d and lss in ("", "UNKNOWN") and r["data_leilao"] > corte_final:
            r["_martelo_prox"] = (AGORA + dt.timedelta(minutes=45)).strftime("%Y-%m-%d %H:%M")
            continue
        anota_tentativa(r)
        if not d:
            continue
        cb = num(d.get("currBid"))
        sit = SIT.get(lss, lss.replace("_", " ").title() or "Situação não informada")
        if cb:
            r["martelo"] = {"valor": cb, "situacao": sit, "lss": lss, "visto": HOJE}
            r["lance"], r["lance_tipo"] = cb, "Martelo"
            r["status"], r["status_txt"] = "encerrado", f"{sit} · martelo {HOJE[8:10]}/{HOJE[5:7]}"
            if d.get("version") and not r.get("versao"):
                r["versao"] = d["version"]
            COPART_MARTELOS.append(r)
            nm += 1
        elif lss == "NOT_ON_SALE":
            r["status_txt"] = "Não foi a leilão nessa data (pode ser remarcado)"
        elif lss:
            r["martelo"] = {"valor": None, "situacao": sit + " (sem lance)", "lss": lss, "visto": HOJE}
            r["status"], r["status_txt"] = "encerrado", sit + ", sem lance"
    print(f"[copart] versões novas: {nv}/{len(sem_versao)} · martelos capturados: {nm}/{len(pos)} lotes que já passaram pelo pregão")
    page.close()
    return lotes


# =================================================================== VIP LEILÕES
JS_VIP = r"""
() => [...document.querySelectorAll('.card-anuncio')].map(c => {
  const q = s => (c.querySelector(s)?.innerText || '').trim();
  const a = c.querySelector('a.anc-body') || c.querySelector('a[href*="/evento/anuncio/"]');
  return {href: a ? a.href : '', titulo: q('.anc-title h3'), info: [...c.querySelectorAll('.anc-info span')].map(s => s.innerText.trim()),
          atual: q('.valor-atual'), inicial: (c.querySelector('.anc-row-3 .anc-lel b')?.innerText || ''),
          fipe: (c.querySelector('.fipe-flag')?.getAttribute('title') || ''), local: q('.anc-local .anc-row'), lances: q('.anc-lanc'),
          inicio: q('.anc-start'), hora: q('.anc-hour'), situacao: q('.situacao'),
          img: c.querySelector('.crd-image img')?.src || '', stamps: [...c.querySelectorAll('.crd-stamp img')].map(i => i.alt)};
})
"""


def coletar_vip(ctx, db):
    page = ctx.new_page()
    cap = {}

    def on_req(r):
        if "handler=pesquisar" in r.url and r.method == "POST":
            cap["body"], cap["headers"] = r.post_data, r.headers
    page.on("request", on_req)
    scratch = ctx.new_page()
    brutos, vistos = [], set()
    # a lista vem por data, 12 por página: cada rodada lê as 2 primeiras páginas e avança um trecho do resto, até dar a volta
    est = json.loads(ESTADO_PATH.read_text()) if ESTADO_PATH.exists() else {}
    ini = max(3, est.get("vip_pagina", 3))
    paginas = [1, 2] + list(range(ini, ini + CFG.get("vip_paginas", 8)))
    bloqueado, fim, lida = False, False, ini - 1
    page.goto("https://www.vipleiloes.com.br/pesquisa", wait_until="domcontentloaded", timeout=60000)
    for _ in range(20):
        if "body" in cap:
            break
        page.wait_for_timeout(1000)
    if "body" not in cap:
        print("[vip] não capturei a busca")
        paginas = []
    else:
        hdr = {k: v for k, v in cap["headers"].items() if k.lower() in ("content-type", "x-requested-with", "requestverificationtoken")}
        corpo = re.sub(r"Filtro\.ValorAte=[^&]*", f"Filtro.ValorAte={int(CFG.get('lance_max', 40000))}", cap["body"])
    for pnum in paginas:
        r = page.evaluate(JS_FETCH, [f"/pesquisa?SortOrder=DataInicio&pageNumber={pnum}&handler=pesquisar",
                                     {"method": "POST", "headers": hdr, "body": corpo}, "html"])
        if r["status"] == 429:
            print(f"[vip] site pediu pra ir mais devagar (429) na pág {pnum}, paro a VIP nesta rodada")
            bloqueado = True
            break
        if r["status"] != 200:
            print(f"[vip] pág {pnum}: HTTP {r['status']}")
            break
        scratch.set_content(f"<base href='https://www.vipleiloes.com.br/'>{r['txt']}", wait_until="domcontentloaded")
        novos_pg = [c for c in scratch.evaluate(JS_VIP) if c["href"] and c["href"] not in vistos]
        if not novos_pg:
            fim = pnum > 2
            break
        for c in novos_pg:
            vistos.add(c["href"])
            brutos.append(c)
        lida = max(lida, pnum)
        page.wait_for_timeout(CFG.get("vip_pausa_ms", 9000))
    if paginas:
        est["vip_pagina"] = 3 if fim else lida + 1
        est.pop("vip_classe", None)
        ESTADO_PATH.write_text(json.dumps(est))
        print(f"[vip] páginas 1-2 e {ini}-{lida}" + (", cheguei ao fim da lista, recomeço na próxima" if fim else ""))
    if not (fim and ini == 3):
        PARCIAIS.add("vip")
    scratch.close()
    print(f"[vip] {len(brutos)} lotes brutos")

    lotes = []
    for c in brutos:
        tit = c["titulo"]
        m = re.search(r"\s-\s*(\d{4})/(\d{4})\s*$", tit)
        af, am = (int(m.group(1)), int(m.group(2))) if m else (None, None)
        modelo = re.sub(r"\s-\s*\d{4}/\d{4}\s*$", "", tit).strip()
        marca = (c["info"][0] if c["info"] and c["info"][0] not in ("-", "") else "").title()
        if PESADOS.search(tit) or MOTOS_MODELOS.search(modelo):
            continue
        km = num(re.sub(r"[^\d]", "", c["info"][1])) if len(c["info"]) > 1 and re.search(r"\d", c["info"][1]) else None
        atual, inicial = num(re.sub(r"[^\d,\.]", "", c["atual"])), num(re.sub(r"[^\d,\.]", "", c["inicial"]))
        nl = int(re.search(r"\d+", c["lances"]).group(0)) if re.search(r"\d+", c["lances"]) else 0
        pf = re.search(r"(-?\d+)%", c["fipe"])
        ref = round(atual / (1 + int(pf.group(1)) / 100)) if pf and atual and int(pf.group(1)) > -100 else None
        uf = (re.search(r"Local:\s*([A-Z]{2})", c["local"]) or [None, ""])[1]
        st = norm(c["situacao"])
        status = "aberto" if "aberto" in st else "encerrado" if any(k in st for k in ("encerr", "vendid", "arremat", "cancel")) else "aguardando"
        data = parse_dt(re.sub(r"[^\d/]", "", c["inicio"]) + " " + c["hora"].strip())
        procedencia = ", ".join(s for s in c["stamps"] if s and not s.upper().startswith("IPVA"))
        lid = re.search(r"-(\d+)$", c["href"].rstrip("/"))
        lotes.append(lote_base(
            site="vip", id=lid.group(1) if lid else c["href"], url=c["href"], titulo=f"{marca} {modelo}".strip(),
            marca=marca, modelo=modelo, ano_fab=af, ano_mod=am, km=km,
            # a situação real fica no campo "Procedência" da página do lote: até ela ser lida, nunca afirmar "sem sinistro"
            condicao="a_classificar", condicao_txt="Procedência a confirmar no site",
            lance=atual if nl > 0 else None, lance_tipo=f"Lance atual ({nl})" if nl else "Sem lance",
            lance_inicial=inicial or (atual if nl == 0 else None), valor_ref=ref,
            status=status, status_txt=c["situacao"], data_leilao=data, local=uf, uf=uf,
            fotos=[c["img"]] if c["img"] else [], descricao=tit,
        ))
    if not bloqueado:
        vip_detalhes(page, lotes, db)
    page.close()
    return lotes


JS_VIP_DET = r"""
(html) => {
  const d = new DOMParser().parseFromString(html, 'text/html');
  const tx = e => (e?.textContent || '').replace(/\s+/g, ' ').trim();
  const campos = {};
  for (const tr of [...d.querySelectorAll('#detalhesLote tr'), ...d.querySelectorAll('.detan-list tr')]) {
    const k = tx(tr.querySelector('th')), v = tx(tr.querySelector('td'));
    if (k && v && !(k in campos)) campos[k] = v;
  }
  const h = [...d.querySelectorAll('.offer-section')].find(s => /^observa/i.test(tx(s.querySelector('h3'))));
  // o endereço precisa ir inteiro, com a assinatura (vale uns 7 dias): sem ela a foto não abre
  const fotos = [...new Set([...d.querySelectorAll('#carouselExampleIndicators .carousel-item img')]
    .map(i => i.getAttribute('src') || '').filter(u => /^https:.*\.(jpe?g|png|webp)(%3F|\?|$)/i.test(u)))];
  let fim = '';
  try { fim = JSON.parse(d.querySelector('[data-app-dl-analytics]').getAttribute('value')).ecommerce.items[0].data_encerramento; } catch (e) {}
  return {campos, obs: tx(h?.querySelector('.offer-text')), fotos, fim,
          situacao: tx(d.querySelector('.detan-situation [data-bind-situacaoNome]') || d.querySelector('.situacao')),
          valor: tx(d.querySelector('[data-bind-valorAtual]')), lances: tx(d.querySelector('[data-bind-ofertaAtualQuantidade]'))};
}
"""


def vip_condicao(proc, obs):
    p, t = norm(proc), norm(proc + " / " + obs)
    for cond, rx in (("grande_monta", r"grande monta|irrecuper"), ("media_monta", r"media monta"), ("pequena_monta", r"pequena monta")):
        if re.search(rx, t):
            return cond
    if "sinistr" in p or re.search(r"recuperad\w* (?:de )?sinistro|\bsinistrad", t):
        return "sinistro"
    if "sucata" in p:
        return "grande_monta"
    if re.search(r"apreens|apreendid", p):      # "Apreensão Trânsito (Conservado)": pode voltar a rodar, mas ficou parado em pátio
        return "apreendido"
    # "Patrimônio (Conservado)": bem de empresa, sem menção a sinistro
    return "sem_sinistro" if re.search(r"financ|leasing|consorcio|retomad|frota|locadora|particular|judicial|patrimonio \(conservad", p) else "a_classificar"


def vip_ext(d):
    c = {norm(k): v for k, v in d["campos"].items()}
    val = lambda k: "" if "informad" in norm(c.get(k)) else c.get(k, "")
    loc = re.search(r"([^,]+),\s*([A-Z]{2})\s*-\s*CEP", val("localizacao"))
    chave, func = norm(val("chave")), norm(val("funcionando na entrada"))
    danif = [k for k, v in d["campos"].items() if re.search(r"danificad|quebrad|faltando|ausente", norm(v))]
    return {"v": 4, "avarias": ", ".join(danif).capitalize(), "origem": c.get("procedencia", ""), "obs": d["obs"][:900], "fotos": d["fotos"][:20],
            "condicao": vip_condicao(c.get("procedencia", ""), d["obs"]), "valor_ref": num(re.sub(r"[^\d,\.]", "", val("valor fipe"))),
            "km": num(re.sub(r"\D", "", val("km"))) or None, "cor": val("cor").capitalize(), "combustivel": val("combustivel").capitalize(),
            "cambio": val("cambio").capitalize(), "chave": False if chave == "nao" else True if chave == "sim" else None,
            "func": "Funcionando na entrada" if func == "sim" else "Não funcionando na entrada" if func == "nao" else "",
            "comitente": val("comitente").title(), "local_veiculo": re.sub(r"\b(D[aeo]s?|E)\b", lambda m: m.group(1).lower(), loc.group(1).strip().title()) + "/" + loc.group(2) if loc else ""}


def vip_resultado(r, d):
    """Depois do pregão a página mostra a situação e o último lance. Devolve True quando já é resultado final."""
    st = norm(d["situacao"])
    sem_venda = re.search(r"nao vendid|sem (?:lance|oferta|licitante)|retirad|cancelad|suspens", st)
    if not sem_venda and not re.search(r"vendid|condicional", st):
        return False
    lance, nl = num(re.sub(r"[^\d,\.]", "", d["valor"])), int(num(re.sub(r"\D", "", d["lances"])) or 0)
    q = re.match(r"(\d\d)/(\d\d)/(\d{4}) (\d\d):(\d\d)", d["fim"] or "")      # vem em UTC
    hora = (dt.datetime(int(q.group(3)), int(q.group(2)), int(q.group(1)), int(q.group(4)), int(q.group(5))) - dt.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M") if q else ""
    sit = d["situacao"].capitalize() if sem_venda else "Condicional (depende do comitente)" if "condicional" in st else "Vendido"
    r["status"] = "encerrado"
    if lance and nl and not sem_venda:
        r["martelo"] = {"valor": lance, "situacao": sit, "lss": st, "visto": HOJE, "hora": hora, "lances": nl}
        r["lance"], r["lance_tipo"] = lance, "Martelo"
        r["status_txt"] = f"{sit} por {lance:,.0f}".replace(",", ".") + (f" às {hora[11:16]} de {hora[8:10]}/{hora[5:7]}" if hora else "")
        COPART_MARTELOS.append(r)
    else:
        r["martelo"] = {"valor": None, "situacao": sit, "lss": st, "visto": HOJE, "hora": hora}
        r["status_txt"] = sit
    return True


def vip_detalhes(page, lotes, db):
    """Página do lote, uma por vez, com pausa, e para se o site pedir. Primeiro quem ainda vai a leilão, depois o resultado de quem já foi."""
    agora = AGORA.strftime("%Y-%m-%d %H:%M")
    passou = (AGORA - dt.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M")
    vistos = {l["id"] for l in lotes}
    vence = (AGORA - dt.timedelta(days=5)).strftime("%Y-%m-%d %H:%M")
    lido = lambda x: (x.get("_ext") or {}).get("v") == 4 and (x["_ext"].get("lido") or HOJE) > vence
    futuros = [l for l in lotes if passa_filtro(l) and not lido(db.get(f"vip|{l['id']}", {}))]
    futuros += [r for r in db.values() if r["site"] == "vip" and r["id"] not in vistos and r.get("status") != "encerrado" and not r.get("fora_filtro") and not lido(r)]
    futuros = sorted((l for l in futuros if (l.get("data_leilao") or "9") > agora), key=lambda l: l.get("data_leilao") or "9")
    feitos = sorted((r for r in db.values() if r["site"] == "vip" and not r.get("martelo") and not r.get("fora_filtro") and r.get("data_leilao")
                     and r["data_leilao"] < passou and pode_tentar(r)), key=lambda r: r["data_leilao"], reverse=True)
    nd, nr = CFG.get("vip_detalhes_por_rodada", 15), CFG.get("vip_resultados_por_rodada", 10)
    fila = [(l, False) for l in futuros[:nd]] + [(r, True) for r in feitos[:nr + max(0, nd - len(futuros))]]
    cont = {"lidas": 0, "com procedência": 0, "com observações": 0, "com FIPE": 0, "fotos": 0, "resultados": 0, "com valor final": 0}
    for l, pos in fila:
        page.wait_for_timeout(CFG.get("vip_pausa_detalhe_ms", 12000))
        r = page.evaluate(JS_FETCH, [l["url"], {}, "html"])
        if r["status"] in (403, 429, 503):
            print(f"[vip] página de lote respondeu {r['status']}, paro os detalhes nesta rodada")
            break
        if pos:
            anota_tentativa(l)
        if r["status"] != 200:
            continue
        d = page.evaluate(JS_VIP_DET, r["txt"])
        cont["lidas"] += 1
        if d["campos"]:
            antigas = set((l.get("_ext") or {}).get("fotos") or [])
            e = l["_ext"] = vip_ext(d)
            capa = [f for f in (l.get("fotos") or [])[:1] if f not in antigas and not f.endswith(".png")]
            unicas = {re.split(r"%3F|\?", f, flags=re.I)[0]: f for f in reversed(capa + e["fotos"])}      # mesma foto com duas assinaturas
            e["fotos"] = list(reversed(unicas.values()))[:20]
            e["lido"] = HOJE
            for k, v in (("com procedência", e["origem"]), ("com observações", e["obs"]), ("com FIPE", e["valor_ref"])):
                cont[k] += bool(v)
            cont["fotos"] += len(e["fotos"])
        if pos and vip_resultado(l, d):
            cont["resultados"] += 1
            cont["com valor final"] += bool(l["martelo"]["valor"])
        if cont["lidas"] == 3 and not cont["com procedência"]:
            print("[vip] a página do lote mudou de formato (sem Procedência em 3 lotes), paro para não gastar consultas")
            break
    print(f"[vip] páginas de lote: {cont} · na fila: {len(futuros)} a ler, {len(feitos)} aguardando resultado")


# =================================================================== SOLD
def html_txt(s):
    return re.sub(r"\s+", " ", re.sub(r"<br\s*/?>", " · ", re.sub(r"<(?!br)[^>]+>", " ", s or ""), flags=re.I)).strip()


def campo(txt, rotulo):
    m = re.search(rotulo + r"\s*:\s*([^·]+)", txt, re.I)
    return m.group(1).strip() if m else ""


def coletar_sold(ctx, db):
    page = ctx.new_page()
    page.goto("https://www.sold.com.br/categorias/carros-motos", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(4000)
    ofertas, size = [], 50
    for p in range(1, MAXP + 1):
        url = ("https://offer-query.superbid.net/offers/?filter=product.productType.description:carros-motos;stores.id:[1161,1741]"
               f"&locale=pt_BR&orderBy=endDate:asc&pageNumber={p}&pageSize={size}&portalId=[2,15]&requestOrigin=store&searchType=opened")
        r = page.evaluate(JS_FETCH, [url, {"credentials": "omit"}, "json"])
        try:
            j = json.loads(r["txt"], strict=False)
        except Exception:
            raise RuntimeError(f"sold: resposta não-JSON (HTTP {r['status']}): {r['txt'][:150]!r}")
        got = j.get("offers") or []
        ofertas += got
        if not got or p * size >= j.get("total", 0):
            break
        page.wait_for_timeout(500)
    sold_resultados(page, db)
    page.close()
    print(f"[sold] {len(ofertas)} lotes brutos")

    lotes = []
    for o in ofertas:
        pr = o.get("product") or {}
        curto = (pr.get("shortDesc") or "").strip().rstrip(",")
        det = html_txt(pr.get("detailedDescription") or (o.get("offerDescription") or {}).get("offerDescription"))
        texto = f"{curto} {det}"
        if re.search(r"cons[oó]rcio|\bcota\b|pneu|\broda|pe[cç]as?\b|sucata", texto, re.I) or PESADOS.search(curto) or MOTOS_MODELOS.search(curto):
            continue
        marca = campo(det, "Marca").title() or curto.split(" ")[0].title()
        modelo = campo(det, "Modelo") or " ".join(curto.split(",")[0].split(" ")[1:])
        anos = re.search(r"(\d{4})\s*/\s*(\d{4})", campo(det, r"Ano Fab/Modelo") or curto)
        af, am = (int(anos.group(1)), int(anos.group(2))) if anos else (None, None)
        km = num(re.sub(r"[^\d]", "", campo(det, "Quilometragem[^:]*"))) if re.search(r"\d", campo(det, "Quilometragem[^:]*")) else None
        loc = pr.get("location") or {}
        uf = (loc.get("state") or loc.get("stateCode") or "")
        uf = uf if len(uf) == 2 else (re.search(r"\(([A-Z]{2})\)", curto) or [None, ""])[1]
        cidade = loc.get("city") or ""
        stt = o.get("offerStatus") or {}
        status = "encerrado" if stt.get("closed") or stt.get("sold") else "aberto" if stt.get("giveYourBid") else "aguardando"
        lance = num(o.get("price")) if o.get("hasBids") else None
        fotos = [g.get("link") for g in (pr.get("galleryJson") or []) if g.get("type") == "photo" and g.get("link")]
        slug = re.sub(r"[^a-z0-9]+", "-", norm(curto)).strip("-")
        lataria, motor = campo(det, "Lataria"), campo(det, "Motor")
        lotes.append(lote_base(
            site="sold", id=str(o["id"]), url=f"https://www.sold.com.br/oferta/{slug}-{o['id']}",
            titulo=f"{marca} {modelo}".strip(), marca=marca, modelo=modelo.upper(), ano_fab=af, ano_mod=am, km=km,
            cor=campo(det, "Cor").title(), combustivel=campo(det, "Combust[ií]vel").title(),
            condicao=condicao_padrao(texto), condicao_txt=" · ".join(x for x in (f"Lataria: {lataria}" if lataria else "", f"Motor: {motor}" if motor else "") if x),
            lance=lance, lance_tipo=f"Lance atual ({o.get('totalBids', 0)})" if lance else "Sem lance",
            lance_inicial=num((o.get("offerDetail") or {}).get("initialBidValue")),
            status=status, status_txt=((o.get("auction") or {}).get("modalityDesc") or "") + (" · aberto para lances" if status == "aberto" else ""),
            data_leilao=parse_dt(o.get("endDate")), local=(cidade if re.search(r"[A-Z]{2}\s*$", cidade) else f"{cidade}/{uf}") if cidade else uf, uf=uf,
            comitente=(o.get("seller") or {}).get("name", "") if isinstance(o.get("seller"), dict) else "",
            leilao=(o.get("auction") or {}).get("desc", ""), fotos=fotos[:20], descricao=det[:700],
        ))
        pct = num((o.get("groupOffer") or {}).get("commissionPercent"))
        deb = num((re.search(r"D[eé]bitos em aberto:\s*R\$\s*([\d\.]+,\d{2})", det) or [None, ""])[1])
        if pct:
            lotes[-1]["_ext"] = {"taxas": {"pct": pct, "itens": [["Débitos em aberto", deb]] if deb else [], "origem": "site"}}
    return lotes


def sold_resultados(page, db):
    """Depois do fim, a Sold mostra o maior lance. Nem sempre diz se a venda foi aprovada, e aí o painel também não afirma."""
    agora = AGORA.strftime("%Y-%m-%d %H:%M")
    pos = [r for r in db.values() if r["site"] == "sold" and not r.get("martelo") and r.get("data_leilao") and r["data_leilao"] < agora and pode_tentar(r)][:40]
    nm = 0
    for r in pos:
        x = page.evaluate(JS_FETCH, [f"https://offer-query.superbid.net/offers/?filter=id:{r['id']}&locale=pt_BR&pageNumber=1&pageSize=1"
                                     "&portalId=[2,15]&requestOrigin=store&searchType=closed", {"credentials": "omit"}, "json"])
        if x["status"] in (403, 429):
            print(f"[sold] resultado respondeu {x['status']}, paro nesta rodada")
            break
        anota_tentativa(r)
        try:
            o = json.loads(x["txt"], strict=False)["offers"][0]
        except Exception:
            continue
        fim, n = parse_dt(o.get("endDate")) or "", o.get("totalBids") or 0
        if fim > agora:            # prorrogado
            r["data_leilao"] = fim
            continue
        v = num((o.get("offerDetail") or {}).get("currentMaxBid")) or num(o.get("price"))
        r["status"] = "encerrado"
        if n and v:
            sit = "Vendido" if (o.get("offerStatus") or {}).get("sold") else "Encerrado (site não informa se a venda foi aprovada)"
            r["martelo"] = {"valor": v, "situacao": sit, "lss": str(o.get("statusId")), "visto": HOJE, "hora": fim, "lances": n}
            r["lance"], r["lance_tipo"] = v, "Martelo"
            r["status_txt"] = ("Vendido por " if sit == "Vendido" else "Encerrado, maior lance ") + f"{v:,.0f}".replace(",", ".") + f" às {fim[11:16]} de {fim[8:10]}/{fim[5:7]}"
            COPART_MARTELOS.append(r)
            nm += 1
        else:
            r["martelo"] = {"valor": None, "situacao": "Não vendido (sem lances)", "lss": str(o.get("statusId")), "visto": HOJE, "hora": fim}
            r["lance"], r["status_txt"] = None, "Não vendido (sem lances)"
        page.wait_for_timeout(1200)
    print(f"[sold] resultados: {len(pos)} consultados, {nm} com valor")


def palacio_resultados(db):
    """Usa o que o pregao.py anotou assistindo ao leilão: último lance e horário de encerramento de cada lote."""
    try:
        visto = json.loads((DB_PATH.parent / "pregao_palacio.json").read_text(encoding="utf-8"))["lotes"]
    except Exception:
        return
    nm = 0
    for i, v in visto.items():
        r = db.get(f"palacio|{i}")
        if not r or r.get("martelo") or not v.get("fim") or (r.get("data_leilao") or "")[:10] != v["fim"][:10]:
            continue
        fim = v["fim"][:19].replace("T", " ")
        r["data_leilao"] = fim[:16]
        r["_ext"] = {**(r.get("_ext") or {}), "hora": fim[11:16]}
        pos = v.get("visto") and (dt.datetime.fromisoformat(v["visto"]) - dt.datetime.fromisoformat(v["fim"])).total_seconds() > 20
        if pos:      # visto na galeria depois de fechar: o valor é o último lance
            v["folga_s"] = 0
        if not v.get("final") and not pos:
            if v.get("valor") and v["valor"] > (r.get("lance") or 0):
                r["lance"], r["lance_tipo"] = v["valor"], "Lance atual"
            continue
        r["status"] = "encerrado"
        if v.get("valor") and v.get("folga_s", 999) <= 60:
            r["martelo"] = {"valor": v["valor"], "situacao": "Encerrado (site não informa se a venda foi aprovada)", "lss": "final", "visto": HOJE, "hora": fim}
            r["lance"], r["lance_tipo"] = v["valor"], "Martelo"
            r["status_txt"] = "Encerrado, maior lance " + f"{v['valor']:,.0f}".replace(",", ".") + f" às {fim[11:16]} de {fim[8:10]}/{fim[5:7]}"
            COPART_MARTELOS.append(r)
            nm += 1
        elif not v.get("valor"):
            r["martelo"] = {"valor": None, "situacao": "Não vendido (sem lances)", "lss": "final", "visto": HOJE, "hora": fim}
            r["status_txt"] = "Não vendido (sem lances)"
    print(f"[palacio] pregão acompanhado: {len(visto)} lotes anotados, {nm} valores finais novos")


# =================================================================== PALÁCIO DOS LEILÕES
JS_PALACIO = r"""
() => [...document.querySelectorAll('article.resultado-lote-card')].map(c => {
  const b = c.querySelector('[onclick*="exibir_lote"]');
  const m = b ? (b.getAttribute('onclick').match(/exibir_lote\((\d+)\s*,\s*(\d+)\)/) || []) : [];
  return {lote_id: m[1] || '', leilao: m[2] || '', ids: [...c.querySelectorAll('.resultado-veiculo-identificadores span')].map(s => s.innerText.trim()),
          modelo: (c.querySelector('.resultado-veiculo-modelo')?.innerText || '').trim(),
          specs: [...c.querySelectorAll('.resultado-veiculo-especificacoes span')].map(s => s.innerText.trim()),
          situacao: (c.querySelector('.resultado-veiculo-situacao')?.innerText || '').trim(),
          comitente: (c.querySelector('.resultado-veiculo-comitente')?.innerText || '').trim(),
          dados: [...c.querySelectorAll('.resultado-veiculo-dados span')].map(s => s.innerText.trim()),
          texto: c.innerText, img: c.querySelector('img.i-p-l')?.getAttribute('src') || ''};
})
"""


PALACIO_UF = {"juatuba": "MG", "cajamar": "SP", "salvador": "BA", "simoes filho": "BA"}
JS_PAL_CARTOES = r"""
() => ({pagina: +(document.querySelector('nav.paginacao-auditorio')?.dataset.paginaAtual || 1), paginas: +(document.querySelector('nav.paginacao-auditorio')?.dataset.totalPaginas || 1),
  total: +(document.querySelector('.dados-resumo-galeria')?.dataset.totalDisponiveis || 0),
  lotes: [...document.querySelectorAll('article.cartao-lote-galeria[data-codigo-lote]')].map(a => ({id: a.dataset.codigoLote, n: a.dataset.numeroLote,
    fim: a.dataset.horarioEncerramento || '', lance: +(a.dataset.lanceAtual || 0), com_lance: !!(a.dataset.usuarioLance || '').trim(),
    ano: (a.querySelector('.ano-veiculo-galeria')?.textContent || '').trim(), titulo: (a.querySelector('.descricao-lote-galeria')?.textContent || '').trim(),
    local: (a.querySelector('.local-lote-galeria')?.textContent || '').trim()}))})
"""
JS_PAL_FICHA = r"""
() => {
  const tx = e => (e?.textContent || '').replace(/\s+/g, ' ').trim(), st = document.querySelector('.estatisticas-lote-selecionado');
  const g = {};
  document.querySelectorAll('.grade-detalhes .item-detalhe').forEach(d => {
    const k = tx(d.querySelector('span')); if (k) g[k] = tx(d).slice(k.length).trim(); });
  return {id: st?.dataset.codigoLote || '', linhas: [...document.querySelectorAll('.linha-descricao-detalhada')].map(tx).filter(Boolean), grade: g,
    itens: [...document.querySelectorAll('.lista-informacoes-vistoria')].map(l => [l.dataset.grupoChecklist || '', [...l.querySelectorAll('span')].map(tx).filter(Boolean)]),
    fotos: [...new Set([...document.querySelectorAll('[data-url-foto]')].map(b => b.dataset.urlFoto))].filter(u => !/preparacao/.test(u)),
    lances: +(tx(document.querySelector('[data-estatistica=lances]')) || 0)};
}
"""


def palacio_versao(obs, titulo):
    """Versão e ano escritos na descrição: "MARCH SV 16 16V FLEX 4P 2013 / IPVA ...", "ONIX LTZ 2022 (modelo 2023) de cor Branca", "BIN: ... | Ano 2025/2026"."""
    chaves = [w for w in re.split(r"[^a-z0-9]+", norm(titulo))[1:] if len(w) > 1] or [norm(titulo)]
    achou = {}
    obs = re.sub(r"IPVA \d{4}[^/|]*?(?:PAGO|BANCO HONDA|ARREMATANTE)[.!]*\s*[/-]\s*", " / ", obs or "", flags=re.I)
    for l in re.split(r"\s+/\s+", obs):
        cab = re.sub(r"^\s*(?:BIN:|RETOMAD[OA]\b)\s*", "", l, flags=re.I)
        if not any(k in norm(cab) for k in chaves[:1]) or re.search(r"ipva|debito|multa|conta do", norm(cab)):
            continue
        ano = re.search(r"\b((?:19|20)\d{2})\s*/\s*((?:19|20)\d{2})\b", cab) or re.search(r"\b((?:19|20)\d{2})\b(?:\s*\(modelo ((?:19|20)\d{2})\))?", cab)
        ver = re.split(r"\s*\|\s*", cab[:ano.start()] if ano else cab)[0].strip(" -,.")
        if ano and not 1950 < int(ano[2] or ano[1]) < 2030:
            ano = None
        if 4 < len(ver) <= 70 and len(ver.split()) > 1:
            achou["versao"] = ver
        if ano:
            achou.update(ano_fab=int(ano[1]), ano_mod=int(ano[2] or ano[1]))
        if achou:
            break
    return achou


def palacio_ficha(d):
    """Transforma a janela do lote (descrição, checklist, grade) nos campos do painel."""
    g, txt = d["grade"], " / ".join(d["linhas"])
    vale = lambda v: v if v and "nao informado" not in norm(v) else ""
    itens = [i for _, l in d["itens"] for i in l]
    ni = norm(" | ".join(itens))
    e = {"v": 2, "obs": txt[:600], "fotos": d["fotos"][:20], "origem": vale(g.get("Origem", "")).capitalize(), "itens": ", ".join(itens)[:500],
         "local_veiculo": vale(g.get("Local do Lote", "")), "combustivel": vale(g.get("Combustível", "")),
         "func": "Não funciona" if re.search(r"nao (?:esta )?funciona|motor sucata|sem motor", norm(txt)) else "Funcionando" if re.search(r"\bfuncionando", norm(txt)) else "",
         "cambio": "Automático" if "cambio automatico" in ni else "", "chave": True if re.search(r"\bchave\b", ni) else None}
    cor = re.search(r"\bCor ([A-ZÇÃa-zçã]+)", txt) or re.search(r"\bde cor ([A-Za-zçã]+)", txt)
    if cor:
        e["cor"] = cor[1].capitalize()
    ano = re.match(r"((?:19|20)\d{2})/((?:19|20)\d{2})", g.get("Ano", ""))
    if not ano:
        ano = re.search(r"\bAno (\d{4})/(\d{4})", txt)
    if ano:
        e.update(ano_fab=int(ano[1]), ano_mod=int(ano[2]))
    if d["lances"]:
        e["n_lances"] = d["lances"]
    return e


def palacio_auditorio(ctx, alvo, precisa, minutos=12):
    """Percorre o auditório público de cada leilão como um visitante: passa as páginas de cartões (ano, horário de encerramento, lance)
    e clica nos lotes que ainda não têm ficha. `alvo` = [(leilao, numero de um lote)], `precisa(id)` diz se falta a ficha."""
    cartoes, fichas, ini = {}, {}, time.time()
    page = ctx.new_page()
    # as fotos grandes não são baixadas: só os endereços interessam
    page.route(re.compile(r"/imagens_lote/"), lambda r: r.abort())

    def fecha():      # em alguns leilões a janela do lote abre por cima dos cartões
        f = page.locator(".botao-fechar-lote-selecionado:visible")
        if f.count():
            f.first.click(timeout=5000)
            page.wait_for_timeout(500)

    for lei, n in alvo:
        try:
            r = page.goto(f"https://www.palaciodosleiloes.com.br/site/auditorio_virtual/index.php?lote={lei}_{n}", wait_until="domcontentloaded", timeout=60000)
            if r and r.status >= 400:
                print(f"[palacio] auditório respondeu {r.status}, paro nesta rodada")
                break
            page.wait_for_selector("article.cartao-lote-galeria", timeout=20000)
        except Exception as e:
            print(f"[palacio] auditório do {lei} não abriu: {str(e)[:90]}")
            continue
        page.wait_for_timeout(2500)
        falhas = lidas = 0
        x = page.evaluate(JS_PAL_CARTOES)
        while True:
            for c in x["lotes"]:
                cartoes[c["id"]] = {**c, "leilao": lei}
            for c in x["lotes"]:
                if falhas >= 3 or time.time() - ini > minutos * 60 or not precisa(c["id"]) or c["id"] in fichas:
                    continue
                try:
                    if page.evaluate(JS_PAL_FICHA)["id"] != c["id"]:
                        fecha()
                        page.click(f"article.cartao-lote-galeria[data-codigo-lote='{c['id']}'] .descricao-lote-galeria", timeout=6000)
                        page.wait_for_function("i => document.querySelector('.estatisticas-lote-selecionado')?.dataset.codigoLote === i", arg=c["id"], timeout=10000)
                    fichas[c["id"]] = page.evaluate(JS_PAL_FICHA)
                    lidas, falhas = lidas + 1, 0
                except Exception as e:
                    falhas += 1
                    if falhas == 3:
                        print(f"[palacio] {lei}: três fichas seguidas não abriram, sigo só com os cartões. {str(e)[:120]}")
                page.wait_for_timeout(2200)
            if x["pagina"] >= x["paginas"]:
                break
            try:
                fecha()
                page.click("nav.paginacao-auditorio:not(.paginacao-historico-compacta) button[aria-label='Próxima página']", timeout=8000)
                page.wait_for_function("p => +(document.querySelector('nav.paginacao-auditorio')?.dataset.paginaAtual || 1) > p", arg=x["pagina"], timeout=12000)
            except Exception as e:
                print(f"[palacio] {lei}: parei na página {x['pagina']} de {x['paginas']}. {str(e)[:120]}")
                break
            page.wait_for_timeout(2500)
            x = page.evaluate(JS_PAL_CARTOES)
        print(f"[palacio] auditório {lei}: {sum(c['leilao'] == lei for c in cartoes.values())} de {x['total']} cartões, {lidas} fichas lidas")
    page.close()
    return cartoes, fichas


def coletar_palacio(ctx, db):
    base = "https://www.palaciodosleiloes.com.br/site/"
    page = ctx.new_page()
    page.goto(base, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(5000)
    leiloes = page.evaluate("""() => [...document.querySelectorAll('a[href*="leilao_pesquisa="]')].map(a => [a.href, (a.innerText||'').replace(/\\s+/g,' ').trim()])""")
    ids = {}
    for href, txt in leiloes:
        m = re.search(r"leilao_pesquisa=(\d+)", href)
        if m and txt and txt.lower() != "aqui":
            ids.setdefault(m.group(1), txt)
    alvo = {k: v for k, v in ids.items() if re.search(r"ve[ií]culo|carro|autom|locadora|seminov|premium", v, re.I)
            and not re.search(r"moto|materia|caminh|pesad|im[oó]ve|m[aá]quina", v, re.I)
            and (not re.search(r"sucata", v, re.I) or re.search(r"sinistrad", v, re.I))}
    cap = {}

    def on_req(r):
        if "coluna_esquerda_m_home.php" in r.url and "opcao=listar_lote" in (r.post_data or ""):
            cap["body"], cap["url"] = r.post_data, r.url
    page.on("request", on_req)
    scratch = ctx.new_page()
    brutos = []
    for lid, txt in alvo.items():
        cap.clear()
        page.goto(f"{base}index.php?leilao_pesquisa={lid}", wait_until="domcontentloaded", timeout=60000)
        for _ in range(20):
            if "body" in cap:
                break
            page.wait_for_timeout(1000)
        got = []
        if "body" in cap:
            for pag in range(0, 480, 8):      # "paginacao" é a posição do primeiro lote, de 8 em 8
                corpo = re.sub(r"paginacao=\d+", f"paginacao={pag}", cap["body"])
                corpo = re.sub(r"total_paginas=\d+", "total_paginas=99", corpo)
                r = page.evaluate(JS_FETCH, [cap["url"], {"method": "POST", "headers": {"content-type": "application/x-www-form-urlencoded; charset=UTF-8",
                                                          "x-requested-with": "XMLHttpRequest"}, "body": corpo}, "html"])
                scratch.set_content(f"<base href='{base}'>{r['txt']}", wait_until="domcontentloaded")
                novos_pg = [c for c in scratch.evaluate(JS_PALACIO) if c["lote_id"] and c["lote_id"] not in {g["lote_id"] for g in got}]
                if not novos_pg:
                    break
                got += novos_pg
                page.wait_for_timeout(2000)
        if not got:   # plano B: o que estiver renderizado na página
            try:
                page.wait_for_selector("article.resultado-lote-card", timeout=15000)
                got = page.evaluate(JS_PALACIO)
            except Exception:
                print(f"[palacio] leilão {lid} sem lotes visíveis")
        nome_leilao = (re.search(r"((?:Ve[ií]culos|Carros|Autom[oó]veis)[^|]*?)(?:\s+Leil[aã]o\s+\d|\s+\d+\s+ve[ií]culo|$)", txt, re.I) or [None, txt])[1].strip()
        nome_leilao = re.sub(r"\s+e\s+sucatas?\b", "", nome_leilao, flags=re.I)      # a situação de cada lote diz se é sucata
        print(f"[palacio] leilão {lid}: {len(got)} lotes · {txt[:110]}")
        brutos += [dict(c, leilao_txt=nome_leilao) for c in got]
        page.wait_for_timeout(1000)
    por_leilao = {}
    for c in brutos:
        n = next((re.sub(r"\D", "", x) for x in c["ids"] if x.lower().startswith("lote")), "")
        if n:
            por_leilao.setdefault(c["leilao"], [n, next((parse_dt(s) for s in c["dados"] if re.fullmatch(r"\d{2}/\d{2}/\d{2,4}", s)), "") or "9"])
    ordem = sorted(por_leilao, key=lambda k: por_leilao[k][1])       # primeiro os leilões mais próximos
    interessa = {c["lote_id"] for c in brutos if not PESADOS.search(c["modelo"]) and not MOTOS_MODELOS.search(c["modelo"])}
    est = json.loads(ESTADO_PATH.read_text()) if ESTADO_PATH.exists() else {}
    fora = set(est.get("palacio_fora", [])) & interessa      # já lidos e fora do filtro: não reabre
    precisa = lambda i: i in interessa and i not in fora and (db.get(f"palacio|{i}", {}).get("_ext") or {}).get("v") != 2
    cartoes, fichas = palacio_auditorio(ctx, [(k, por_leilao[k][0]) for k in ordem], precisa, CFG.get("palacio_minutos_fichas", 15))
    est["palacio_fora"] = sorted(fora | {i for i in fichas if f"palacio|{i}" not in db})
    ESTADO_PATH.write_text(json.dumps(est))
    for c in brutos:
        velho = db.get(f"palacio|{c['lote_id']}", {}).get("_ext") or {}
        e = {**velho, **(palacio_ficha(fichas[c["lote_id"]]) if c["lote_id"] in fichas else {})}
        k = c["cartao"] = cartoes.get(c["lote_id"]) or {}
        if k.get("fim"):
            e["hora"] = k["fim"][11:16]
        m = re.match(r"((?:19|20)\d{2})/((?:19|20)\d{2})", k.get("ano") or "")
        if m:
            e["ano_fab"], e["ano_mod"] = int(m[1]), int(m[2])
        if e:
            c["_ext"] = e
    print(f"[palacio] {len(fichas)} fichas novas, {len(cartoes)} cartões; ainda sem ficha: {sum(precisa(i) for i in interessa) - len(fichas)}")
    scratch.close()
    page.close()
    print(f"[palacio] {len(brutos)} lotes brutos em {len(alvo)} leilões de veículos")

    lotes = []
    for c in brutos:
        if not c["lote_id"]:
            continue
        modelo_txt = c["modelo"]
        if PESADOS.search(modelo_txt) or MOTOS_MODELOS.search(modelo_txt):
            continue
        partes = modelo_txt.split(" ", 1)
        marca = {"GM": "Chevrolet", "VW": "Volkswagen"}.get(partes[0].upper(), partes[0].title())
        modelo = partes[1].upper() if len(partes) > 1 else ""
        anos = next((re.search(r"(\d{4})/(\d{4})", s) for s in c["specs"] if re.search(r"\d{4}/\d{4}", s)), None)
        af, am = (int(anos.group(1)), int(anos.group(2))) if anos else (None, None)
        comb = next((s for s in c["specs"] if not re.search(r"\d{4}", s)), "")
        t = c["texto"]
        nl = re.search(r"([\d\.]+)\s*lances?\b", t)
        nl = int(num(nl.group(1)) or 0) if nl else 0
        vl = re.search(r"(?:ltimo lance|Lance atual|Lance inicial)\s*R\$\s*([\d\.,]+)", t, re.I)
        vl = num(vl.group(1)) if vl else None
        # com lances dados, o valor do cartão é o lance atual, mesmo quando o site escreve "Lance inicial"
        ult, ini = (vl, None) if nl or re.search(r"ltimo lance|Lance atual", t, re.I) else (None, vl)
        k = c.get("cartao") or {}
        if k.get("lance") and k["lance"] >= (ult or 0) and (k["com_lance"] or nl):
            ult, ini = k["lance"], None
        nl = max(nl, (c.get("_ext") or {}).get("n_lances") or 0)
        data = next((parse_dt(s) for s in c["dados"] if re.fullmatch(r"\d{2}/\d{2}/\d{2,4}", s)), None)
        local = next((s for s in c["dados"] if s and not re.search(r"\d|Leil[aã]o|visualiza", s)), "")
        lote_n = next((re.sub(r"\D", "", s) for s in c["ids"] if s.lower().startswith("lote")), "")
        ao_vivo = bool(re.search(r"ao vivo", t, re.I))
        lotes.append(lote_base(
            site="palacio", id=c["lote_id"],
            url=f"{base}auditorio_virtual/index.php?lote={c['leilao']}_{lote_n}" if lote_n else f"{base}index.php?leilao_pesquisa={c['leilao']}",
            titulo=f"{marca} {modelo}".strip(), marca=marca, modelo=modelo, ano_fab=af, ano_mod=am, combustivel=comb.title(),
            condicao=condicao_padrao(c["situacao"] + " " + c["leilao_txt"]) if re.search(r"monta|sinistr|batid|sucata", c["situacao"] + c["leilao_txt"], re.I) else "a_classificar",
            condicao_txt=f"{c['situacao']} · {c['leilao_txt']}".strip(" ·"),
            lance=ult, lance_tipo=f"Último lance ({nl})" if ult and nl else "Último lance" if ult else "Sem lance",
            lance_inicial=ini,
            status="ao_vivo" if ao_vivo else "aberto", status_txt=f"Leilão {c['leilao']} · lote {lote_n}",
            data_leilao=data, local=f"{local}/{PALACIO_UF[norm(local)]}" if norm(local) in PALACIO_UF else local, uf=PALACIO_UF.get(norm(local), ""), comitente=c["comitente"],
            leilao=c["leilao_txt"], fotos=[urllib.parse.urljoin(base, c["img"])] if c["img"] else [], descricao=modelo_txt,
        ))
        if c.get("_ext"):
            lotes[-1]["_ext"] = c["_ext"]
    return lotes


# =================================================================== FILTRO
ALERTAS = [
    ("Incêndio", r"incendi|\bqueimad"),
    ("Dano estrutural", r"(?<!sem )(?<!sem avarias e )danos? estrutura|longarina[^/.]{0,30}(?:danif|amass|cortad|reparad|avaria)|long (?:diant|tras|dia)"),
    ("Não funciona", r"(?:veiculo|motor) nao funciona|nao funcionando na entrada|(?<!do )\bmotor(?::| com)? ?(?:danificad|avariad|quebrad|desmontad|fundid|travad|sucata|defeito|queimando oleo)"),
    ("Chassi remarcado", r"\bremarcados?\b|remarcacao (?:do |- ?)chassi"),
    ("Pode faltar peça", r"falta(?:r|ndo) pecas|ausencia de pecas"),
    ("Circulação vedada", r"circul\w*\.? (?:vedada|proibida)"),
    ("Sem motor ou câmbio", r"(?<!motor: )(?:sem|falta(?:ndo)?|ausencia de) (?:o )?(?:motor|cambio)\b|(?:motor|cambio): ausente"),
    ("Airbag danificado", r"air ?bags?[^/.]{0,40}(?:danific|acionad|deflag|estourad|avariad)|(?:sem|faltando) air ?bag"),
    ("Câmbio com defeito", r"cambio(?::| com)?[^/.,]{0,12}(?:danificad|avariad|quebrad|defeito)|nao engata"),
    ("Sem chave", r"\bsem (?:a )?chave"),
    ("Recall pendente", r"recall pendente"),
    ("Multa ou débito em aberto", r"multas? em aberto|debitos? em aberto(?!:? ?r\$ ?0,00)"),
]


def aplica_ext(l):
    """Junta ao lote o que só a página de detalhe informa e revisa condição e alertas com esse texto."""
    e = l.get("_ext") or {}
    for k in ("versao", "km", "combustivel", "func", "obs", "chave", "local_veiculo", "origem", "ano_mod", "ano_fab", "vaga", "cambio", "cor", "comitente", "valor_ref", "avarias", "itens"):
        if e.get(k) not in (None, ""):
            l[k] = e[k]
    if l["site"] == "palacio" and e.get("obs"):
        for k, v in palacio_versao(e["obs"], l["titulo"]).items():
            if k == "versao" or not e.get(k):
                l[k] = v
    if l["site"] == "palacio" and l.get("condicao") == "a_classificar" and re.search(r"bom estado|financiamento", norm(l.get("leilao"))) \
            and re.search(r"banco|consorcio|locadora|particular|empresa", norm(e.get("origem"))):
        l["condicao"] = "sem_sinistro"      # o texto do lote ainda pode mudar isso logo abaixo
    if len(e.get("fotos") or []) > len(l.get("fotos") or []):
        l["fotos"] = e["fotos"]
    if e.get("hora") and (l.get("data_leilao") or "").endswith("00:00"):
        l["data_leilao"] = l["data_leilao"][:10] + " " + e["hora"]
    if e.get("origem"):
        l["condicao_txt"] = (l.get("condicao_txt") or "").replace("Procedência a confirmar no site", "")
    m = re.search(r"([A-Z]{2})$", e.get("local_veiculo") or "")
    if m:
        l["uf_veiculo"] = m.group(1)
        if re.fullmatch(r"[A-Z]{2}", l.get("local") or ""):      # VIP: a listagem só diz o estado
            l["local"] = e["local_veiculo"]
    t = norm(" / ".join(str(l.get(k) or "") for k in ("condicao_txt", "descricao", "obs", "dano", "tipo_perda", "origem")))
    if l.get("condicao") in ("sem_sinistro", "a_classificar"):
        for cond, rx in (("grande_monta", r"\bgrande monta"), ("media_monta", r"\bmedia monta"), ("pequena_monta", r"\bpequena monta"),
                         ("sinistro", r"recuperad\w+ (?:de )?sinistro|\bsinistrad")):
            if re.search(rx, t):
                l["condicao"] = cond
                break
    if e.get("condicao"):
        l["condicao"] = e["condicao"]
    # VIP: "Patrimônio (Conservado)" de locadora que não funciona pode ser carro destruído. O texto não prova que não houve sinistro
    if l["site"] == "vip" and l.get("condicao") == "sem_sinistro" and norm(e.get("origem")).startswith("patrimonio") and norm(e.get("func")).startswith("nao func"):
        l["condicao"] = "a_classificar"
    t += " / " + norm(l.get("func"))
    l["alertas"] = [nome for nome, rx in ALERTAS if re.search(rx, t)]
    # a condição é a do documento; a batida vem no campo de dano. As duas coisas precisam aparecer
    if l.get("condicao") in ("sem_sinistro", "a_classificar", "apreendido", "sinistro") and re.search(r"frontal|lateral|traseir|todos os lados|capot|colis|suspensao|teto|inferior", norm(l.get("dano"))):
        l["alertas"].insert(0, "Carro batido")
    if l.get("chave") is False and "Sem chave" not in l["alertas"]:
        l["alertas"].append("Sem chave")


SO_MOTO = re.compile(r"^(?:yamaha|bajaj|jtz|haojue|shineray|traxx|wuyang|dafra|kawasaki|harley|triumph|royal|kasinski|sundown|voltz|avelloz|ducati|ktm|zontes|sr|muuv)\b|"
                     r"^honda (?:pop|cb ?\d|cbr|cbx|cg|biz|nxr|nx|bros|pcx|xre|elite|adv|sh ?\d|lead|crf|xl|nc ?\d|hornet|c ?100)|"
                     r"^bmw (?:[gfrs] ?\d{3,4}|c ?\d{3})|^suzuki (?:gsx|gsr|burgman|intruder|v-?strom|yes|en ?125|dr)")


def passa_filtro(l):
    if SO_MOTO.search(norm(l.get("titulo"))):
        return False
    texto = norm(" ".join(str(l.get(k) or "") for k in ("titulo", "condicao_txt", "descricao", "dano", "tipo_perda", "obs")))
    if any(norm(p) in texto for p in CFG.get("excluir", [])):
        return False
    if l["condicao"] == "grande_monta":
        return False
    if l.get("ano_mod") and l["ano_mod"] < CFG.get("ano_min", 0):
        return False
    if l["site"] == "copart" and not l.get("data_leilao") and not l.get("valor_ref") and not l.get("lance") \
            and not CFG.get("copart_incluir_sem_data", False):
        return False   # carro recém-chegado no pátio: sem data, sem avaliação, sem classificação
    valor = l.get("lance") or l.get("lance_inicial")
    if valor:
        return CFG.get("lance_min", 0) <= valor <= CFG.get("lance_max", 10**9)
    ref_max = CFG.get("referencia_max_sem_lance", 0)
    if ref_max and l.get("valor_ref"):
        return l["valor_ref"] <= ref_max
    return True


def favorito(l):
    t = norm(l["titulo"] + " " + l.get("modelo", ""))
    return next((f for f in CFG.get("favoritos", []) if re.search(rf"\b{re.escape(norm(f))}\b", t)), "")


# =================================================================== MAIN
def main():
    db = {}
    if DB_PATH.exists():
        try:
            db = json.loads(DB_PATH.read_text(encoding="utf-8"))
        except Exception:
            db = {}
    vend = Vendidos()
    bot = Bot(AGORA)
    bot.processar(db)            # comandos recebidos desde a última rodada

    ok_sites, vistos, vistos_brutos, novos = set(), set(), set(), []
    COPART_MARTELOS.clear()
    limpa_martelos(db, vend)
    for r in db.values():      # VIP: "Usados" e "Seminovos" não querem dizer sem sinistro
        e = r.get("_ext") or {}
        if r["site"] == "vip" and e.get("v") == 3:      # fotos sem assinatura não abrem: tira, e a página é lida de novo se o lote ainda estiver ativo
            r["fotos"] = [f for f in r["fotos"] if f not in e["fotos"]]
            e["fotos"], e["condicao"] = [], vip_condicao(e["origem"], e["obs"])
        if r["site"] == "vip" and re.match(r"Seminovos|Usados|Sinistrados", r.get("condicao_txt") or ""):      # rótulo antigo, não era do carro
            r["condicao_txt"] = "" if e.get("origem") else "Procedência a confirmar no site"
        if r["site"] == "vip" and e.get("origem"):      # regra de classificação pode ter mudado
            r["condicao"] = e["condicao"] = vip_condicao(e["origem"], e.get("obs") or "")
        if r["site"] == "vip" and r.get("condicao") != "a_classificar" and not r.get("_ext"):
            r["condicao"] = "a_classificar"
    for v in vend.lista:
        if v["site"] == "vip" and v.get("confianca") != "alta":
            v["condicao"] = "a_classificar"
        elif v["site"] == "vip" and (db.get(f"vip|{v['id']}", {}).get("_ext") or {}).get("condicao"):
            v["condicao"] = db[f"vip|{v['id']}"]["_ext"]["condicao"]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(locale="pt-BR", user_agent=UA, viewport={"width": 1400, "height": 1000})
        for nome, fn in (("sodre_santoro", lambda: coletar_sodre(ctx, db)),
                         ("freitas", lambda: coletar_freitas(ctx, db)),
                         ("copart", lambda: coletar_copart(ctx, db)),
                         ("vip", lambda: coletar_vip(ctx, db)),
                         ("sold", lambda: coletar_sold(ctx, db)),
                         ("palacio", lambda: coletar_palacio(ctx, db))):
            if not na_hora(nome):
                continue
            try:
                lotes = fn()
            except Exception:
                print(f"[{nome}] FALHOU — mantendo dados anteriores deste site")
                traceback.print_exc()
                continue
            ok_sites.add(nome)
            n = 0
            for l in lotes:
                chave = f"{l['site']}|{l['id']}"
                vistos_brutos.add(chave)
                if not l.get("_ext") and db.get(chave, {}).get("_ext"):
                    l["_ext"] = db[chave]["_ext"]
                aplica_ext(l)
                dentro = passa_filtro(l)
                if not dentro and chave not in db:
                    continue
                if dentro:
                    n += 1
                    vistos.add(chave)
                    if chave not in db:
                        novos.append(chave)
                reg = db.get(chave, {"primeira_vez": HOJE, "historico_lance": []})
                hist = reg.get("historico_lance", [])
                antes = reg.get("status")
                for k in ("fipe", "fipe_desc", "fipe_tipo", "_fipe_versao_ok", "martelo", "_martelo_tentativas"):
                    if reg.get(k) is not None:
                        l.setdefault(k, reg.get(k))
                m = reg.get("martelo")
                if m:
                    if (l.get("data_leilao") or "") > m.get("visto", ""):       # voltou a leilão em outra data
                        l["anterior"] = {"valor": m.get("valor"), "situacao": m.get("situacao"), "data": m.get("visto", "")[:10]}
                        for k in ("martelo", "_martelo_tentativas", "_martelo_prox"):
                            l.pop(k, None)
                            reg.pop(k, None)
                    else:                                                       # o site ainda lista, mas já saiu o resultado
                        for k in ("status", "status_txt", "lance", "lance_tipo"):
                            l[k] = reg.get(k)
                        for k in ("condicao", "condicao_txt", "dano", "data_leilao", "valor_ref", "local", "uf"):      # de volta ao pátio, a Copart zera a ficha
                            if reg.get(k):
                                l[k] = reg[k]
                        if len(reg.get("fotos") or []) > len(l.get("fotos") or []):
                            l["fotos"] = reg["fotos"]
                        dentro = not reg.get("fora_filtro")
                if reg.get("versao") and not l.get("versao"):
                    l["versao"] = reg["versao"]
                reg.update(l)
                reg["historico_lance"] = hist
                reg["fora_filtro"] = not dentro      # continua sendo acompanhado mesmo acima do teto
                reg.pop("_reavaliar", None)
                if l["lance"] and (not hist or hist[-1][1] != l["lance"]):
                    hist.append([HOJE, l["lance"]])
                reg["ultima_vez"] = HOJE
                reg["favorito"] = favorito(l)
                if l["status"] == "encerrado" and antes and antes != "encerrado" and l.get("lance") and l["site"] not in ("copart", "sodre_santoro", "freitas", "vip", "sold") \
                        and "nao vendido" not in norm(l.get("status_txt")):
                    vend.registrar(reg, l["lance"], "último lance visto", HOJE[:10])
                db[chave] = reg
            print(f"[{nome}] {n} lotes no filtro")
        browser.close()

    palacio_resultados(db)

    # vendidos confirmados pelo site (Sodré)
    nv = sum(vend.registrar(l, l.get("lance"), "vendido (Sodré)", (l.get("data_leilao") or HOJE)[:10], "alta", "Vendido") for l in SODRE_VENDIDOS)
    nv += sum(vend.registrar(r, r["martelo"]["valor"], "resultado na página do lote", (r.get("data_leilao") or HOJE)[:10], "alta",
                             r["martelo"]["situacao"]) for r in COPART_MARTELOS)
    print(f"[mercado] {nv} vendidos novos registrados · {len(vend.lista)} no histórico")

    limite = (AGORA - dt.timedelta(days=CFG.get("dias_manter_encerrados", 5))).strftime("%Y-%m-%d %H:%M")
    for k in list(db):
        r = db[k]
        parcial_futuro = r["site"] in PARCIAIS and (r.get("data_leilao") or "9999") > HOJE
        if r["site"] == "palacio" and k not in vistos_brutos and r.get("status") != "encerrado" and (r.get("data_leilao") or "")[:10] == HOJE[:10]:
            r["status"], r["status_txt"], r["ultima_vez"] = "aguardando", "Leilão hoje, já saiu da lista do site", HOJE
            continue
        if r["site"] in ok_sites and k not in vistos_brutos and r.get("status") != "encerrado" and not parcial_futuro:
            r["status"] = "encerrado"
            r["status_txt"] = "Saiu da listagem do leiloeiro (encerrado)"
            # só vira preço de mercado se o lance estava sendo acompanhado até perto do fim
            if r.get("lance") and not r.pop("_reavaliar", None) and r["site"] not in ("copart", "sodre_santoro", "freitas", "vip", "sold"):   # esses três: vale o resultado oficial
                vend.registrar(r, r["lance"], "último lance visto", HOJE[:10])
        if r.get("status") == "encerrado" and (r.get("ultima_vez") or "") < limite:
            del db[k]

    print(f"[mercado] {vend.marca_voltou(db)} carros que tinham fechado voltaram a leilão: saem das medianas")
    enriquecer(db, vend)
    bot.avisar(db, [k for k in novos if k in db], CFG)

    DB_PATH.parent.mkdir(exist_ok=True)
    DB_PATH.write_text(json.dumps(db, ensure_ascii=False, indent=0), encoding="utf-8")
    vend.completa_fipe(db)
    vend.salvar()
    print(f"[fechados] {fechados.guardar(db, vend.lista)} fichas novas guardadas com fotos")
    bot.salvar()
    gerar_saidas(db, vend, bot.username)
    print(f"Sites OK: {sorted(ok_sites)} · {len(vistos)} lotes ativos no filtro · {len(novos)} novos · {len(db)} na base")


def enriquecer(db, vend):
    """FIPE (priorizando pequena/média monta e favoritos), comparáveis de mercado e calculadora."""
    # a FIPE informada pelo leiloeiro sempre vale mais que a nossa; a consulta à tabela é só para quem não informa
    for l in db.values():
        if l.get("valor_ref"):
            l["fipe"], l["fipe_tipo"] = round(l["valor_ref"]), "leiloeiro"
            l["fipe_desc"] = ("Calculada pela porcentagem da FIPE que o leiloeiro mostra no anúncio" if l["site"] == "vip" and not (l.get("_ext") or {}).get("valor_ref")
                              else "Informada pelo leiloeiro no lote")
    for v in vend.lista:
        r = db.get(f"{v['site']}|{v['id']}")
        if r and r.get("valor_ref"):
            v["fipe"] = round(r["valor_ref"])
    for l in db.values():
        aplica_ext(l)
    fipe = Fipe(CFG.get("fipe_chamadas_por_rodada", 600))
    prioridade = {"pequena_monta": 0, "media_monta": 0, "sinistro": 1, "a_classificar": 2, "sem_sinistro": 3}
    # primeiro quem não tem FIPE; depois quem tem só a antiga (sem tipo) ou aproximada e ganhou versão
    fila = sorted((l for l in db.values() if l.get("status") != "encerrado" and not l.get("fora_filtro")
                   and (not l.get("fipe") or not l.get("fipe_tipo") or (l.get("fipe_tipo") == "aproximada" and l.get("versao") and l.get("_fipe_versao_ok") != l.get("versao")))),
                  key=lambda l: (bool(l.get("fipe")), not l.get("favorito"), prioridade.get(l.get("condicao"), 4), l.get("data_leilao") or "9"))
    achou = exatas = 0
    for l in fila:
        if fipe.restantes <= 0:
            break
        v, desc, tipo = fipe.valor(l.get("marca"), l.get("modelo"), l.get("ano_mod"), l.get("versao") or "")
        if l.get("versao"):
            l["_fipe_versao_ok"] = l["versao"]   # guarda a versão usada; se mudar, consulta de novo
        if v:
            l["fipe"], l["fipe_desc"], l["fipe_tipo"] = v, desc, tipo
            achou += 1
            exatas += tipo == "exata"
    fipe.salvar()
    com = [l for l in db.values() if l.get("fipe") and l.get("status") != "encerrado"]
    print(f"[fipe] {achou} consultados nesta rodada ({exatas} exatas) · {len(com)} lotes ativos com FIPE, "
          f"{sum(1 for l in com if l.get('fipe_tipo') == 'leiloeiro')} do leiloeiro, {sum(1 for l in com if l.get('fipe_tipo') == 'exata')} exatas")
    # calibração por leiloeiro e condição: martelo/FIPE mediano, com pelo menos 10 fechamentos confiáveis
    import statistics
    grupos = {}
    for v in vend.lista:
        if v.get("confianca") == "alta" and v.get("fipe") and v.get("valor"):
            grupos.setdefault((v["site"], v.get("condicao")), []).append(v["valor"] / v["fipe"])
    calib = {k: (round(100 * statistics.median(x)), len(x)) for k, x in grupos.items() if len(x) >= CFG.get("calibracao_minimo", 10)}
    print("[mercado] calibração por leiloeiro: " + ", ".join(f"{k[0]}/{k[1]} {v[0]}% (n={v[1]})" for k, v in sorted(calib.items())))
    for l in db.values():
        l["mercado"] = vend.comparaveis(l)
        l["calc"] = estimar(l, CFG)
        # projeção do lance final: mediana de vendidos parecidos; sem histórico, % típico da FIPE pela condição
        if l.get("status") == "encerrado" or not l["calc"]:
            continue
        m, base = l["mercado"], l.get("valor_ref") or l.get("fipe")
        prov, fonte = None, ""
        if m and m.get("suficiente"):
            prov, fonte = m["mediana"], f"mediana de {m['n']} fechamentos parecidos (mesma condição, ano próximo)"
        elif base:
            cal = calib.get((l["site"], l.get("condicao")))
            if cal:
                pct, n = cal
                fonte = f"{pct}% da FIPE: mediana de {n} fechamentos {l.get('condicao', '').replace('_', ' ')} neste leiloeiro"
            else:
                pct = CFG.get("lance_provavel_pct_fipe", {}).get(l.get("condicao"), 40)
                fonte = f"{pct}% da FIPE, padrão para {l.get('condicao', '').replace('_', ' ')}"
            prov = base * pct / 100
        if prov:
            proj = dict(l)
            minimo = max(l.get("lance") or 0, l.get("lance_inicial") or 0)      # ninguém arremata abaixo do lance inicial
            if minimo > prov:
                fonte = "O lance atual ou inicial já passou da estimativa"
            proj["lance"] = max(prov, minimo)
            c2 = estimar(proj, CFG)
            if c2 and c2.get("margem") is not None:
                l["calc"].update(provavel_com_taxas=c2["com_taxas"], lance_provavel=round(proj["lance"]), lance_provavel_fonte=fonte,
                                 margem_provavel=c2["margem"], custo_provavel=c2["custo_total"])


def monta_paginas():
    """Põe o nome da marca (config.yaml) nas páginas."""
    logos = {f.stem: f.name for f in sorted((ROOT / "docs" / "marcas").glob("*.*")) if f.suffix in (".svg", ".png", ".webp")}
    for origem, destino in (("painel_template.html", "index.html"), ("marca_template.html", "marca.html")):
        if (ROOT / origem).exists():
            (ROOT / "docs" / destino).write_text((ROOT / origem).read_text(encoding="utf-8").replace("{{MARCA}}", CFG.get("marca") or "Leilões").replace('"{{LOGOS}}"', json.dumps(logos, ensure_ascii=False)), encoding="utf-8")


def gerar_saidas(db, vend, bot_user=""):
    docs = ROOT / "docs"
    docs.mkdir(exist_ok=True)
    fora = {"ultima_vez", "fora_filtro", "martelo", "marca", "leilao"}      # o painel não usa: menos peso para abrir
    linhas = []
    for r in db.values():
        if r.get("fora_filtro"):
            continue
        l = {k: v for k, v in r.items() if not k.startswith("_") and k not in fora and v not in (None, "", [])}
        l["grupo"] = chave_modelo(r.get("titulo"), r.get("versao"), r.get("marca"))
        l["tipo"] = tipo_modelo(l["grupo"])
        if r.get("status") == "encerrado":
            l.pop("mercado", None)
            l["fotos"] = (r.get("fotos") or [])[:6]
        linhas.append(l)
    meta = {"atualizado": HOJE, "bot": bot_user, "custos": CFG.get("custos", {}), "favoritos": CFG.get("favoritos", []), "marca": CFG.get("marca", ""), "lotes": linhas}
    (docs / "lotes.json").write_text(json.dumps(meta, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    import zlib
    painel = zlib.crc32((ROOT / "painel_template.html").read_bytes())
    (docs / "versao.json").write_text(json.dumps({"atualizado": HOJE, "painel": painel}))      # o painel aberto usa isto para avisar que há dados novos
    (docs / "mercado.json").write_text(json.dumps({"atualizado": HOJE, "f": vend.fechamentos()}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    cols = ["site", "status", "data_leilao", "titulo", "versao", "ano_fab", "ano_mod", "km", "condicao_txt", "dano",
            "lance", "lance_tipo", "lance_inicial", "valor_ref", "fipe", "custo_total", "margem", "local", "uf",
            "comitente", "favorito", "primeira_vez", "url"]
    with open(docs / "lotes.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", delimiter=";")
        w.writeheader()
        for r in sorted(linhas, key=lambda r: (r.get("data_leilao") or "9999")):
            w.writerow({**r, "custo_total": (r.get("calc") or {}).get("custo_total"), "margem": (r.get("calc") or {}).get("margem")})
    monta_paginas()


if __name__ == "__main__":
    main()
