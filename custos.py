"""Estimativa de custo total, reforma e margem de um lote. É um norte, não um orçamento."""
import re, unicodedata

SUDESTE_SUL = {"RJ", "MG", "ES", "PR", "SC", "RS"}
CENTRO_OESTE = {"GO", "DF", "MT", "MS"}


def norm(s):
    return unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()


def regiao(uf):
    uf = (uf or "").upper()
    if uf == "SP":
        return "SP"
    if uf in SUDESTE_SUL:
        return "sudeste_sul"
    if uf in CENTRO_OESTE:
        return "centro_oeste"
    return "nordeste_norte" if uf else "SP"


def _v(s):
    return float(s.replace(".", "").replace(",", "."))


def taxas_do_lote(l, c):
    """Taxas cobradas pelo leiloeiro: (percentual sobre o lance, [[nome, percentual ou None, valor fixo ou None]], origem)."""
    t = (l.get("_ext") or {}).get("taxas")
    if t:
        itens = [["Comissão do leiloeiro", t.get("pct") or c.get("comissao_pct", 5), None]] + [[n, None, v] for n, v in t.get("itens", [])]
        return itens, t.get("origem", "site")
    if l.get("site") == "sodre_santoro" and "Comiss" in (l.get("taxas") or ""):
        itens = []
        for nome, val, pct in re.findall(r"(Comiss[aã]o|Dep[oó]sito de Bens|Log[ií]stica e/ou Despachante|Outros D[eé]bitos)\s*:\s*(?:R\$\s*)?(?:([\d\.]+,\d{2})|([\d\.]+)\s*%)", l["taxas"], re.I):
            itens.append([nome, float(pct) if pct else None, _v(val) if val else None])
        return itens, "site"
    fixo = c.get("patio_por_site", {}).get(l.get("site"), c.get("patio_padrao", 1500))
    return [["Comissão do leiloeiro", c.get("comissao_pct", 5), None], ["Pátio e despesas", None, fixo]], "estimada"


def estimar(l, cfg):
    c = cfg.get("custos", {})
    lance = l.get("lance") or l.get("lance_inicial")
    cond = l.get("condicao") or "a_classificar"
    base_valor = l.get("valor_ref") or l.get("fipe")
    out = {}
    if not lance:
        return None

    itens, origem = taxas_do_lote(l, c)
    pct_total = sum(p for _, p, _ in itens if p)
    comissao = lance * pct_total / 100
    patio = sum(v for _, _, v in itens if v)
    logistica_leiloeiro = 0
    documentacao = c.get("documentacao", 1200)
    frete = c.get("frete_por_regiao", {}).get(regiao(l.get("uf_veiculo") or l.get("uf")), 1500)

    # reforma: % do valor do carro conforme a condição, ajustado pelo tipo de dano, com piso
    # "sem sinistro" com dano estrutural anotado pelo leiloeiro não é reforma de 1 a 4%: usa a faixa de sinistro
    cr = "media_monta" if "Carro batido" in (l.get("alertas") or []) and cond in ("sem_sinistro", "a_classificar", "apreendido") else cond
    cr = "sinistro" if "Dano estrutural" in (l.get("alertas") or []) and cond in ("sem_sinistro", "a_classificar", "pequena_monta") else cr
    faixa = c.get("reforma_pct_fipe", {}).get(cr, [5, 25])
    piso = c.get("reforma_minima", {}).get(cr, 1000)
    fator_dano = 1.0
    dano = norm(l.get("dano"))
    for chave, f in c.get("dano_fator", {}).items():
        if norm(chave) in dano:
            fator_dano = f
            break
    if "Incêndio" in (l.get("alertas") or []):
        fator_dano = max(fator_dano, c.get("dano_fator", {}).get("incendiado", 2.0))
    ref = base_valor or lance * 2.5
    ref_lo = max(piso, ref * faixa[0] / 100 * fator_dano)
    ref_hi = max(piso * 1.5, ref * faixa[1] / 100 * fator_dano)
    al = l.get("alertas") or []
    for nome, chave in (("Não funciona", "motor_pct_fipe"), ("Sem motor ou câmbio", "motor_pct_fipe"), ("Câmbio com defeito", "motor_pct_fipe"), ("Pode faltar peça", "pecas_pct_fipe")):
        if nome in al and not (nome in ("Sem motor ou câmbio", "Câmbio com defeito") and "Não funciona" in al):
            a, b = c.get(chave, [8, 20] if chave == "motor_pct_fipe" else [2, 6])
            ref_lo, ref_hi = ref_lo + ref * a / 100, ref_hi + ref * b / 100
    reforma_mid = (ref_lo + ref_hi) / 2

    fixos = comissao + patio + logistica_leiloeiro + documentacao + frete
    out.update(taxas_itens=[[n, p, round(v, 2) if v else None] for n, p, v in itens], taxas_origem=origem, taxas_pct=pct_total,
               com_taxas=round(lance + comissao + patio))
    out.update(comissao=round(comissao), patio=round(patio), logistica=round(logistica_leiloeiro),
               documentacao=round(documentacao), frete=round(frete), reforma_min=round(ref_lo), reforma_max=round(ref_hi),
               fator_dano=fator_dano, custo_total=round(lance + fixos + reforma_mid),
               custo_min=round(lance + fixos + ref_lo), custo_max=round(lance + fixos + ref_hi))

    if base_valor:
        fator = c.get("revenda_fator_fipe", {}).get(cond, 0.72)
        if "Chassi remarcado" in al:      # remarcado vale menos na revenda e muita seguradora recusa
            fator = round(fator * c.get("fator_chassi_remarcado", 0.8), 2)
        revenda = base_valor * fator
        out.update(revenda=round(revenda), revenda_fator=fator,
                   margem=round(revenda - out["custo_total"]),
                   margem_min=round(revenda - out["custo_max"]), margem_max=round(revenda - out["custo_min"]),
                   margem_pct=round(100 * (revenda - out["custo_total"]) / out["custo_total"], 1))
    return out
