"""Nome padronizado de cada carro, só para agrupar (Mercado, favoritos, comparações).

O título original do leiloeiro nunca é alterado: aqui sai um par (marca, modelo) limpo.
  "Chev ONIX PLUS 10TMT"      -> ("Chevrolet", "Onix Plus")
  "I HYUNDAI IX35 2.0"        -> ("Hyundai", "ix35")        o "I/" do documento quer dizer importado
  "Volkswagen NOVO GOL TL"    -> ("Volkswagen", "Gol")
Motos, reboques, caminhões e ônibus devolvem None.
"""
import re
import unicodedata

MARCAS = {"chev": "Chevrolet", "chevrolet": "Chevrolet", "gm": "Chevrolet", "vw": "Volkswagen", "volkswagen": "Volkswagen", "mmc": "Mitsubishi",
          "mitsubishi": "Mitsubishi", "lr": "Land Rover", "caoachery": "Chery", "caoa": "Chery", "chery": "Chery", "citroen": "Citroën",
          "hyundai": "Hyundai", "fiat": "Fiat", "ford": "Ford", "renault": "Renault", "toyota": "Toyota", "honda": "Honda", "nissan": "Nissan",
          "peugeot": "Peugeot", "jeep": "Jeep", "kia": "Kia", "bmw": "BMW", "audi": "Audi", "volvo": "Volvo", "mini": "Mini", "suzuki": "Suzuki",
          "subaru": "Subaru", "lifan": "Lifan", "jac": "JAC", "byd": "BYD", "gwm": "GWM", "haval": "GWM", "dodge": "Dodge", "chrysler": "Chrysler", "ram": "RAM",
          "porsche": "Porsche", "jaguar": "Jaguar", "lexus": "Lexus", "troller": "Troller", "geely": "Geely", "omoda": "Omoda", "smart": "Smart",
          "effa": "Effa", "ssangyong": "SsangYong", "iveco": "Iveco", "gac": "GAC", "zeekr": "Zeekr"}
MOTO = re.compile(r"^(?:yamaha|bajaj|jtz|jta|haojue|shineray|traxx|wuyang|dafra|kawasaki|harley|triumph|royal|kasinski|sundown|voltz|avelloz|ducati|ktm|zontes|muuv)\b|"
                  r"^honda (?:pop|cb ?\d|cbr|cbx|cg|biz|nxr|nx|bros|pcx|xre|elite|adv|sh ?\d|lead|crf|xl|nc ?\d|hornet|c ?100)|"
                  r"^bmw (?:[gfrs] ?\d{3,4}|c ?\d{3})|^suzuki (?:gsx|gsr|burgman|intruder|v ?strom|yes|en ?125|dr)")
FORA = re.compile(r"^(?:sr|re|r|m|facchini|randon|scania|agrale|librelato|noma|guerra|marcopolo|comil)\b|\b(?:daily|tector|cargo \d{3,}|constellation|worker|delivery \d|onibus|caminhao|reboque)\b")

# (expressão sobre o nome já sem marca, nome do modelo). A primeira que bater vale.
REGRAS = [(re.compile(a), b) for a, b in [
    (r"^onix.*\bplus\b|^onix sedan", "Onix Plus"), (r"^onix", "Onix"), (r"^(?:classic|corsa classic)", "Classic"), (r"^s ?10", "S10"), (r"^corsa.*sed", "Corsa Sedan"),
    (r"^grand siena", "Grand Siena"), (r"^palio w|^weekend", "Palio Weekend"), (r"^500 ?x", "500X"), (r"^500 ?l", "500L"),
    (r"^(?:novo |nova )?gol\b", "Gol"), (r"^(?:novo )?voyage", "Voyage"), (r"^(?:nova )?saveiro", "Saveiro"), (r"^(?:novo )?fox\b", "Fox"), (r"^cross ?fox", "CrossFox"),
    (r"^space ?fox", "SpaceFox"), (r"^t ?cross", "T-Cross"), (r"^up\b", "up!"), (r"^(?:new )?beetle|^fusca", "Fusca / Beetle"), (r"^tiguan.*all", "Tiguan Allspace"),
    (r"^polo sed", "Polo Sedan"), (r"^polo", "Polo"), (r"^ka\b.*(?:\bsd\b|sedan)|^ka ?\+", "Ka Sedan"), (r"^ka\b", "Ka"),
    (r"^(?:new )?fiesta.*(?:\bsd\b|sed)", "Fiesta Sedan"), (r"^(?:new )?fiesta", "Fiesta"), (r"^eco ?sport", "EcoSport"), (r"^f ?250", "F-250"),
    (r"^hb20 ?s", "HB20S"), (r"^hb20 ?x", "HB20X"), (r"^hb20", "HB20"), (r"^santa ?fe", "Santa Fe"), (r"^hr ?v", "HR-V"), (r"^hr\b", "HR"), (r"^ix ?35", "ix35"), (r"^i ?30", "i30"), (r"^creta", "Creta"),
    (r"^(?:novo )?c3.*air", "C3 Aircross"), (r"^aircross", "Aircross"), (r"^c3.*pic", "C3 Picasso"), (r"^c3(?!0)", "C3"), (r"^c4 ?cac", "C4 Cactus"), (r"^c4 ?l\b|^c4 lou", "C4 Lounge"),
    (r"^c4.*pal", "C4 Pallas"), (r"^(?:grand )?c4.*pic|^grand c4", "C4 Picasso"), (r"^c4", "C4"), (r"^(?:xsara )?picasso", "Xsara Picasso"),
    (r"^sandero.*step", "Sandero Stepway"), (r"^sandero", "Sandero"), (r"^(?:duster )?oroch", "Oroch"), (r"^duster", "Duster"), (r"^k(?:an|)goo", "Kangoo"), (r"^megane ?gt|^megane grand", "Mégane Grand Tour"), (r"^megane", "Mégane"),
    (r"^cr ?v", "CR-V"), (r"^wr ?v", "WR-V"), (r"^zr ?v", "ZR-V"), (r"^(?:new )?city.*hatch", "City Hatch"), (r"^(?:new )?city", "City"), (r"^(?:new )?civic", "Civic"),
    (r"^c ?cross|^corolla cross", "Corolla Cross"), (r"^corolla", "Corolla"), (r"^hilux sw4|^sw4", "SW4"), (r"^hilux", "Hilux"), (r"^etios.*(?:\bsd\b|sed)", "Etios Sedan"), (r"^etios", "Etios"),
    (r"^yaris.*(?:\bsd\b|\bsa\b|sed)", "Yaris Sedan"), (r"^yaris", "Yaris"), (r"^rav ?4", "RAV4"),
    (r"^207.*pas", "207 Passion"), (r"^([1-7])\d\d ?i", "Série {}"), (r"^(\d{3,4})(?=[a-z ]|$)", None), (r"^grand livina", "Grand Livina"), (r"^livina", "Livina"), (r"^tiida.*sed", "Tiida Sedan"),
    (r"^l ?200", "L200"), (r"^pajero.*tr ?4", "Pajero TR4"), (r"^pajero.*sport", "Pajero Sport"), (r"^pajero", "Pajero"),
    (r"^(?:gcherokee|grand cherokee|cherokee)", "Grand Cherokee"), (r"^disc.*sport", "Discovery Sport"), (r"^disc", "Discovery"), (r"^(?:range rover )?evoque|^rr evoque", "Range Rover Evoque"), (r"^(?:range|rr)\b", "Range Rover"),
    (r"^tiggo ?(\d)", "Tiggo {}"), (r"^arrizo ?(\d)", "Arrizo {}"), (r"^haval h ?6|^h6", "Haval H6"), (r"^pt cruiser", "PT Cruiser"),
     (r"^cooper|^clubman|^countryman", "Cooper"),
    (r"^(x\d)", "{}"), (r"^([aq]\d)", "{}"), (r"^(xc ?\d\d|[vsc]\d\d)", "{}"), (r"^asx", "ASX"), (r"^(?:motors )?([jt] ?\d+)", "{}"), (r"^wrx", "WRX"), (r"^logan", "Logan"), (r"^clio.*sed", "Clio Sedan"),
]]


def limpa(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+]+", " ", s)).strip()


def nome_padrao(titulo, versao="", marca=""):
    t = limpa(titulo)
    for _ in range(2):
        t = re.sub(r"^(?:i|imp|importado) (?=[a-z])", "", t)
    if not t or MOTO.search(t) or MOTO.search(re.sub(r"^jta ", "", t)):
        return None
    w = t.split(" ")
    if re.match(r"(?:i )?(?:mercedes|m benz)", t):
        c = re.search(r"benz (gl[abces]|cl[as]|ml|sl[ck]?|[abcegs]) ?\d{2,3}", t)
        return ("Mercedes-Benz", "Classe " + c[1].upper()) if c else None
    elif w[0] == "land" or t.startswith("land rover"):
        mk, resto = "Land Rover", re.sub(r"^land rover ?", "", t)
    elif w[0] == "caoa":
        mk, resto = "Chery", re.sub(r"^caoa ?(?:chery ?)*", "", t)
    elif w[0] in MARCAS:
        mk, resto = MARCAS[w[0]], " ".join(w[1:])
        if resto.split(" ")[0:1] == [w[0]]:
            resto = " ".join(resto.split(" ")[1:])
    elif re.match(r"cherokee|gcherokee", t):
        mk, resto = "Jeep", t
    elif FORA.search(t) or t[0].isdigit() or limpa(marca) not in MARCAS:
        return None
    else:
        mk, resto = MARCAS[limpa(marca)], t
    if not resto or (mk not in ("Honda", "Hyundai") and FORA.search(resto + " ")) or (mk == "Volkswagen" and re.match(r"\d", resto)):
        return None
    alvo = resto + " " + limpa(versao) if re.match(r"onix|ka\b|sandero|c3|c4|etios|yaris|fiesta", resto) and re.search(
        r"\bplus\b(?! 1)|sedan|stepway|aircross|cactus|lounge|picasso", limpa(versao)) else resto
    for rx, nome in REGRAS:
        m = rx.search(alvo)
        if m:
            if nome is None:
                nome = m[1]
            elif "{}" in nome:
                nome = nome.format(m[1].replace(" ", "").upper())
            return mk, nome
    p = re.sub(r"\d.*$", "", resto.split(" ")[0]) or resto.split(" ")[0]
    return mk, p.upper() if len(p) <= 2 else p.capitalize()


def chave_modelo(titulo, versao="", marca=""):
    n = nome_padrao(titulo, versao, marca)
    return f"{n[0]}|{n[1]}" if n else ""
