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


def taxa_da_descricao(texto, rotulo):
    """Lê valores tipo 'Depósito de Bens: R$ 2.350,00' do texto de taxas do leiloeiro."""
    m = re.search(rotulo + r"[^:]*:\s*R?\$?\s*([\d\.]+,\d{2})", texto or "", re.I)
    return float(m.group(1).replace(".", "").replace(",", ".")) if m else None


def estimar(l, cfg):
    c = cfg.get("custos", {})
    lance = l.get("lance") or l.get("lance_inicial")
    cond = l.get("condicao") or "a_classificar"
    base_valor = l.get("valor_ref") or l.get("fipe")
    out = {}
    if not lance:
        return None

    comissao = lance * c.get("comissao_pct", 5) / 100
    patio = taxa_da_descricao(l.get("taxas"), r"Dep[oó]sito") or c.get("patio_padrao", 1500)
    logistica_leiloeiro = taxa_da_descricao(l.get("taxas"), r"Log[ií]stica") or 0
    documentacao = c.get("documentacao", 1200)
    frete = c.get("frete_por_regiao", {}).get(regiao(l.get("uf")), 1500)

    # reforma: % do valor do carro conforme a condição, ajustado pelo tipo de dano, com piso
    faixa = c.get("reforma_pct_fipe", {}).get(cond, [5, 25])
    piso = c.get("reforma_minima", {}).get(cond, 1000)
    fator_dano = 1.0
    dano = norm(l.get("dano"))
    for chave, f in c.get("dano_fator", {}).items():
        if norm(chave) in dano:
            fator_dano = f
            break
    ref = base_valor or lance * 2.5
    ref_lo = max(piso, ref * faixa[0] / 100 * fator_dano)
    ref_hi = max(piso * 1.5, ref * faixa[1] / 100 * fator_dano)
    reforma_mid = (ref_lo + ref_hi) / 2

    fixos = comissao + patio + logistica_leiloeiro + documentacao + frete
    out.update(comissao=round(comissao), patio=round(patio), logistica=round(logistica_leiloeiro),
               documentacao=round(documentacao), frete=round(frete), reforma_min=round(ref_lo), reforma_max=round(ref_hi),
               fator_dano=fator_dano, custo_total=round(lance + fixos + reforma_mid),
               custo_min=round(lance + fixos + ref_lo), custo_max=round(lance + fixos + ref_hi))

    if base_valor:
        fator = c.get("revenda_fator_fipe", {}).get(cond, 0.72)
        revenda = base_valor * fator
        out.update(revenda=round(revenda), revenda_fator=fator,
                   margem=round(revenda - out["custo_total"]),
                   margem_min=round(revenda - out["custo_max"]), margem_max=round(revenda - out["custo_min"]),
                   margem_pct=round(100 * (revenda - out["custo_total"]) / out["custo_total"], 1))
    return out
