"""
Histórico de valores de fechamento e comparação com carros parecidos.

Confiança de cada valor:
  alta  = valor do martelo lido na página do lote depois do pregão (ex.: Copart) ou venda confirmada pelo site
  baixa = último lance visto pelo robô antes do lote sair da listagem (pode estar abaixo do fechamento)
Só valores de confiança alta entram na mediana de "vendidos parecidos".
"""
import json, re, statistics, unicodedata
from pathlib import Path

from nomes import chave_modelo

PATH = Path(__file__).parent / "data" / "vendidos.json"
MIN_PARECIDOS = 3


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s).strip()


def modelo_base(l):
    tk = [t for t in re.split(r"[^a-z0-9]+", norm(l.get("modelo") or l.get("titulo"))) if t]
    return tk[0] if tk else ""


def motor(l):
    """Cilindrada ('1.0', '1.3', '2.0'...) achada no modelo, versão ou descrição."""
    txt = norm(" ".join(str(l.get(k) or "") for k in ("modelo", "versao", "titulo")))
    m = re.search(r"\b([1-6])[\.,]([0-9])\b", txt) or re.search(r"\b(1)0\s?mt\b|\b(1)0\s?at\b", txt)
    if not m:
        return ""
    g = [x for x in m.groups() if x]
    return f"{g[0]}.{g[1]}" if len(g) > 1 else f"{g[0]}.0"


def plausivel(v):
    """Rede de segurança: acima de 130% ou abaixo de 3% da FIPE é quase certamente erro de leitura, e não entra em nenhuma conta."""
    return not v.get("fipe") or 0.03 <= v["valor"] / v["fipe"] <= 1.3


class Vendidos:
    def __init__(self):
        self.lista = json.loads(PATH.read_text(encoding="utf-8")) if PATH.exists() else []
        for v in self.lista:
            v.setdefault("confianca", "alta" if "vendido" in norm(v.get("fonte")) or "martelo" in norm(v.get("fonte")) else "baixa")
            v.setdefault("motor", "")
            v["grupo"] = chave_modelo(v.get("titulo"), v.get("versao"), v.get("marca"))      # sempre refeito: a regra de nomes pode melhorar
        self.chaves = {f"{v['site']}|{v['id']}" for v in self.lista}

    def registrar(self, l, valor, fonte, data, confianca="baixa", situacao=""):
        chave = f"{l['site']}|{l['id']}"
        if not valor:
            return False
        velho = next((v for v in self.lista if v.get("voltou") and f"{v['site']}|{v['id']}" == chave), None) if chave in self.chaves else None
        if velho and data > velho["data"]:      # segundo leilão do mesmo carro: os dois resultados ficam guardados
            velho["id"] = f"{velho['id']}#{velho['data']}"
            self.chaves.discard(chave)
        if chave in self.chaves:
            # um valor de confiança alta substitui um de confiança baixa
            for v in self.lista:
                if f"{v['site']}|{v['id']}" == chave and v.get("confianca") == "baixa" and confianca == "alta":
                    v.update(valor=valor, fonte=fonte, data=data, confianca="alta", situacao=situacao)
                    return True
            return False
        self.chaves.add(chave)
        self.lista.append({
            "site": l["site"], "id": l["id"], "titulo": l.get("titulo"), "versao": l.get("versao"), "marca": l.get("marca"),
            "modelo": l.get("modelo"), "base": modelo_base(l), "motor": motor(l),
            "grupo": chave_modelo(l.get("titulo"), l.get("versao"), l.get("marca")), "ano": l.get("ano_mod") or l.get("ano_fab"),
            "km": l.get("km"), "condicao": l.get("condicao"), "dano": l.get("dano"), "uf": l.get("uf"), "valor": valor,
            "fipe": l.get("valor_ref") or l.get("fipe"), "fonte": fonte, "confianca": confianca, "situacao": situacao,
            "data": data, "url": l.get("url"), "nf": 1 if "Não funciona" in (l.get("alertas") or []) else 0,
        })
        return True

    def comparaveis(self, l):
        """Fechamentos de confiança alta do mesmo carro em condição parecida.
        Regras: mesma marca e modelo, mesmo motor quando os dois informam, ano até 1 de diferença,
        MESMA condição, km até 60% de diferença quando os dois informam."""
        grupo, ano = l.get("grupo") or chave_modelo(l.get("titulo"), l.get("versao"), l.get("marca")), l.get("ano_mod") or l.get("ano_fab")
        if not (grupo and ano):
            return None
        mot, km, cond = motor(l), l.get("km"), l.get("condicao")
        eu = f"{l['site']}|{l['id']}"
        xs = []
        for v in self.lista:
            if v.get("confianca") != "alta" or f"{v['site']}|{v['id']}" == eu:
                continue
            if v.get("grupo") != grupo or v.get("voltou") or not plausivel(v) or not v.get("ano") or abs(v["ano"] - ano) > 1:
                continue
            if v.get("condicao") != cond or bool(v.get("nf")) != ("Não funciona" in (l.get("alertas") or [])):      # carro que não anda vale bem menos
                continue
            if mot and v.get("motor") and v["motor"] != mot:
                continue
            if km and v.get("km") and max(km, v["km"]) > 0 and abs(km - v["km"]) / max(km, v["km"]) > 0.6:
                continue
            xs.append(v)
        if not xs:
            return None
        xs.sort(key=lambda v: v["data"], reverse=True)
        lista = [{k: v.get(k) for k in ("titulo", "versao", "ano", "km", "condicao", "valor", "fipe", "situacao", "data", "url", "site")} for v in xs[:8]]
        if len(xs) < MIN_PARECIDOS:
            return {"n": len(xs), "suficiente": False, "lista": lista}
        vals = sorted(v["valor"] for v in xs)
        pct = [100 * v["valor"] / v["fipe"] for v in xs if v.get("fipe")]
        return {"n": len(vals), "suficiente": True, "mediana": round(statistics.median(vals)), "min": round(vals[0]),
                "max": round(vals[-1]), "pct_fipe": round(statistics.median(pct)) if len(pct) >= 2 else None, "lista": lista}

    def salvar(self):
        PATH.parent.mkdir(exist_ok=True)
        PATH.write_text(json.dumps(self.lista, ensure_ascii=False), encoding="utf-8")

    def marca_voltou(self, db):
        """Carro que fechou e apareceu de novo com leilão mais à frente: aquele lance não virou venda.
        Sai das medianas e o lote novo ganha o aviso."""
        n = 0
        for v in self.lista:
            r = db.get(f"{v['site']}|{v['id']}")
            if not r or r.get("status") == "encerrado" or (r.get("data_leilao") or "")[:10] <= (v.get("data") or "9"):
                continue
            n += not v.get("voltou")
            v["voltou"] = r["data_leilao"][:10]
            r["anterior"] = {"valor": v["valor"], "situacao": v.get("situacao") or "", "data": v["data"]}
        return n

    def completa_fipe(self, db):
        """O valor final muitas vezes chega antes da consulta da FIPE: preenche depois, com a do próprio lote."""
        for v in self.lista:
            if not v.get("fipe"):
                l = db.get(f"{v['site']}|{v['id']}") or {}
                if l.get("valor_ref") or l.get("fipe"):
                    v["fipe"] = l.get("valor_ref") or l.get("fipe")

    def fechamentos(self):
        """Lista enxuta para a aba Mercado; o painel agrupa por modelo, ano, condição e leiloeiro.
        q=1: valor final confiável. q=0: último lance visto, não entra em nenhuma mediana."""
        out = []
        for v in sorted(self.lista, key=lambda v: v.get("data") or "", reverse=True):
            if not v.get("grupo"):
                continue
            x = {"g": v["grupo"], "t": v.get("titulo"), "v": v.get("versao"), "a": v.get("ano"), "k": v.get("km"), "c": v.get("condicao"), "p": round(v["valor"]),
                 "f": round(v["fipe"]) if v.get("fipe") else None, "s": v.get("situacao"), "d": v.get("data"), "u": v.get("url"), "l": v["site"],
                 "q": 1 if v.get("confianca") == "alta" and plausivel(v) and not v.get("voltou") else 0, "w": v.get("voltou")}
            out.append({k: y for k, y in x.items() if y not in (None, "")})
        return out
