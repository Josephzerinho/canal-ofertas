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
ID_ML = re.compile(r"(MLBU?)-?(\d{6,})")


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
    return m.group(1) + m.group(2) if m else None


class _Pag(HTMLParser):
    def __init__(self):
        super().__init__()
        self.blocos, self.meta, self._on = [], {}, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            k = a.get("property") or a.get("name") or a.get("itemprop")
            if k and a.get("content"):
                self.meta.setdefault(k, a["content"])
        elif tag == "script" and a.get("type") == "application/ld+json":
            self._on = True
            self.blocos.append("")

    def handle_endtag(self, tag):
        if tag == "script":
            self._on = False

    def handle_data(self, data):
        if self._on:
            self.blocos[-1] += data


def produtos_ld(ld):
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


def limpar_titulo(t):
    t = html.unescape(t or "")
    t = re.sub(r"\s*[-–—|]\s*R\$\s*[\d.,]+.*$", "", t)
    return re.sub(r"\s*\|\s*Mercado Livre.*$", "", t).strip()


def preco_do_texto(t):
    m = re.search(r"R\$\s*(\d[\d.]*)(?:,(\d{2}))?", t or "")
    return num(m.group(1).replace(".", "") + "." + (m.group(2) or "0")) if m else None


ANTES = re.compile(r"Antes:\s*(\d[\d.]*)\s*reais(?:\s*(?:com|con)\s*(\d+)\s*centavos)?")
AGORA = re.compile(r"Agora:\s*(\d[\d.]*)\s*reais(?:\s*(?:com|con)\s*(\d+)\s*centavos)?")


def _reais(m):
    return num(m.group(1).replace(".", "") + "." + (m.group(2) or "0"))


def ler_pagina(url):
    """Lê uma página de produto: título, preço, preço 'antes' (se houver) e foto."""
    r = pegar(url)
    if r is None or r.status_code != 200:
        print("Página não abriu:", getattr(r, "status_code", None))
        return None
    if "charset" not in r.headers.get("content-type", "").lower():
        r.encoding = "utf-8"
    pg = _Pag()
    pg.feed(r.text)
    achados = produtos_ld(pg)
    c = _cand(achados[0]) if achados else {"id": None, "titulo": "", "preco": None,
                                            "original": None, "imagem": "", "link": ""}
    m = pg.meta
    c["titulo"] = limpar_titulo(c["titulo"] or m.get("og:title"))
    c["imagem"] = c["imagem"] or m.get("og:image", "")
    ld_preco = c["preco"]
    og_preco = preco_do_texto(m.get("og:title"))
    meta_preco = num(m.get("price") or m.get("product:price:amount"))
    c["link"], c["id"] = r.url, c["id"] or id_de(r.url)
    desc = (achados[0].get("description") if achados else "") or m.get("og:description") or ""
    c["descricao"] = re.sub(r"\s+", " ", html.unescape(str(desc))).strip()[:800]
    # "Antes" e "Agora" do mesmo bloco de preço = preço do produto principal da página
    antes = agora = None
    a = ANTES.search(r.text)
    if a:
        antes = _reais(a)
        g = AGORA.search(r.text, max(0, a.start() - 800), a.end() + 800)
        agora = _reais(g) if g else None
    preco = agora or og_preco or meta_preco or ld_preco
    if not preco:
        mm = re.search(r'"price"\s*:\s*"?([\d.]+)', r.text)
        preco = num(mm.group(1)) if mm else None
    c["preco"] = preco
    concorda = bool(og_preco and (not ld_preco or abs(ld_preco - og_preco) <= 0.01 * og_preco))
    c["original"] = antes if antes and preco and antes > preco and (agora or concorda) else None
    print(f"  [preço] agora={agora} og={og_preco} ld={ld_preco} antes={antes} -> usei {preco}")
    return c if c["titulo"] else None


def enriquecer(c):
    """Completa preço, preço 'antes' e foto lendo a página do produto."""
    p = ler_pagina(c["link"]) if c.get("link") else None
    if p:
        c.update({k: v for k, v in p.items() if v})
    return c
