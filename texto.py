"""Texto do post: gancho e destaques (Gemini) e legenda no padrão do canal.

VERSÃO 2 (10/12/2026) — o que mudou em relação à v1:
- GANCHO FALLBACK LOCAL: se o Gemini falhar ou não houver
  GEMINI_API_KEY, escrever() agora usa gancho_local() em vez de
  devolver o post sem gancho (só título + preço, genérico).
  O gancho local NÃO inventa característica do produto e NÃO
  cita preço: é uma frase neutra de achadinho, escolhida de
  forma determinística a partir do título. Se há desconto
  verificado (original > preço), o gancho pode falar de
  desconto — nunca de um benefício que não foi confirmado.
- O resto (prompt do Gemini, formato da legenda) não mudou.

Nenhum token, senha ou ID real está neste arquivo.
"""
import hashlib
import html
import json
import os
import time

import requests

MODELOS = [m for m in (os.getenv("GEMINI_MODELO"), "gemini-3.5-flash-lite",
                       "gemini-3.8-flash", "gemini-3.5-flash") if m]

# Ganchos locais: frases neutras, sem inventar característica do
# produto e sem citar preço. Só falam de desconto quando o desconto
# foi verificado (original > preço, passado pelo bot).
_GANCHOS_COM_DESCONTO = [
    "OLHA ESSE DESCONTO 👀",
    "ACHADINHO COM DESCONTO DE VERDADE 🔥",
    "ESSE AQUI TÁ SAINDO MAIS BARATO 👀",
]
_GANCHOS_SEM_DESCONTO = [
    "ACHADINHO QUE VALE CONFERIR 👀",
    "OLHA ESSE ACHADO PRA SUA CASA 🏠",
    "PRA QUEM TAVA PROCURANDO UM DESSES",
]


def gancho_local(titulo, preco=None, original=None):
    """Gancho fallback, sem Gemini e sem inventar nada.

    Devolve (gancho, []) — sem destaques, porque destaque só pode
    vir de uma característica confirmada do anúncio.
    """
    try:
        tem_desconto = (original is not None and preco is not None
                        and float(original) > float(preco) > 0)
    except (TypeError, ValueError):
        tem_desconto = False
    lista = _GANCHOS_COM_DESCONTO if tem_desconto else _GANCHOS_SEM_DESCONTO
    indice = int(hashlib.md5(str(titulo or "").encode("utf-8")).hexdigest(), 16) % len(lista)
    return lista[indice], []


def escrever(titulo, descricao=""):
    """Devolve (gancho, destaques). Se o Gemini falhar, usa o
    gancho local — o post nunca mais sai só título + preço."""
    chave = os.getenv("GEMINI_API_KEY", "").strip()
    if not chave:
        print("Sem GEMINI_API_KEY: usando gancho local.")
        return gancho_local(titulo)
    prompt = f"""Você escreve posts de canal de ofertas no Telegram, no Brasil.
PRODUTO: {titulo}
INFORMAÇÕES DO ANÚNCIO: {descricao or 'não informado'}

Responda SOMENTE em JSON com as chaves:
- gancho: UMA frase curta e chamativa, de gente falando, em MAIÚSCULAS, sobre o benefício ou o problema do dia a dia que o produto resolve (até 70 caracteres; pode terminar com 1 emoji ligado ao produto).
- destaques: lista de 0 a 4 itens curtos (até 40 caracteres) só com características que aparecem nas informações. Sem informação suficiente, lista vazia.
REGRAS: não invente nada, não cite preço, sem promessa de cura, saúde ou resultado garantido, sem "compre"."""
    for modelo in MODELOS:
        for espera in (0, 8):
            time.sleep(espera)
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent",
                    params={"key": chave}, timeout=60,
                    json={"contents": [{"parts": [{"text": prompt}]}],
                          "generationConfig": {"responseMimeType": "application/json"}})
                if r.status_code in (429, 500, 502, 503, 504):
                    continue
                r.raise_for_status()
                d = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                d = d[0] if isinstance(d, list) else d
                print("Gancho feito com", modelo)
                return str(d.get("gancho", ""))[:90], [str(x)[:50] for x in d.get("destaques", [])][:4]
            except Exception as e:
                print(f"Gancho {modelo} falhou:", type(e).__name__)
                break
    print("Gancho indisponível: usando gancho local.")
    return gancho_local(titulo)


def reais(v):
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def legenda(c, cps, gancho="", destaques=()):
    e = html.escape
    if gancho:
        linhas = [f"🔥 {e(gancho)}", "", e(c["titulo"][:120]), ""]
        linhas += [f"▪️ {e(d)}" for d in destaques] + ([""] if destaques else [])
    else:
        linhas = [f"🔥 {e(c['titulo'][:120])}", ""]
    if c.get("preco"):
        if c.get("original") and c["original"] > c["preco"]:
            pct = round((1 - c["preco"] / c["original"]) * 100)
            linhas.append(f"💵 De {reais(c['original'])} por {reais(c['preco'])} (-{pct}%)")
        else:
            linhas.append(f"💵 Por {reais(c['preco'])}")
        linhas.append("")
    for codigo, desc, link in cps:
        if link and not codigo and not desc:
            linhas.append("🎟 Resgate o cupom aqui:")
        else:
            cab = "🎟 Cupom" + (f" {e(desc)}" if desc else "")
            linhas.append(cab + (f": <code>{e(codigo)}</code>" if codigo else ""))
            if link:
                linhas.append("Resgate o cupom aqui:")
        if link:
            linhas.append(e(link))
        linhas.append("")
    linhas += ["Link do Produto:", e(c["post"]), "", "(Anúncio)"]
    return "\n".join(linhas)[:1000]
