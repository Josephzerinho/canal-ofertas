"""Mercado Livre: parâmetros de afiliado, busca de ofertas e leitura de preços."""
import html
import json
import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urlparse

import requests

UA = {"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36",
      "Accept-Language": "pt-BR,pt;q=0.9"}
API = "https://api.mercadolibre.com"
ID_ML = re.compile(r"MLB-?(\d{6,})")


def pegar(url, **kw):
    try:
        return requests.get(url, headers=UA, timeout=30, allow_redirects=True, **kw)
    except Exception as e:
        print("Falha de conexão:", type(e).__name__)
        return None


def afiliado_params(link_semente):
    """Abre o seu link de afiliado e lê matt_tool / matt_word (também nos redirecionamentos)."""
    r = pegar(link_semente)
    achados = {}
    if r is not None:
        for h in list(r.history) + [r]:
            qs = parse_qs(urlparse(h.url).query)
            for k in ("matt_tool", "matt_word"):
                if k in qs:
                    achados[k] = qs[k][0]
    print("Parâmetros de afiliado:", achados or "NÃO ENCONTRADOS")
    return achados


def link_afiliado(permalink, params):
    return permalink.split("?")[0] + "?" + urlencode(params)


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def id_de(url):
    m = ID_ML.search(url or "")
    return "MLB" + m.group(1) if m else None


class _Ld(HTMLParser):
    def __init__(self):
        super().__init__()
        self.blocos, self._on = [], False

    def handle_starttag(self, tag, attrs):
        if tag == "script" and dict(attrs).get("type") == "application/ld+json":
            self._on = True
            self.blocos.append("")

    def handle_endtag(self, tag):
        if tag == "script":
            self._on = False

    def handle_data(self, data):
        if self._on:
            self.blocos[-1] += data


def produtos_ld(texto):
    ld = _Ld()
    ld.feed(texto)
    achados = []

    def visita(x):
        if isinstance(x, list):
            for i in x:
                visita(i)
        elif isinstance(x, dict):
            if x.get("@type") == "Product":
                achados.append(x)
            for v in x.values():
                if isinstance(v, (list, dict)):
                    visita(v)

    for b in ld.blocos:
        try:
            visita(json.loads(b))
        except ValueError:
            pass
    return achados


def _cand(p):
    of = p.get("offers") or {}
    of = of[0] if isinstance(of, list) and of else of
    of = of if isinstance(of, dict) else {}
    img = p.get("image")
    img = img[0] if isinstance(img, list) and img else img
    link = of.get("url") or p.get("url") or ""
    return {"id": id_de(link) or id_de(str(p.get("sku", ""))), "titulo": html.unescape(str(p.get("name", ""))),
            "preco": num(of.get("price")), "original": None, "imagem": img if isinstance(img, str) else "",
            "link": link}


def ler_pagina(url):
    """Lê uma página de produto: título, preço, preço 'antes' (se houver) e foto."""
    r = pegar(url)
    if r is None or r.status_code != 200:
        print("Página não abriu:", getattr(r, "status_code", None))
        return None
    if "charset" not in r.headers.get("content-type", "").lower():
        r.encoding = "utf-8"
    achados = produtos_ld(r.text)
    if not achados:
        return None
    c = _cand(achados[0])
    c["link"] = r.url
    c["id"] = c["id"] or id_de(r.url)
    m = re.search(r"Antes:\s*(\d[\d.]*)\s*reais(?:\s*com\s*(\d+)\s*centavos)?", r.text)
    if m:
        c["original"] = num(m.group(1).replace(".", "") + "." + (m.group(2) or "0"))
    return c


def buscar_api(q, limite=30):
    r = pegar(f"{API}/sites/MLB/search", params={"q": q, "limit": limite})
    if r is None or r.status_code != 200:
        print("API de busca indisponível:", getattr(r, "status_code", None))
        return None
    saida = []
    for it in r.json().get("results", []):
        saida.append({"id": it.get("id"), "titulo": it.get("title", ""),
                      "preco": num(it.get("price")), "original": num(it.get("original_price")),
                      "imagem": (it.get("thumbnail") or "").replace("http://", "https://"),
                      "link": it.get("permalink", "")})
    return saida


def buscar_listagem(q, desc_min):
    slug = re.sub(r"\s+", "-", q.strip().lower())
    r = pegar(f"https://lista.mercadolivre.com.br/{slug}_Discount_{desc_min}-100_NoIndex_True")
    if r is None or r.status_code != 200:
        print("Listagem indisponível:", getattr(r, "status_code", None))
        return []
    return [_cand(p) for p in produtos_ld(r.text)]


def enriquecer(c):
    """Completa preço, preço 'antes' e foto pelo item (API) ou pela página."""
    if c.get("id"):
        r = pegar(f"{API}/items/{c['id']}")
        if r is not None and r.status_code == 200:
            d = r.json()
            c["preco"] = num(d.get("price")) or c.get("preco")
            c["original"] = num(d.get("original_price")) or c.get("original")
            c["link"] = d.get("permalink") or c.get("link")
            fotos = d.get("pictures") or []
            if fotos:
                c["imagem"] = fotos[0].get("secure_url") or c.get("imagem")
            if d.get("available_quantity") == 0:
                c["preco"] = None
            return c
    p = ler_pagina(c["link"]) if c.get("link") else None
    if p:
        c.update({k: v for k, v in p.items() if v})
    return c
