"""Diagnóstico do Mercado Livre: seus parâmetros de afiliado e a leitura de páginas."""
import json
import os
import re
import sys
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlparse

import requests

UA = {"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36",
      "Accept-Language": "pt-BR,pt;q=0.9"}
CHAVES = ("matt_tool", "matt_word", "matt_source", "matt_campaign", "matt_medium")


class _Ld(HTMLParser):
    def __init__(self):
        super().__init__()
        self.blocos, self._on, self.titulo = [], False, ""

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


def abrir(url):
    try:
        return requests.get(url, headers=UA, timeout=30, allow_redirects=True)
    except Exception as e:
        print("Falha ao abrir:", type(e).__name__)
        return None


def params(url):
    qs = parse_qs(urlparse(url).query)
    return {k: qs[k][0] for k in CHAVES if k in qs}


def afiliado(link):
    print("=== 1) SEUS PARÂMETROS DE AFILIADO ===")
    r = abrir(link)
    if r is None:
        return
    print("Status:", r.status_code, "| passos no caminho:", len(r.history))
    for h in list(r.history) + [r]:
        achou = params(h.url)
        print(" -", urlparse(h.url).netloc + urlparse(h.url).path[:60], achou or "")
    final = params(r.url)
    for h in r.history:
        final = {**params(h.url), **final}
    print("PARÂMETROS ENCONTRADOS:", final or "nenhum (me avise)")
    print("\n=== 2) A PÁGINA DO PRODUTO É LEGÍVEL? ===")
    ld = _Ld()
    ld.feed(r.text)
    for b in ld.blocos:
        try:
            d = json.loads(b)
        except ValueError:
            continue
        for x in (d if isinstance(d, list) else [d]):
            if isinstance(x, dict) and x.get("@type") == "Product":
                of = x.get("offers") or {}
                of = of[0] if isinstance(of, list) and of else of
                print("Nome:", str(x.get("name"))[:80])
                print("Preço:", of.get("price") if isinstance(of, dict) else None,
                      "| moeda:", of.get("priceCurrency") if isinstance(of, dict) else None)
                return
    print("Sem dados de produto estruturados nessa página.")


def lista(url):
    print("\n=== 3) LEITURA DA LISTA/PÁGINA ===")
    r = abrir(url)
    if r is None:
        return
    t = r.text
    print("Status:", r.status_code, "| tamanho:", len(t), "| URL final:", r.url[:100])
    print("Imagens mlstatic:", len(set(re.findall(r"D_NQ_NP_[\w-]+", t))))
    ids = list(dict.fromkeys(re.findall(r"MLB-?\d{6,}", t)))
    print("Códigos MLB:", len(ids), ids[:8])
    print("Tem ld+json:", "ld+json" in t, "| __PRELOADED_STATE__:", "__PRELOADED_STATE__" in t,
          "| __NEXT_DATA__:", "__NEXT_DATA__" in t)
    for palavra in ("price", "discount", "coupon", "cupom"):
        m = re.search(palavra, t, re.I)
        if m:
            trecho = t[max(0, m.start() - 120): m.start() + 200]
            print(f"--- trecho com '{palavra}':", re.sub(r"\s+", " ", trecho))


if __name__ == "__main__":
    a = os.getenv("LINK_AFILIADO", "").strip()
    b = os.getenv("LINK_LISTA", "").strip()
    if a:
        afiliado(a)
    if b:
        lista(b)
    if not a and not b:
        print("Nenhum link informado.")
        sys.exit(1)
