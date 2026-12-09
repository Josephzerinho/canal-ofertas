"""Canal de ofertas: acha produtos com desconto, junta o cupom do dia e posta no Telegram."""
import json
import os
import pathlib
import random
import sys
from datetime import datetime, timedelta, timezone

import requests

import busca
import entrada
import ml
import shopee
import texto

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
    """Linhas de cupons.txt:  CODIGO;descrição;AAAA-MM-DD;link  (só as 2 primeiras são obrigatórias)."""
    saida = []
    for linha in ler("cupons.txt").splitlines():
        p = [x.strip() for x in linha.split(";")] + ["", "", ""]
        if linha.strip().startswith("#") or not (p[0] or p[3]):
            continue
        if p[2] and p[2] < str(HOJE):
            continue
        saida.append((p[0].replace("-", "") and p[0], p[1], p[3]))
    return saida[:2]


def fila(h):
    for linha in ler("fila.txt").splitlines():
        link = linha.strip()
        if link.startswith("http") and link not in h:
            if shopee.eh_link_shopee(link):
                c = shopee.ler_pagina(link)
                if c and not c.get("parcial"):
                    c["chave"], c["post"] = link, link
                    return c
                print("Shopee sem leitura automática; a aguardar dados manuais:", link)
                continue
            c = ml.ler_pagina(link)
            if c:
                c["chave"], c["post"] = link, link
                return c
            print("Não consegui ler o item da fila:", link)
    return None


def fila_shopee(h):
    """Fila manual Shopee: linhas 'titulo|preco|original|link' em fila_shopee.txt."""
    for linha in ler("fila_shopee.txt").splitlines():
        if not linha.strip() or linha.lstrip().startswith("#"):
            continue
        p = [x.strip() for x in linha.split("|")]
        if len(p) != 4:
            print("Linha inválida em fila_shopee.txt:", linha[:80])
            continue
        titulo, preco, original, link = p
        if link in h:
            continue
        try:
            preco_f = float(preco)
            orig_f = float(original) if original else None
        except ValueError:
            print("Linha inválida em fila_shopee.txt (preço):", linha[:80])
            continue
        c = {"id": link, "titulo": titulo, "preco": preco_f,
             "original": orig_f, "imagem": "", "link": link,
             "descricao": "", "parcial": False}
        c["chave"], c["post"] = link, link
        return c
    return None


def melhor(cfg, h, params):
    if not cfg.get("busca_automatica", False):
        print("Busca automática desligada (o Mercado Livre bloqueia a leitura pelo GitHub).")
        return None
    if not params:
        print("Sem parâmetros de afiliado: não posto ofertas automáticas.")
        return None
    palavras = random.sample(cfg["palavras"], k=min(2, len(cfg["palavras"])))
    achados = busca.candidatos(palavras, cfg["desconto_minimo"])
    unicos = list({c["id"]: c for c in achados if c["id"] not in h}.values())
    random.shuffle(unicos)
    boas = []
    for c in unicos[:20]:
        fonte = c["fonte"]
        c = ml.enriquecer(c)
        orig = c.get("original")
        print(f"  [{fonte}] {c.get('titulo', '')[:45]!r} preço={c.get('preco')} antes={orig}")
        if not c.get("preco") or c["preco"] > cfg["preco_maximo"]:
            continue
        desc = round((1 - c["preco"] / orig) * 100) if orig and orig > c["preco"] else 0
        confia = fonte == "ofertas" and cfg.get("aceitar_ofertas_ml", True)
        if desc >= cfg["desconto_minimo"] or (confia and not orig):
            c["desc"] = desc
            boas.append(c)
    print(f"{len(unicos)} produtos analisados, {len(boas)} servem")
    if not boas:
        return None
    c = max(boas, key=lambda x: x["desc"])
    c["chave"], c["post"] = c["id"], ml.link_afiliado(c["link"], params)
    return c


def postar(c, legenda):
    token, canal = os.getenv("TELEGRAM_BOT_TOKEN", ""), os.getenv("TELEGRAM_CANAL", "")
    if not canal.startswith("@") and not canal.lstrip("-").isdigit():
        canal = "@" + canal
    base = f"https://api.telegram.org/bot{token}"
    fotos = [c.get("imagem", "")]
    if fotos[0].endswith("-I.jpg"):
        fotos.insert(0, fotos[0][:-6] + "-O.jpg")
    for foto in [f for f in fotos if f.startswith("http")]:
        d = requests.post(base + "/sendPhoto", timeout=30, json={
            "chat_id": canal, "photo": foto, "caption": legenda, "parse_mode": "HTML"}).json()
        if d.get("ok"):
            return True
        print("Foto recusada:", d.get("description"))
    d = requests.post(base + "/sendMessage", timeout=30, json={
        "chat_id": canal, "text": legenda, "parse_mode": "HTML"}).json()
    if not d.get("ok"):
        print("Telegram recusou:", d.get("description"))
    return bool(d.get("ok"))


def main():
    cfg = json.loads(ler("config.json"))
    entrada.coletar()
    h = historico()
    c = fila(h)
    if c is None:
        c = fila_shopee(h)
    if c is None:
        semente = ler("afiliado.txt").strip()
        c = melhor(cfg, h, ml.afiliado_params(semente) if semente else {})
    if c is None:
        print("Nada para postar agora.")
        return
    print("Postando:", c["titulo"][:60], "|", c.get("preco"), "| id", c["chave"])
    gancho, destaques = texto.escrever(c["titulo"], c.get("descricao", ""))
    if postar(c, texto.legenda(c, cupons(), gancho, destaques)):
        h[c["chave"]] = str(HOJE)
        HIST.write_text(json.dumps(h, ensure_ascii=False, indent=1), encoding="utf-8")
        print("Postado.")
    else:
        sys.exit(1)


if __name__ == "__main__":
    main()
    
