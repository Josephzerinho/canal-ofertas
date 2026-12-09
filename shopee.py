"""Shopee: leitura de produto para o bot Achadinhos — VERSÃO DE TESTE, só local.

Análogo a `ml.py` (Mercado Livre) no repo canal-ofertas, mas para a Shopee.
NÃO subir ao GitHub sem ler o resultado do teste em `test_shopee.py`.

O QUE FOI TESTADO EM 09/12/2026 (deste VM, IP de datacenter, `requests`):
  1. Página de produto (`shopee.com.br/product/{shopid}/{itemid}`) — HTTP 200,
     mas o HTML é só o shell do app JS: sem `og:title`, sem `og:image`,
     sem ld+json, sem preço, sem `itemid` no texto. NADA para extrair.
  2. API pública `api/v4/item/get`, `api/v4/pdp/get_pc`, `api/v4/search/
     search_items` e `api/v2/item/get` — HTTP 403 em TODAS as variantes
     (UA desktop/mobile, headers de navegador, com/sem cookies de sessão):
     `{"error": 90309999}` — anti-bot da Shopee. Igual ao bloqueio do ML.
  3. Link curto `s.shopee.com.br/<código>` — HTTP 200. A página é um
     redirecionador JS (`var CONFIG={httpUrl:"https://shopee.com.br/
     opaanlp/{shopid}/{itemid}?...utm_medium=affiliates..."}`) e o
     `httpUrl` revela `shopid` e `itemid` do produto. ISTO FUNCIONA.
     Atenção: o link curto que resolve é o link DE OUTRO AFILIADO
     (veio de pesquisa na web). Ele serve SÓ para identificar o produto
     (shopid/itemid) — NUNCA para postar. O Zero gera o próprio link
     de afiliado a partir da URL canónica do produto.
  4. Promobit (agregador terceiro) — tem preço no HTML, mas o preço
     é de outra variação/vendedor e a oferta pode estar encerrada
     ("Promoção encerrada"). NÃO é fonte confiável para o link exato
     do Zero. Não usar como fonte automática.

CONCLUSÃO: com `requests` apenas, a Shopee NÃO devolve título, foto
nem preço do produto. A leitura automática no mesmo molde do ML
NÃO FUNCIONA a partir do GitHub Actions / IP de datacenter.
O que funciona e está implementado aqui:
  A. `resolver_link_curto()` — identifica o produto (shopid/itemid +
     URL canónica) a partir de qualquer link `s.shopee.com.br`.
  B. `ler_pagina()` — tenta as vias automáticas e devolve `None`
     com o motivo quando falham, OU um dicionário parcial só com
     `id`/`link` quando conseguiu identificar o produto.
  C. `parse_manual()` — fallback REALISTA: o Zero manda na DM do bot
     o link + título + preços (ex.: "De: R$ 121,00 / Por: R$ 33,88"),
     e o bot monta o post no formato do canal. É o mesmo esforço
     de mandar só o link, mais 2 linhas — e funciona hoje, sem API.
  D. `formatar_mensagem()` — mesmo formato do canal (foto + título +
     De/Por + % + link + `(Anúncio)`), compatível com `texto.legenda()`.

PLANO B (se um dia quiserem leitura 100% automática):
  1. Open API da Shopee (App ID + Secret) — hoje "não disponível"
     para a conta do Zero; tentar de novo depois de ter vendas.
  2. Sessão logada em PC/VPS BR + Playwright (navegador de verdade,
     não `requests`) — o JS carrega e a API responde; é o mesmo
     caminho que o ML exigiria. Custo: um servidor ligado.
  3. API paga (Apify/ScraperAPI e afins) — troca-se só `ler_pagina()`.
  4. NUNCA: usar link curto de outro afiliado como link do post
     (a comissão iria para outra pessoa).
"""
import html
import json
import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlencode, urlparse

import requests

UA = {"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36",
      "Accept-Language": "pt-BR,pt;q=0.9"}
API = "https://shopee.com.br/api/v4/item/get"

DOMINIOS = ("shopee.com.br", "s.shopee.com.br")


def pegar(url, **kw):
    try:
        return requests.get(url, headers=UA, timeout=30, allow_redirects=True, **kw)
    except Exception as e:
        print("Falha de conexão:", type(e).__name__)
        return None


def eh_link_shopee(url):
    """True para link de produto/afiliado da Shopee (curto ou canónico)."""
    try:
        host = urlparse(url or "").netloc.lower()
    except Exception:
        return False
    return host in DOMINIOS or host.endswith(".shopee.com.br")


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def reais(v):
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def preco_do_texto(t):
    """Lê 'R$ 1.234,56' ou 'R$ 33,88' de um texto. Devolve float ou None."""
    m = re.search(r"R\$\s*(\d[\d.]*)(?:,(\d{2}))?", t or "")
    return num(m.group(1).replace(".", "") + "." + (m.group(2) or "0")) if m else None


def ids_de(url):
    """Extrai (shopid, itemid) de URL canónica /opaanlp/ ou /product/."""
    m = re.search(r"(?:product|opaanlp)/(\d+)/(\d+)", url or "")
    return (m.group(1), m.group(2)) if m else (None, None)


def url_canonica(shopid, itemid):
    return f"https://shopee.com.br/product/{shopid}/{itemid}"


def resolver_link_curto(url):
    """Resolve um link curto s.shopee.com.br/<código>.

    A página devolvida é um redirecionador JS com
    `var CONFIG={httpUrl:"https://shopee.com.br/opaanlp/{shop}/{item}?..."}`
    Devolve {"shopid", "itemid", "url"} ou None se não conseguir.
    Isto identifica o produto — NÃO é o link a postar.
    """
    r = pegar(url)
    if r is None or r.status_code != 200:
        print("Link curto não abriu:", getattr(r, "status_code", None))
        return None
    m = re.search(r"opaanlp/(\d+)/(\d+)", r.text.replace("\\", ""))
    if not m:
        print("Link curto sem opaanlp no CONFIG — Shopee mudou o formato?")
        return None
    shopid, itemid = m.group(1), m.group(2)
    return {"shopid": shopid, "itemid": itemid,
            "id": f"{shopid}:{itemid}", "url": url_canonica(shopid, itemid)}


class _Pag(HTMLParser):
    """Mesma ideia do ml.py: meta tags + ld+json (a Shopee hoje não os serve)."""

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


def _tentar_api(shopid, itemid):
    """Tenta a API pública de item. Hoje devolve 403 (anti-bot, erro 90309999)."""
    r = pegar(API, params={"itemid": int(itemid), "shopid": int(shopid)})
    if r is None:
        return None, "sem conexão"
    if r.status_code == 403:
        return None, f"API 403 (anti-bot, erro 90309999) — {r.text[:80]}"
    if r.status_code != 200:
        return None, f"API HTTP {r.status_code}"
    try:
        d = r.json().get("data") or {}
    except ValueError:
        return None, "API devolveu texto que não é JSON"
    preco = num(d.get("price"))  # Shopee devolve preço x100000 em algumas versões
    if preco and preco > 10000:
        preco = preco / 100000
    return {"titulo": html.unescape(str(d.get("name", ""))),
            "preco": preco,
            "original": num(d.get("price_before_discount")) and
                        num(d.get("price_before_discount")) / 100000 or None,
            "imagem": (d.get("image") or ""),
            "descricao": ""}, "ok"


def ler_pagina(url):
    """Tenta ler um produto Shopee. Devolve dict no formato do ml.ler_pagina,
    ou dict parcial (só id/link) quando só conseguiu identificar o produto,
    ou None quando nem isso.

    Formato devolvido (igual ao do ML): {"id","titulo","preco","original",
    "imagem","link","descricao","parcial":bool,"motivo":str}
    """
    if not eh_link_shopee(url):
        return None
    shopid, itemid = ids_de(url)
    if not shopid and "s.shopee.com.br" in (urlparse(url).netloc or ""):
        resolvido = resolver_link_curto(url)
        if resolvido:
            shopid, itemid = resolvido["shopid"], resolvido["itemid"]
            url = resolvido["url"]
    if not shopid:
        print("Shopee: não consegui extrair shopid/itemid do link:", url[:80])
        return None

    # Via 1 — página HTML (meta/ld+json, como o ML faz). Hoje: shell JS vazio.
    r = pegar(url_canonica(shopid, itemid))
    titulo = imagem = ""
    if r is not None and r.status_code == 200:
        pg = _Pag()
        try:
            pg.feed(r.text)
        except Exception:
            pass
        titulo = html.unescape(pg.meta.get("og:title", "") or "")
        imagem = pg.meta.get("og:image", "") or ""
        if titulo and "Shopee" not in titulo:
            pass  # título real vindo da página (não acontece hoje)
        else:
            titulo = ""  # og:title genérico "Shopee Brasil | ..." não serve

    # Via 2 — API pública de item.
    dados_api, motivo_api = _tentar_api(shopid, itemid)
    if dados_api and dados_api.get("titulo") and dados_api.get("preco"):
        dados_api.update({"id": f"{shopid}:{itemid}",
                          "link": url_canonica(shopid, itemid),
                          "parcial": False, "motivo": ""})
        return dados_api

    # Nada automático funcionou — devolve parcial para o fallback manual.
    motivo = ("página é shell JS sem meta/preço; " + motivo_api)
    print(f"  [shopee] {shopid}:{itemid} — leitura automática falhou: {motivo}")
    return {"id": f"{shopid}:{itemid}", "titulo": titulo, "preco": None,
            "original": None, "imagem": imagem,
            "link": url_canonica(shopid, itemid), "descricao": "",
            "parcial": True, "motivo": motivo}


def parse_manual(texto):
    """Fallback manual: parse da mensagem que o Zero manda na DM do bot.

    Formato aceite (link obrigatório, resto opcional):
        <link shopee>
        Título do produto (uma linha, sem "R$")
        De: R$ 121,00
        Por: R$ 33,88
    Ou numa linha só: "<link> | Título | R$ 33,88 | R$ 121,00"
    Ou: link + uma linha "R$ 33,88" (só o preço atual).
    Devolve dict no formato do ler_pagina (parcial=False) ou None.
    """
    texto = (texto or "").strip()
    if not texto:
        return None
    links = [x.rstrip(".,)") for x in re.findall(r"https?://[^\s<>\"']+", texto)]
    link = next((x for x in links if eh_link_shopee(x)), None)
    if not link:
        return None
    shopid, itemid = ids_de(link)
    if not shopid and "s.shopee.com.br" in (urlparse(link).netloc or ""):
        resolvido = resolver_link_curto(link)
        if resolvido:
            shopid, itemid = resolvido["shopid"], resolvido["itemid"]
            link = resolvido["url"]
    resto = texto
    for x in links:
        resto = resto.replace(x, " ")
    # "De:" / "Por:" explícitos ganham sempre.
    m_de = re.search(r"[Dd]e:\s*R\$[^\n]+", resto)
    m_por = re.search(r"[Pp]or:\s*R\$[^\n]+", resto)
    original = preco_do_texto(m_de.group(0)) if m_de else None
    preco = preco_do_texto(m_por.group(0)) if m_por else None
    if preco is None:
        precos = [preco_do_texto(l) for l in resto.splitlines()]
        precos = [p for p in precos if p]
        if len(precos) >= 2:
            original, preco = max(precos), min(precos)
        elif precos:
            preco = precos[0]
    titulo = ""
    for linha in resto.splitlines():
        linha = linha.strip(" |-\t")
        if not linha or "R$" in linha or re.match(r"(?i)^(de|por)\s*:", linha):
            continue
        titulo = re.sub(r"\s+", " ", html.unescape(linha)).strip()
        break
    if not preco:
        return None
    if original and original <= preco:
        original = None
    return {"id": f"{shopid}:{itemid}" if shopid else link,
            "titulo": titulo, "preco": preco, "original": original,
            "imagem": "", "link": link, "descricao": "",
            "parcial": False, "motivo": ""}


def enriquecer(c):
    """Completa um dict parcial (só id/link) — hoje não há fonte automática,
    por isso devolve o dict como está. Fica aqui para o bot.py chamar
    da mesma forma que ml.enriquecer()."""
    return c


def formatar_mensagem(c, post=None):
    """Mesmo formato do canal (ver texto.legenda / ml_catalog.formatar_mensagem):
    foto + título + De/Por + % + link + (Anúncio). Devolve texto pronto."""
    linhas = [f"🔥 {c['titulo'][:120]}", ""]
    if c.get("preco"):
        if c.get("original") and c["original"] > c["preco"]:
            pct = round((1 - c["preco"] / c["original"]) * 100)
            linhas.append(f"💵 De {reais(c['original'])} por {reais(c['preco'])} (-{pct}%)")
        else:
            linhas.append(f"💵 Por {reais(c['preco'])}")
        linhas.append("")
    linhas += ["Link do Produto:", post or c.get("post") or c["link"], "", "(Anúncio)"]
    return "\n".join(linhas)[:1000]


# ---------------------------------------------------------------------------
# Como plugar no bot.py (NÃO aplicado — só documentado aqui para revisão):
#
#   import shopee
#   def fila(h):
#       for linha in ler("fila.txt").splitlines():
#           link = linha.strip()
#           if link.startswith("http") and link not in h:
#               if shopee.eh_link_shopee(link):
#                   c = shopee.ler_pagina(link)
#                   if c and not c.get("parcial"):
#                       c["chave"], c["post"] = link, link
#                       return c
#                   print("Shopee sem leitura automática; a aguardar dados manuais:", link)
#                   continue  # não quebra o ML: passa ao próximo link da fila
#               c = ml.ler_pagina(link)   # caminho ML, intocado
#               ...
#   E em entrada.coletar(): se a DM trouxer link Shopee + preços, usar
#   shopee.parse_manual(texto) e guardar "titulo|preco|original|link"
#   numa fila à parte (ex.: fila_shopee.txt) — o bot.py lê-a antes
#   de desistir. Sem isso, link Shopee na fila hoje NÃO posta.
# ---------------------------------------------------------------------------


if __name__ == "__main__":
    import sys
    for u in sys.argv[1:]:
        print(u, "->", json.dumps(ler_pagina(u), ensure_ascii=False)[:400])
