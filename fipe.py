"""Consulta FIPE (API pública parallelum) com cache em disco e limite de chamadas por rodada."""
import json, re, time, unicodedata
from pathlib import Path
import requests

API = "https://parallelum.com.br/fipe/api/v1/carros"
CACHE_PATH = Path(__file__).parent / "data" / "fipe_cache.json"
ALIAS = {"vw": "volkswagen", "volks": "volkswagen", "gm": "chevrolet", "chev": "chevrolet", "chevrolet": "chevrolet",
         "mercedes": "mercedes-benz", "mb": "mercedes-benz", "kia motors": "kia", "caoachery": "caoa chery",
         "citroen": "citroen", "land rover": "land rover", "lr": "land rover", "ram": "ram"}


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s).strip()


def tokens(s):
    return [t for t in re.split(r"[^a-z0-9\.]+", norm(s)) if t and t not in ("de", "c", "p", "mec", "aut")]


def limpa_modelo(s):
    """Nomes abreviados dos leiloeiros: 'NOVO GOL 1.0L' -> 'gol 1.0'; 'COBALT 18A ELI' -> 'cobalt 1.8 eli'; 'TIGGO7' -> 'tiggo 7'."""
    s = re.sub(r"^(?:novo|nova|new)\s+", "", norm(s))
    s = re.sub(r"^([a-z]{4,})(\d{1,2})\b", r"\1 \2", s)          # tiggo7
    s = re.sub(r"^(\d{3})(?=[a-z]{2})", r"\1 ", s)                   # 307sd, 207passion
    s = re.sub(r"\b([1-6]\.\d)[a-z]{1,2}\b", r"\1", s)          # 1.0l, 1.4mt
    return re.sub(r"(?<=\s)([1-3])([0-9])(?:a|s|t|m|l|mt|at|sv|tsi)\b", r"\1.\2", s)   # 18a, 10s, 16t


class Fipe:
    def __init__(self, max_chamadas=300):
        self.cache = json.loads(CACHE_PATH.read_text(encoding="utf-8")) if CACHE_PATH.exists() else {}
        self.cache.setdefault("marcas", None)
        self.cache.setdefault("modelos", {})
        self.cache.setdefault("anos", {})
        self.cache.setdefault("precos", {})
        self.cache.setdefault("lotes", {})
        if self.cache.get("regra") != 2:      # regra de busca mudou: tenta de novo quem tinha ficado sem FIPE
            self.cache["lotes"] = {k: v for k, v in self.cache["lotes"].items() if v}
            self.cache["regra"] = 2
        self.restantes = max_chamadas
        self.s = requests.Session()
        self.inicio = time.time()

    def _get(self, url):
        if time.time() - self.inicio > 300:
            self.restantes = 0      # no máximo 5 minutos de FIPE por rodada
        if self.restantes <= 0:
            raise RuntimeError("limite FIPE da rodada")
        self.restantes -= 1
        for tentativa in range(3):
            r = self.s.get(url, timeout=20)
            if r.status_code == 429:
                time.sleep(5 * (tentativa + 1))
                continue
            r.raise_for_status()
            time.sleep(0.25)
            return r.json()
        self.restantes = 0          # o serviço pediu pausa: para por aqui e continua na próxima rodada
        print("[fipe] serviço pediu pausa (429), continuo na próxima rodada")
        raise RuntimeError("FIPE 429")

    def salvar(self):
        CACHE_PATH.parent.mkdir(exist_ok=True)
        CACHE_PATH.write_text(json.dumps(self.cache, ensure_ascii=False), encoding="utf-8")

    def _marca(self, marca):
        if not self.cache["marcas"]:
            self.cache["marcas"] = self._get(f"{API}/marcas")
        m = norm(marca)
        m = ALIAS.get(m, ALIAS.get(m.split(" ")[0], m))
        for x in self.cache["marcas"]:
            nome = norm(x["nome"])
            if nome == m or m in [p.strip() for p in nome.split("-")] or nome.endswith(m) or nome.startswith(m):
                return x["codigo"]
        return None

    def valor(self, marca, modelo, ano, versao=""):
        """Retorna (valor, descrição FIPE, tipo) — tipo 'exata' quando uma versão FIPE bate claramente
        com modelo/versão/motor do lote, 'aproximada' quando é a mediana das versões mais parecidas."""
        if not (marca and modelo and ano):
            return None, "dados insuficientes", ""
        chave = f"{norm(marca)}|{norm(modelo)}|{norm(versao)}|{ano}"
        if chave in self.cache["lotes"]:
            v = self.cache["lotes"][chave]
            return (v[0], v[1], v[2] if len(v) > 2 else "aproximada") if v else (None, "sem correspondência", "")
        try:
            cm = self._marca(marca)
            if not cm:
                self.cache["lotes"][chave] = None
                return None, "marca não encontrada", ""
            if str(cm) not in self.cache["modelos"]:
                self.cache["modelos"][str(cm)] = self._get(f"{API}/marcas/{cm}/modelos")["modelos"]
            mods = self.cache["modelos"][str(cm)]
            texto = limpa_modelo(modelo) + " " + re.sub(r"\b([1-6]\.\d)[a-z]{1,2}\b", r"\1", norm(versao))
            tk = tokens(texto)
            if not tk:
                self.cache["lotes"][chave] = None
                return None, "modelo vazio", ""
            base = tk[0]
            extras = set(tk[1:])
            mot = re.search(r"\b([1-6]\.[0-9])\b", texto)
            mot = mot.group(1) if mot else ""
            cands = []
            for m in mods:
                ft = tokens(m["nome"])
                if not ft or ft[0] != base:
                    continue
                score = sum(1 for t in extras if t in ft) + (2 if mot and mot in ft else 0)
                cands.append((score, -len(ft), m))
            if not cands:
                self.cache["lotes"][chave] = None
                return None, "modelo não encontrado", ""
            cands.sort(key=lambda c: (c[0], c[1]), reverse=True)
            melhor = cands[0][0]
            empatados = [c for c in cands if c[0] == melhor]
            exata = melhor >= 3 and len(empatados) == 1
            precos, nomes = [], []
            # as mais parecidas podem não existir nesse ano: segue descendo a lista (até 14) até achar as do ano certo
            nota = None
            for score, _, m in cands[:14]:
                if precos and (exata or len(precos) >= 3 or score != nota):
                    break
                ka = f"{cm}|{m['codigo']}"
                if ka not in self.cache["anos"]:
                    self.cache["anos"][ka] = self._get(f"{API}/marcas/{cm}/modelos/{m['codigo']}/anos")
                a = next((x for x in self.cache["anos"][ka] if str(x["codigo"]).startswith(str(ano))), None)
                if not a:
                    exata = False
                    continue
                nota = score
                kp = f"{ka}|{a['codigo']}"
                if kp not in self.cache["precos"]:
                    p = self._get(f"{API}/marcas/{cm}/modelos/{m['codigo']}/anos/{a['codigo']}")
                    self.cache["precos"][kp] = float(p["Valor"].replace("R$", "").replace(".", "").replace(",", ".").strip())
                precos.append(self.cache["precos"][kp])
                nomes.append(m["nome"])
            if not precos:
                self.cache["lotes"][chave] = None
                return None, "ano não encontrado", ""
            precos.sort()
            v = round(precos[len(precos) // 2])
            tipo = "exata" if exata else "aproximada"
            desc = nomes[0] if exata else f"{nomes[0]}" + (f" e mais {len(nomes) - 1} versão(ões) parecida(s)" if len(nomes) > 1 else "")
            self.cache["lotes"][chave] = [v, desc, tipo]
            return v, desc, tipo
        except RuntimeError as e:
            return None, str(e), ""
        except Exception as e:
            return None, f"erro FIPE: {e}", ""
