"""Canal de ofertas: acha produtos com desconto, junta o cupom do dia e posta no Telegram."""
import html
import json
import os
import pathlib
import random
import sys
from datetime import datetime, timedelta, timezone

import requests

import ml

RAIZ = pathlib.Path(__file__).parent
HIST = RAIZ / "historico.json"
HOJE = datetime.now(timezone(timedelta(hours=-3))).date()


def ler(nome, padrao=""):
    f = RAIZ / nome
    return f.read_text(encoding="utf-8") if f.exists() else padrao


def historico():
    h = json.loads(ler("historico.json", "{}") or "{}")
    corte = str(HOJE - timedelta(days=20))
    return {k: v for k, v in h.items() if v >= corte}


def cupons():
    """Linhas de cupons.txt:  CODIGO;descrição;AAAA-MM-DD (data opcional)."""
    saida = []
    for linha in ler("cupons.txt").splitlines():
        p = [x.strip() for x in linha.split(";")]
        if len(p) < 2 or linha.strip().startswith("#"):
            continue
        if len(p) > 2 and p[2] and p[2] < str(HOJE):
            continue
        saida.append((p[0], p[1]))
    return saida[:2]


def fila(h):
    for linha in ler("fila.txt").splitlines():
        link = linha.strip()
        if link.startswith("http") and link not in h:
            c = ml.ler_pagina(link)
            if c:
                c["chave"], c["post"] = link, link
                return c
            print("Não consegui ler o item da fila:", link)
    return None


def melhor(cfg, h, params):
    if not params:
        print("Sem parâmetros de afiliado: não posto ofertas automáticas.")
        return None
    palavras = random.sample(cfg["palavras"], k=min(3, len(cfg["palavras"])))
    candidatos = []
    for q in palavras:
        achados = ml.buscar_api(q)
        if achados is None:
            achados = ml.buscar_listagem(q, cfg["desconto_minimo"])
        candidatos += [c for c in achados if c.get("id") and c["id"] not in h]
    candidatos = list({c["id"]: c for c in candidatos}.values())
    random.shuffle(candidatos)
    boas = []
    for c in candidatos[:25]:
        if c.get("original") is None:
            c = ml.enriquecer(c)
        if not c.get("preco") or c["preco"] > cfg["preco_maximo"]:
            continue
        orig = c.get("original")
        desc = round((1 - c["preco"] / orig) * 100) if orig and orig > c["preco"] else 0
        if desc >= cfg["desconto_minimo"] or (cfg["permitir_sem_desconto"] and not orig):
            c["desc"] = desc
            boas.append(c)
    print(f"{len(candidatos)} candidatos, {len(boas)} com desconto suficiente")
    if not boas:
        return None
    c = max(boas, key=lambda x: x["desc"])
    c["chave"], c["post"] = c["id"], ml.link_afiliado(c["link"], params)
    return c


def reais(v):
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def legenda(c, cps):
    titulo = html.escape(c["titulo"][:90])
    linhas = [f"🔥 <b>{titulo}</b>", ""]
    if c.get("preco"):
        preco = f"💰 <b>{reais(c['preco'])}</b>"
        if c.get("original") and c["original"] > c["preco"]:
            pct = round((1 - c["preco"] / c["original"]) * 100)
            preco += f"  (de {reais(c['original'])} • -{pct}%)"
        linhas.append(preco)
    for codigo, desc in cps:
        linhas.append(f"🎟 Cupom <code>{html.escape(codigo)}</code>: {html.escape(desc)}")
    linhas += ["", f'👉 <a href="{c["post"]}">Ver oferta</a>', "",
               "<i>(Anúncio) Preço e estoque podem mudar.</i>"]
    return "\n".join(linhas)[:1000]


def postar(c, texto):
    token, canal = os.getenv("TELEGRAM_BOT_TOKEN", ""), os.getenv("TELEGRAM_CANAL", "")
    if not canal.startswith("@") and not canal.lstrip("-").isdigit():
        canal = "@" + canal
    base = f"https://api.telegram.org/bot{token}"
    botao = {"inline_keyboard": [[{"text": "🛒 Ver oferta", "url": c["post"]}]]}
    fotos = [c.get("imagem", "")]
    if fotos[0].endswith("-I.jpg"):
        fotos.insert(0, fotos[0][:-6] + "-O.jpg")
    for foto in [f for f in fotos if f.startswith("http")]:
        d = requests.post(base + "/sendPhoto", timeout=30, json={
            "chat_id": canal, "photo": foto, "caption": texto, "parse_mode": "HTML",
            "reply_markup": botao}).json()
        if d.get("ok"):
            return True
        print("Foto recusada:", d.get("description"))
    d = requests.post(base + "/sendMessage", timeout=30, json={
        "chat_id": canal, "text": texto, "parse_mode": "HTML", "reply_markup": botao}).json()
    if not d.get("ok"):
        print("Telegram recusou:", d.get("description"))
    return bool(d.get("ok"))


def main():
    cfg = json.loads(ler("config.json"))
    h = historico()
    c = fila(h)
    if c is None:
        semente = ler("afiliado.txt").strip()
        c = melhor(cfg, h, ml.afiliado_params(semente) if semente else {})
    if c is None:
        print("Nada para postar agora.")
        return
    print("Postando:", c["titulo"][:60], "|", c.get("preco"), "| id", c["chave"])
    if postar(c, legenda(c, cupons())):
        h[c["chave"]] = str(HOJE)
        HIST.write_text(json.dumps(h, ensure_ascii=False, indent=1), encoding="utf-8")
        print("Postado.")
    else:
        sys.exit(1)


if __name__ == "__main__":
    main()
