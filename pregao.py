"""Observa um pregão ao vivo: consulta os lotes em ciclos e registra lance e situação ao longo do tempo."""
import json, os, re, time, datetime as dt
from playwright.sync_api import sync_playwright
BRT = dt.timezone(dt.timedelta(hours=-3))
IDS = [l.strip() for l in open("pregao_ids.txt") if l.strip()]
MIN = int(os.environ.get("MINUTOS", "100")); INTERVALO = int(os.environ.get("INTERVALO", "120"))
JS = r"""async (ids) => { const out = {};
  for (const id of ids) { try { const r = await fetch('/public/data/lotdetails/solr/' + id, {credentials:'include'}); out[id] = await r.text(); }
    catch(e) { out[id] = 'ERR ' + e; } await new Promise(r => setTimeout(r, 400)); } return out; }"""
fim = time.time() + MIN * 60; primeiro = True
with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    pg = b.new_context(locale="pt-BR", user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36").new_page()
    pg.goto("https://www.copart.com.br/lotSearchResults/?free=true&query=fiat", wait_until="domcontentloaded", timeout=60000); pg.wait_for_timeout(5000)
    while time.time() < fim:
        t = dt.datetime.now(BRT).strftime("%H:%M:%S"); res = pg.evaluate(JS, IDS)
        for i, txt in res.items():
            try:
                d = json.loads(txt).get("data", {}).get("lotDetails", {})
                if primeiro:
                    print("CAMPOS", json.dumps({k: v for k, v in d.items() if not isinstance(v, (list, dict))}, ensure_ascii=False)[:3000]); primeiro = False
                sel = {k: d.get(k) for k in ("ln", "hb", "cbid", "bnp", "dynamicLotDetails", "lotStatus", "lsts", "ad", "lotNumberStr", "aan", "ifs", "bndc", "currentBid", "sold", "saleStatus", "lsrc", "eTime", "laneNumber", "itemNumber", "gr") if k in d}
                print("OBS", t, i, json.dumps(sel, ensure_ascii=False)[:600])
            except Exception as e:
                print("OBS", t, i, "ERRO", txt[:150].replace("\n", " "))
        time.sleep(INTERVALO)
    b.close()
