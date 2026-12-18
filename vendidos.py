"""Histórico de lotes encerrados/vendidos e preço de comparação (mercado)."""
import json, re, statistics, unicodedata
from pathlib import Path

PATH = Path(__file__).parent / "data" / "vendidos.json"


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s).strip()


def modelo_base(l):
    tk = [t for t in re.split(r"[^a-z0-9]+", norm(l.get("modelo") or l.get("titulo"))) if t]
    return tk[0] if tk else ""


def grupo_cond(c):
    return "sem_sinistro" if c == "sem_sinistro" else "sinistrado"


class Vendidos:
    def __init__(self):
        self.lista = json.loads(PATH.read_text(encoding="utf-8")) if PATH.exists() else []
        self.chaves = {f"{v['site']}|{v['id']}" for v in self.lista}

    def registrar(self, l, valor, fonte, data):
        chave = f"{l['site']}|{l['id']}"
        if not valor or chave in self.chaves:
            return False
        self.chaves.add(chave)
        self.lista.append({
            "site": l["site"], "id": l["id"], "titulo": l.get("titulo"), "marca": l.get("marca"),
            "modelo": l.get("modelo"), "base": modelo_base(l), "ano": l.get("ano_mod") or l.get("ano_fab"),
            "km": l.get("km"), "condicao": l.get("condicao"), "uf": l.get("uf"), "valor": valor,
            "fipe": l.get("fipe") or l.get("valor_ref"), "fonte": fonte, "data": data, "url": l.get("url"),
        })
        return True

    def comparaveis(self, l):
        """Mediana do valor final de lotes parecidos: mesma marca e modelo-base, ano ±1, mesmo grupo de condição."""
        marca, base, ano = norm(l.get("marca")), modelo_base(l), l.get("ano_mod") or l.get("ano_fab")
        if not (base and ano):
            return None
        g = grupo_cond(l.get("condicao"))
        xs = [v for v in self.lista if v["base"] == base and norm(v.get("marca")) == marca and v.get("ano")
              and abs(v["ano"] - ano) <= 1 and grupo_cond(v.get("condicao")) == g and f"{v['site']}|{v['id']}" != f"{l['site']}|{l['id']}"]
        if len(xs) < 2:
            return None
        vals = sorted(v["valor"] for v in xs)
        pct = [100 * v["valor"] / v["fipe"] for v in xs if v.get("fipe")]
        return {"n": len(vals), "mediana": round(statistics.median(vals)), "min": round(vals[0]), "max": round(vals[-1]),
                "pct_fipe": round(statistics.median(pct)) if len(pct) >= 2 else None}

    def salvar(self):
        PATH.parent.mkdir(exist_ok=True)
        PATH.write_text(json.dumps(self.lista, ensure_ascii=False), encoding="utf-8")

    def resumo_mercado(self):
        """Agrupa por marca + modelo-base + ano + grupo de condição, para a aba Mercado."""
        grupos = {}
        for v in self.lista:
            k = (v.get("marca") or "", v["base"], v.get("ano"), grupo_cond(v.get("condicao")))
            grupos.setdefault(k, []).append(v)
        out = []
        for (marca, base, ano, g), xs in grupos.items():
            vals = sorted(x["valor"] for x in xs)
            pct = [100 * x["valor"] / x["fipe"] for x in xs if x.get("fipe")]
            out.append({"marca": marca, "modelo": base.upper(), "ano": ano, "grupo": g, "n": len(vals),
                        "mediana": round(statistics.median(vals)), "min": round(vals[0]), "max": round(vals[-1]),
                        "pct_fipe": round(statistics.median(pct)) if pct else None,
                        "ultimo": max(x["data"] for x in xs)})
        out.sort(key=lambda r: (-r["n"], r["marca"], r["modelo"]))
        return out
