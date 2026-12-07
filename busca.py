"""Onde achar ofertas: página de ofertas do Mercado Livre e listagens por palavra-chave."""
import html
import re
from urllib.parse import unquote

import requests

import ml

DESKTOP = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
           "Accept-Language": "pt-BR,pt;q=0.9"}
ITEM = re.compile(r"MLB-?(\d{8,})")
OFERTAS = ["https://www.mercadolivre.com.br/ofertas",
           "https://www.mercadolivre.com.br/ofertas?page=2"]


def abrir(url):
    """Tenta como celular e, se não achar nada, como computador."""
    saida = []
    r = ml.pegar(url)
    if r is not None:
        saida.append(r)
    try:
        saida.append(requests.get(url, headers=DESKTOP, timeout=30))
    except Exception as e:
        print("Falha (computador):", type(e).__name__)
    return saida


def ids_do_texto(t):
    t = html.unescape(t.replace("\\u002F", "/").replace("\\/", "/"))
    t = t + " " + unquote(t)  # links de clique trazem o endereço real codificado
    ordem = []
    for n in ITEM.findall(t):
        if n not in ordem:
            ordem.append(n)
    return ordem


def diag(r):
    t = r.text
    titulo = re.search(r"<title[^>]*>(.*?)</title>", t, re.S | re.I)
    corpo = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t))[:160]
    print(f"  [diag] status={r.status_code} bytes={len(t)} título={titulo.group(1).strip()[:70] if titulo else None!r}")
    print(f"  [diag] captcha={'captcha' in t.lower()} MLB={len(set(re.findall(r'MLB[0-9]+', t)))} início={corte(corpo)}")


def corte(s):
    return repr(s)


def links_da_pagina(url, fonte, limite=40):
    respostas = abrir(url)
    for r in respostas:
        ids = ids_do_texto(r.text) if r.status_code == 200 else []
        if ids:
            break
    else:
        print("0 produtos em", url[:55])
        for r in respostas[:2]:
            diag(r)
        return []
    print(f"{len(ids)} produtos em {url[:55]}")
    saida = []
    for n in ids[:limite]:
        if len(n) >= 9:
            link, i = f"https://produto.mercadolivre.com.br/MLB-{n}", "MLB" + n
        else:
            link, i = f"https://www.mercadolivre.com.br/p/MLB{n}", "MLB" + n
        saida.append({"id": i, "titulo": "", "preco": None, "original": None,
                      "imagem": "", "link": link, "fonte": fonte})
    return saida


def candidatos(palavras, desc_min):
    todos = []
    for u in OFERTAS:
        todos += links_da_pagina(u, "ofertas")
    for q in palavras:
        slug = re.sub(r"\s+", "-", q.strip().lower())
        todos += links_da_pagina(
            f"https://lista.mercadolivre.com.br/{slug}_Discount_{desc_min}-100_NoIndex_True",
            "busca", 20)
    return todos
