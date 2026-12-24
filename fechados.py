"""Arquivo dos carros que fecharam: fotos e ficha ficam guardadas mesmo depois que o lote sai do painel.
Um arquivo por dia e leiloeiro em docs/fechados; o painel só baixa quando alguém abre o carro."""
import json
import pathlib

PASTA = pathlib.Path(__file__).resolve().parent / "docs" / "fechados"
CAMPOS = ("titulo", "versao", "ano_fab", "ano_mod", "km", "cor", "combustivel", "cambio", "condicao_txt", "dano", "tipo_perda", "origem", "avarias", "itens", "func", "chave",
          "vaga", "comitente", "local", "uf", "local_veiculo", "uf_veiculo", "obs", "taxas", "fipe_desc", "fipe_tipo", "valor_ref", "calc", "alertas", "primeira_vez")


def ficha(r, v):
    x = {k: r[k] for k in CAMPOS if r.get(k) not in (None, "", [])}
    x.update(lote=r["id"], fotos=(r.get("fotos") or [])[:8], condicao=v.get("condicao") or r.get("condicao"))
    if r.get("descricao"):
        x["descricao"] = r["descricao"][:500]
    if len(r.get("historico_lance") or []) > 1:
        x["historico_lance"] = r["historico_lance"][-12:]
    return x


def guardar(db, lista):
    """Acrescenta quem fechou e ainda está na base. Só troca uma ficha guardada por outra com mais fotos."""
    grupos = {}
    for v in lista:
        r = db.get(f"{v['site']}|{v['id']}")
        if r and not (v.get("voltou") and r.get("status") != "encerrado") and v.get("data") and v.get("url"):
            grupos.setdefault((v["data"], v["site"]), []).append((v, r))
    PASTA.mkdir(parents=True, exist_ok=True)
    novas = 0
    for (dia, site), xs in grupos.items():
        arq = PASTA / f"{dia}-{site}.json"
        d = json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else {}
        n = 0
        for v, r in xs:
            tem = d.get(v["url"])
            if tem and len(tem["fotos"]) >= len((r.get("fotos") or [])[:8]):
                continue
            d[v["url"]] = ficha(r, v)
            n += 1
        if n:
            arq.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            novas += n
    return novas
