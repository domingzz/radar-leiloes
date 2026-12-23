"""
Alertas no Telegram. Sem servidor: a cada rodada o robô lê os comandos recebidos pelo bot
(getUpdates) e manda os avisos. O painel abre o bot com links t.me/<bot>?start=<comando>.

Comandos (vindos do painel ou digitados):
  s_<site>_<id>            seguir lote (avisa novo lance, véspera, encerramento)
  a_<site>_<id>_<valor>    seguir com preço-alvo (avisa quando o lance passar do valor)
  x_<site>_<id>            parar de seguir lote
  d_<site>_<AAAAMMDD>      seguir um dia de leilão inteiro (resumo na véspera e no dia)
  /lista                   o que você segue
  /novidades on|off        resumo de lotes novos dos favoritos com boa margem
  /parar                   para tudo
"""
import json, os, html, base64, hashlib
import datetime as dt
from pathlib import Path
import requests

PATH = Path(__file__).parent / "data" / "alertas.enc"   # criptografado: o repositório é público
SITE_COD = {"sd": "sodre_santoro", "fr": "freitas", "cp": "copart", "vp": "vip", "so": "sold", "pa": "palacio"}
COD_SITE = {v: k for k, v in SITE_COD.items()}
NOME_SITE = {"sodre_santoro": "Sodré Santoro", "freitas": "Freitas", "copart": "Copart", "vip": "VIP Leilões", "sold": "Sold", "palacio": "Palácio dos Leilões"}


def brl(v):
    return ("R$ " + f"{v:,.0f}".replace(",", ".")) if v else "—"


class Bot:
    def __init__(self, agora):
        self.token = os.environ.get("TELEGRAM_TOKEN", "").strip()
        self.ativo = bool(self.token)
        self.agora = agora
        self.st = {}
        if self.ativo and PATH.exists():
            try:
                self.st = json.loads(self._cripto().decrypt(PATH.read_bytes()))
            except Exception as e:
                print(f"[telegram] não consegui ler os alertas salvos ({e}); começando do zero")
        self.st.setdefault("offset", 0)
        self.st.setdefault("chats", {})
        self.username = ""
        self.enviados = 0

    # ------------------------------------------------------------ API
    def api(self, metodo, **dados):
        r = requests.post(f"https://api.telegram.org/bot{self.token}/{metodo}", json=dados, timeout=30)
        j = r.json()
        if not j.get("ok"):
            print(f"[telegram] {metodo} falhou: {j.get('description')}")
        return j

    def enviar(self, chat, texto, foto=None, url=None):
        if self.enviados >= 60:      # trava de segurança contra rajada
            return
        self.enviados += 1
        botoes = {"inline_keyboard": [[{"text": "Abrir lote", "url": url}]]} if url else None
        if foto:
            j = self.api("sendPhoto", chat_id=chat, photo=foto, caption=texto[:1000], parse_mode="HTML",
                         **({"reply_markup": botoes} if botoes else {}))
            if j.get("ok"):
                return
        self.api("sendMessage", chat_id=chat, text=texto[:4000], parse_mode="HTML", disable_web_page_preview=True,
                 **({"reply_markup": botoes} if botoes else {}))

    # ------------------------------------------------------------ comandos
    def chat(self, cid):
        return self.st["chats"].setdefault(str(cid), {"lotes": {}, "dias": {}, "novidades": True})

    def processar(self, db):
        if not self.ativo:
            return
        me = self.api("getMe")
        self.username = (me.get("result") or {}).get("username", "")
        ups = self.api("getUpdates", offset=self.st["offset"], timeout=0).get("result", [])
        for u in ups:
            self.st["offset"] = u["update_id"] + 1
            msg = u.get("message") or {}
            cid, txt = (msg.get("chat") or {}).get("id"), (msg.get("text") or "").strip()
            if not cid or not txt:
                continue
            c = self.chat(cid)
            arg = txt.split(" ", 1)[1].strip() if txt.startswith("/start ") else txt.lstrip("/")
            partes = arg.split("_")
            try:
                if txt in ("/start", "/ajuda", "/help"):
                    self.enviar(cid, "👋 <b>Olho no Lote</b>\nNo painel, toque em 🔔 <b>Seguir</b>, 🎯 <b>Alvo</b> ou 📅 <b>Seguir dia</b> "
                                     "que eu te aviso aqui.\n\n/lista — o que você segue\n/modelos onix fiorino — seus modelos, para avisar de lote novo com boa margem\n/novidades on|off — resumo de lotes novos dos favoritos\n/parar — para tudo")
                elif partes[0] in ("s", "a") and len(partes) >= 3 and partes[1] in SITE_COD:
                    chave = f"{SITE_COD[partes[1]]}|{partes[2]}"
                    alvo = float(partes[3]) if partes[0] == "a" and len(partes) > 3 else None
                    l = db.get(chave, {})
                    c["lotes"][chave] = {"alvo": alvo, "ult_lance": l.get("lance"), "ult_status": l.get("status"), "avisos": []}
                    t = f"🔔 Seguindo <b>{html.escape(l.get('titulo', chave))}</b>"
                    if l:
                        t += f"\nLance agora: {brl(l.get('lance') or l.get('lance_inicial'))} · leilão {fmt_data(l.get('data_leilao'))}"
                    if alvo:
                        t += f"\n🎯 Aviso quando passar de <b>{brl(alvo)}</b>"
                    self.enviar(cid, t)
                elif partes[0] == "x" and len(partes) >= 3 and partes[1] in SITE_COD:
                    c["lotes"].pop(f"{SITE_COD[partes[1]]}|{partes[2]}", None)
                    self.enviar(cid, "🔕 Parei de seguir esse lote.")
                elif partes[0] == "d" and len(partes) >= 3 and partes[1] in SITE_COD:
                    dia = f"{partes[2][:4]}-{partes[2][4:6]}-{partes[2][6:8]}"
                    c["dias"][f"{SITE_COD[partes[1]]}|{dia}"] = {"avisos": []}
                    self.enviar(cid, f"📅 Seguindo o leilão de <b>{NOME_SITE[SITE_COD[partes[1]]]}</b> em {dia[8:]}/{dia[5:7]}. "
                                     "Mando o resumo na véspera e no dia.")
                elif txt.startswith("/lista"):
                    linhas = [f"• {html.escape(db.get(k, {}).get('titulo', k))} — {brl(db.get(k, {}).get('lance'))}"
                              + (f" (alvo {brl(v['alvo'])})" if v.get("alvo") else "") for k, v in c["lotes"].items()]
                    linhas += [f"• 📅 {NOME_SITE.get(k.split('|')[0])} {k.split('|')[1][8:]}/{k.split('|')[1][5:7]}" for k in c["dias"]]
                    self.enviar(cid, "<b>Você segue:</b>\n" + ("\n".join(linhas) if linhas else "nada ainda"))
                elif txt.startswith("/modelos"):
                    resto = txt[len("/modelos"):].strip()
                    if resto:
                        c["modelos"] = [m.strip().lower() for m in resto.replace(",", " ").split() if m.strip()]
                    self.enviar(cid, "Seus modelos: " + (", ".join(c.get("modelos", [])) or "nenhum ainda") +
                                "\nPra trocar: /modelos onix fiorino renegade")
                elif txt.startswith("/novidades"):
                    c["novidades"] = "off" not in txt
                    self.enviar(cid, "Resumo de novidades " + ("ligado ✅" if c["novidades"] else "desligado"))
                elif txt.startswith("/parar"):
                    self.st["chats"].pop(str(cid), None)
                    self.enviar(cid, "Parei todos os avisos. Mande /start pra voltar.")
            except Exception as e:
                print(f"[telegram] comando '{txt}' falhou: {e}")

    # ------------------------------------------------------------ avisos
    def avisar(self, db, novos_chaves, cfg):
        if not self.ativo:
            return
        agora_s = self.agora.strftime("%Y-%m-%d %H:%M")
        for cid, c in list(self.st["chats"].items()):
            for chave, w in list(c["lotes"].items()):
                l = db.get(chave)
                if not l:
                    continue
                titulo = html.escape(l.get("titulo", ""))
                foto = (l.get("fotos") or [None])[0]
                lance = l.get("lance")
                if lance and lance != w.get("ult_lance"):
                    t = f"💸 <b>{titulo}</b>\nNovo lance: <b>{brl(lance)}</b> (antes {brl(w.get('ult_lance'))})"
                    if w.get("alvo") and lance > w["alvo"] and "alvo" not in w["avisos"]:
                        t = f"🚨 <b>{titulo}</b>\nPassou do seu alvo de {brl(w['alvo'])}: lance agora <b>{brl(lance)}</b>"
                        w["avisos"].append("alvo")
                    self.enviar(cid, t + rodape(l), None, l.get("url"))
                    w["ult_lance"] = lance
                h = horas_ate(l.get("data_leilao"), self.agora)
                if h is not None and l.get("status") != "encerrado":
                    for marca, lim in (("24h", 24), ("2h", 2)):
                        if 0 < h <= lim and marca not in w["avisos"]:
                            extra = ""
                            if w.get("alvo") and (lance or 0) <= w["alvo"]:
                                extra = f"\n🎯 Ainda abaixo do seu alvo ({brl(w['alvo'])})"
                            self.enviar(cid, f"⏰ <b>{titulo}</b>\nLeilão em {'menos de 2 horas' if lim == 2 else 'menos de 24h'}: "
                                             f"{fmt_data(l.get('data_leilao'))}\nLance: <b>{brl(lance or l.get('lance_inicial'))}</b>{extra}"
                                        + rodape(l), foto, l.get("url"))
                            w["avisos"] += ["24h", "2h"] if lim == 2 else ["24h"]
                            break
                if l.get("status") == "encerrado" and w.get("ult_status") != "encerrado":
                    self.enviar(cid, f"🏁 <b>{titulo}</b> encerrou.\nÚltimo lance visto: <b>{brl(lance)}</b>\n{html.escape(l.get('status_txt', ''))}",
                                None, l.get("url"))
                    c["lotes"].pop(chave, None)
                    continue
                w["ult_status"] = l.get("status")

            for chave_dia, w in list(c["dias"].items()):
                site, dia = chave_dia.split("|")
                lotes = [l for l in db.values() if l["site"] == site and (l.get("data_leilao") or "")[:10] == dia
                         and l.get("status") != "encerrado"]
                inicio = min((l["data_leilao"] for l in lotes), default=None)
                h = horas_ate(inicio, self.agora)
                if dia < agora_s[:10]:
                    c["dias"].pop(chave_dia, None)
                    continue
                for marca, lim in (("vespera", 24), ("dia", 3)):
                    if h is not None and 0 < h <= lim and marca not in w["avisos"]:
                        top = sorted(lotes, key=lambda l: -((l.get("calc") or {}).get("margem_provavel") or -1e9))[:12]
                        linhas = [f"• <a href=\"{l['url']}\">{html.escape(l['titulo'])}</a> {l.get('ano_mod') or ''} — "
                                  f"{brl(l.get('lance') or l.get('lance_inicial'))}"
                                  + (f" · margem provável ~{brl((l.get('calc') or {}).get('margem_provavel'))}" if (l.get('calc') or {}).get('margem_provavel') else "")
                                  for l in top]
                        self.enviar(cid, f"📅 <b>{NOME_SITE[site]} — {dia[8:]}/{dia[5:7]}</b> ({'amanhã' if marca == 'vespera' else 'hoje'}, "
                                         f"começa {inicio[11:16]})\n{len(lotes)} lotes no seu filtro. Melhores margens:\n" + "\n".join(linhas))
                        w["avisos"].append(marca)
                        break

            if c.get("novidades") and novos_chaves:
                mm = cfg.get("alertas", {}).get("margem_minima_novidade", 5000)
                meus = c.get("modelos") or []
                eh_meu = lambda l: (any(m in (l.get("titulo") or "").lower() for m in meus) if meus else bool(l.get("favorito")))
                bons = [db[k] for k in novos_chaves if k in db and eh_meu(db[k])
                        and ((db[k].get("calc") or {}).get("margem_provavel") or 0) >= mm]
                bons.sort(key=lambda l: -l["calc"]["margem_provavel"])
                for l in bons[:5]:
                    self.enviar(cid, f"🆕 <b>{html.escape(l['titulo'])}</b> {l.get('ano_mod') or ''}\n"
                                     f"Lance {brl(l.get('lance') or l.get('lance_inicial'))} · margem provável ~<b>{brl(l['calc']['margem_provavel'])}</b>"
                                + rodape(l), (l.get("fotos") or [None])[0], l.get("url"))
        print(f"[telegram] {len(self.st['chats'])} chat(s), {self.enviados} mensagem(ns) enviada(s)")

    def _cripto(self):
        from cryptography.fernet import Fernet
        chave = os.environ.get("ALERTAS_CHAVE") or self.token
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(chave.encode()).digest()))

    def salvar(self):
        if not self.ativo:
            return
        PATH.parent.mkdir(exist_ok=True)
        PATH.write_bytes(self._cripto().encrypt(json.dumps(self.st, ensure_ascii=False).encode()))


def horas_ate(s, agora):
    if not s:
        return None
    try:
        return (dt.datetime.strptime(s, "%Y-%m-%d %H:%M") - agora).total_seconds() / 3600
    except Exception:
        return None


def fmt_data(s):
    return f"{s[8:10]}/{s[5:7]} {s[11:16]}" if s else "sem data"


def rodape(l):
    return f"\n{NOME_SITE.get(l['site'], l['site'])} · {html.escape(l.get('local') or l.get('uf') or '')}"
