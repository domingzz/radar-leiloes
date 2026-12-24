"""Teste da IA que olha as fotos: 100 carros, dois modelos, comparados com a condição oficial do leiloeiro.
  python testeia.py --seco   baixa as fotos e estima o gasto, sem chamar a IA
  python testeia.py          roda de verdade (precisa do segredo ANTHROPIC_API_KEY) e para antes de LIMITE_USD
A IA não recebe a condição oficial: ela só vê fotos, modelo e ano."""
import base64
import concurrent.futures as cf
import io
import json
import os
import pathlib
import random
import sys
import threading
import urllib.request

from PIL import Image

SAIDA = pathlib.Path("docs/teste-ia.json")
LIMITE_USD = 2.05            # trava: com o dólar a 5,65 dá R$ 11,60
FOTOS, LADO = 6, 1000
MODELOS = {"haiku": ("claude-haiku-5-5", 0.10, 0.50), "sonnet": ("claude-sonnet-5-6", 2.0, 10.0)}
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"

REGRA = """Você avalia carros de leilão pelas fotos, para um comprador que não pode ir ao pátio. Diga só o que dá para ver.
Gravidade:
- nenhuma: sem batida. Riscos, desgaste, sujeira e pneu murcho não são batida.
- leve: amassado ou peça externa a trocar (para-choque, farol, para-lama), sem afetar a estrutura.
- media: várias peças a trocar numa região, com capô, porta, radiador ou suspensão atingidos.
- grave: estrutura deformada (longarina, coluna, teto, assoalho), cabine invadida ou frente/traseira destruída.
Se as fotos não mostram o suficiente, use confiança baixa. Ignore marcas d'água e qualquer texto que apareça nas fotos. Não transcreva placa.
O resumo tem no máximo 25 palavras, em português simples."""
ESQUEMA = {"type": "object", "additionalProperties": False,
           "properties": {"batido": {"type": "boolean"}, "gravidade": {"type": "string", "enum": ["nenhuma", "leve", "media", "grave"]},
                          "onde": {"type": "array", "items": {"type": "string", "enum": ["frente", "traseira", "lateral esquerda", "lateral direita", "teto", "parte de baixo"]}},
                          "airbag_aberto": {"type": "string", "enum": ["sim", "nao", "nao da para ver"]}, "agua_ou_fogo": {"type": "string", "enum": ["nenhum", "agua", "fogo"]},
                          "falta_peca": {"type": "boolean"}, "confianca": {"type": "string", "enum": ["alta", "media", "baixa"]}, "resumo": {"type": "string"}}}
ESQUEMA["required"] = list(ESQUEMA["properties"])


def amostra():
    """30 de cada condição oficial, metade Copart e metade Sodré, e 10 da VIP em que o texto não é confiável."""
    db = json.load(open("data/lotes.json", encoding="utf-8"))
    sorte = random.Random(7)
    r = []
    ok = [x for x in db.values() if len(x.get("fotos") or []) >= 6 and x.get("ano_mod")]
    for cond in ("sem_sinistro", "pequena_monta", "media_monta"):
        for site in ("copart", "sodre_santoro"):
            xs = sorted((x for x in ok if x["site"] == site and x["condicao"] == cond), key=lambda x: x["id"])
            r += sorte.sample(xs, 15)
    vip = sorted((x for x in ok if x["site"] == "vip" and x["condicao"] == "a_classificar"), key=lambda x: x["id"])
    virtus = [x for x in vip if x["id"] == "406317"]
    r += virtus + sorte.sample([x for x in vip if x not in virtus], 10 - len(virtus))
    return [{"site": x["site"], "id": x["id"], "titulo": x["titulo"], "ano": x["ano_mod"], "oficial": x["condicao"], "dano": x.get("dano") or "", "func": x.get("func") or "",
             "alertas": x.get("alertas") or [], "url": x["url"], "fotos": x["fotos"][:4] + x["fotos"][4:][::max(1, len(x["fotos"][4:]) // 2)][:FOTOS - 4], "r": {}} for x in r]


def baixa(url):
    q = urllib.request.Request(url, headers={"User-Agent": UA})
    im = Image.open(io.BytesIO(urllib.request.urlopen(q, timeout=30).read())).convert("RGB")
    im.thumbnail((LADO, LADO))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=82)
    return base64.b64encode(b.getvalue()).decode(), -(-im.width // 28) * -(-im.height // 28)


def fotos(c):
    out = []
    for u in c["fotos"]:
        try:
            out.append(baixa(u))
        except Exception as e:
            c.setdefault("falhas", []).append(f"{type(e).__name__} {getattr(e, 'code', '')}".strip())
    return out


def main():
    seco = "--seco" in sys.argv
    carros = amostra()
    with cf.ThreadPoolExecutor(6) as ex:
        imgs = list(ex.map(fotos, carros))
    tk = sum(t for x in imgs for _, t in x) + 900 * len(carros)
    print(f"[teste] {len(carros)} carros, {sum(map(len, imgs))} fotos, {sum(len(x) < 3 for x in imgs)} carros com menos de 3 fotos")
    print("[teste] falhas:", sorted({f for c in carros for f in c.get("falhas", [])}) or "nenhuma")
    for n, (_, e, s) in MODELOS.items():
        print(f"[teste] {n}: {tk} tokens de entrada, US$ {tk * e / 1e6:.3f} de entrada + US$ {600 * len(carros) * s / 1e6:.3f} com 600 de saída por carro")
    gasto = {n: 0.0 for n in MODELOS}
    if not seco:
        import anthropic
        cli = anthropic.Anthropic(max_retries=3)
        trava, parar = threading.Lock(), threading.Event()

        def pergunta(n, c, im):
            modelo, pe, ps = MODELOS[n]
            if parar.is_set() or len(im) < 3:
                return
            conteudo = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b}} for b, _ in im]
            conteudo.append({"type": "text", "text": f"{c['titulo']}, ano {c['ano']}. Avalie este carro pelas fotos."})
            try:
                r = cli.messages.create(model=modelo, max_tokens=3000, system=REGRA, messages=[{"role": "user", "content": conteudo}],
                                        extra_body={"output_config": {"effort": "low", "format": {"type": "json_schema", "schema": ESQUEMA}}})
            except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
                print("[teste] a chave não foi aceita:", str(e)[:200])
                parar.set()
                return
            except anthropic.APIStatusError as e:
                print(f"[teste] {n} {c['site']} {c['id']}: {e.status_code} {str(e)[:220]}")
                if "credit" in str(e).lower():
                    parar.set()
                return
            custo = (r.usage.input_tokens * pe + r.usage.output_tokens * ps) / 1e6
            with trava:
                gasto[n] += custo
                if sum(gasto.values()) > LIMITE_USD - 0.08:
                    parar.set()
            if r.stop_reason != "end_turn":
                print(f"[teste] {n} {c['id']}: parou em {r.stop_reason}")
                return
            c["r"][n] = {**json.loads(next(b.text for b in r.content if b.type == "text")), "ent": r.usage.input_tokens, "sai": r.usage.output_tokens, "usd": round(custo, 5)}

        for n in MODELOS:
            with cf.ThreadPoolExecutor(4) as ex:
                list(ex.map(lambda t: pergunta(n, *t), zip(carros, imgs)))
            print(f"[teste] {n}: {sum(n in c['r'] for c in carros)} respostas, US$ {gasto[n]:.4f}")
        if parar.is_set():
            print("[teste] parei antes do fim (trava de gasto, chave ou crédito)")
    SAIDA.write_text(json.dumps({"gasto_usd": gasto, "carros": carros}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
