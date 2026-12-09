"""Caixa de entrada: links que você manda para o bot no Telegram entram na fila."""
import os
import pathlib
import re

import requests

import shopee

RAIZ = pathlib.Path(__file__).parent
LINK = re.compile(r"https?://[^\s<>\"']+")


def _ler(nome):
    f = RAIZ / nome
    return f.read_text(encoding="utf-8").strip() if f.exists() else ""


def _responder(base, chat, texto):
    try:
        requests.post(base + "/sendMessage", json={"chat_id": chat, "text": texto}, timeout=30)
    except Exception as e:
        print("Resposta não enviada:", type(e).__name__)


def coletar():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        return
    base = f"https://api.telegram.org/bot{token}"
    offset = int(_ler("offset.txt") or 0)
    try:
        d = requests.get(base + "/getUpdates", params={"offset": offset, "timeout": 0},
                         timeout=30).json()
    except Exception as e:
        print("Entrada indisponível:", type(e).__name__)
        return
    if not d.get("ok"):
        print("Entrada recusada:", d.get("description"))
        return
    dono, fila = _ler("dono.txt"), (RAIZ / "fila.txt").read_text(encoding="utf-8") \
        if (RAIZ / "fila.txt").exists() else ""
    novos, proximo = [], offset
    print(f"Entrada: {len(d.get('result', []))} mensagem(ns) nova(s) no bot; "
          f"dono {'definido' if dono else 'ainda não definido'}")
    for u in d.get("result", []):
        proximo = max(proximo, u["update_id"] + 1)
        m = u.get("message") or {}
        if m.get("chat", {}).get("type") != "private":
            print("  ignorada: não veio de conversa privada com o bot")
            continue
        quem = str(m.get("from", {}).get("id", ""))
        texto = m.get("text") or m.get("caption") or ""
        if not dono and texto.strip().startswith("/start"):
            dono = quem
            (RAIZ / "dono.txt").write_text(dono, encoding="utf-8")
            _responder(base, m["chat"]["id"], "✅ Pronto! Agora me mande links de produto (use "
                       "Compartilhar no app do Mercado Livre) e eu coloco na fila de postagem.")
            continue
        if not dono or quem != dono:
            print("  ignorada: o dono ainda não mandou /start, ou não é o dono")
            continue
        # Shopee manual: link + título + De:/Por: -> fila_shopee.txt (não cai no fluxo ML).
        manual = shopee.parse_manual(texto)
        if manual and manual.get("titulo") and manual.get("preco"):
            arq_shopee = RAIZ / "fila_shopee.txt"
            conteudo_shopee = arq_shopee.read_text(encoding="utf-8") if arq_shopee.exists() else ""
            linha = (f"{manual['titulo'].replace('|', '/')}|{manual['preco']}|"
                     f"{manual['original'] or ''}|{manual['link']}")
            if manual["link"] in conteudo_shopee:
                _responder(base, m["chat"]["id"],
                           f"Já está na fila Shopee: {manual['titulo']}")
            else:
                with open(arq_shopee, "a", encoding="utf-8") as f:
                    f.write(("\n" if conteudo_shopee and not conteudo_shopee.endswith("\n") else "")
                            + linha + "\n")
                if manual.get("original"):
                    preco_txt = (f"De {shopee.reais(manual['original'])} "
                                 f"por {shopee.reais(manual['preco'])}")
                else:
                    preco_txt = f"Por {shopee.reais(manual['preco'])}"
                _responder(base, m["chat"]["id"],
                           f"✅ Shopee na fila: {manual['titulo']} — {preco_txt}")
                print("Shopee manual na fila:", manual["titulo"])
            continue
        links = [x.rstrip(".,)") for x in LINK.findall(texto)]
        achou = [x for x in dict.fromkeys(links) if x not in fila and x not in novos]
        novos += achou
        _responder(base, m["chat"]["id"], f"✅ {len(achou)} link(s) novo(s) na fila." if achou
                   else "Não achei nenhum link novo nessa mensagem.")
    if novos:
        with open(RAIZ / "fila.txt", "a", encoding="utf-8") as f:
            f.write(("\n" if fila and not fila.endswith("\n") else "") + "\n".join(novos) + "\n")
        print(len(novos), "link(s) novo(s) entraram na fila")
    (RAIZ / "offset.txt").write_text(str(proximo), encoding="utf-8")
    
