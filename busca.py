"""Onde achar ofertas: página de ofertas do Mercado Livre e listagens por palavra-chave."""
import html
import re

import ml

URL = re.compile(r"https?://(?:produto\.|www\.)mercadolivre\.com\.br/[^\s\"'<>\\)]+")
OFERTAS = ["https://www.mercadolivre.com.br/ofertas",
           "https://www.mercadolivre.com.br/ofertas?page=2"]


def links_da_pagina(url, fonte, limite=40):
    """Acha links de produtos no HTML da página (mesmo com barras escapadas)."""
    r = ml.pegar(url)
    if r is None or r.status_code != 200:
        print("Página de busca indisponível:", getattr(r, "status_code", None), url[:60])
        return []
    t = html.unescape(r.text.replace("\\u002F", "/").replace("\\/", "/"))
    achados = {}
    for u in URL.findall(t):
        i = ml.id_de(u)
        if i and i not in achados and "/jm/" not in u and "click" not in u:
            achados[i] = {"id": i, "titulo": "", "preco": None, "original": None,
                          "imagem": "", "link": u.split("#")[0], "fonte": fonte}
    print(f"{len(achados)} produtos em {url[:55]}")
    return list(achados.values())[:limite]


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
