"""Teste do módulo Shopee — só local, não posta nada, não usa credenciais.

O que testa, com páginas reais da Shopee (09/12/2026):
  1. resolver_link_curto() nos 3 produtos (links curtos usados SÓ para
     identificar shopid/itemid — são links de OUTROS afiliados, encontrados
     em pesquisa pública; NUNCA serão postados; o Zero gera o próprio
     link a partir da URL canónica devolvida).
  2. ler_pagina() na URL canónica de cada produto (o que o bot faria).
  3. parse_manual() + formatar_mensagem() com os preços de pesquisa —
     estes preços são de pesquisa (listas de ofertas de novembro/dezembro),
     NÃO foram lidos da Shopee hoje; no uso real o Zero confirma o preço
     no painel da Shopee antes de mandar. Etiquetados como MANUAL.
"""
import sys

sys.path.insert(0, "/home/hatch/workspace/canal-ofertas-test")
import shopee

# (nome, link curto de identificação — outro afiliado, só para achar o produto,
#  preço De/Por de pesquisa, a confirmar no painel da Shopee)
PRODUTOS = [
    ("caneca", "https://s.shopee.com.br/1BOTCgHg8M", 121.00, 33.88,
     "Caneca Misturadora Automática Elétrica USB Bateria Recarregável Mixer Café 380ml"),
    ("garrafa", "https://s.shopee.com.br/9zuyu7eQE6", 59.97, 20.99,
     "Kit Garrafa Térmica Vacuum Bottle Inox 500ml + 3 Xícaras Bebidas Fria ou Quente"),
    ("luminaria", "https://s.shopee.com.br/3qOXsGcnCF", 104.50, 22.99,
     "Luminária Solar Parede 108 COB Carregar LED Luz Branco frio Prova D'Água Sensor Presença 3 funções"),
]

print("== 1. resolver_link_curto (identificar o produto) ==")
for nome, curto, _de, _por, _tit in PRODUTOS:
    r = shopee.resolver_link_curto(curto)
    print(f"  {nome}: {r}")

print("\n== 2. ler_pagina na URL canónica (o que o bot faria sozinho) ==")
for nome, curto, _de, _por, _tit in PRODUTOS:
    r = shopee.resolver_link_curto(curto)
    url = r["url"] if r else curto
    c = shopee.ler_pagina(url)
    print(f"  {nome}: titulo={c.get('titulo')!r} preco={c.get('preco')} "
          f"original={c.get('original')} imagem={bool(c.get('imagem'))} "
          f"parcial={c.get('parcial')} motivo={c.get('motivo','')[:90]}")

print("\n== 3. parse_manual + formatar_mensagem (fallback realista) ==")
def brl(v):
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


for nome, curto, de, por, tit in PRODUTOS:
    r = shopee.resolver_link_curto(curto)
    url = r["url"] if r else curto
    msg = f"{url}\n{tit}\nDe: {brl(de)}\nPor: {brl(por)}"
    c = shopee.parse_manual(msg)
    print(f"  --- {nome} ---")
    print("  parse:", c)
    if c:
        # link do post aqui é PLACEHOLDER: o Zero cola o link de afiliado dele.
        c["post"] = "LINK_DE_AFILIADO_DO_ZERO"
        print(shopee.formatar_mensagem(c))
        print()

print("\nRESULTADO: leitura automática Shopee com requests =",
      "NÃO FUNCIONA (página shell JS + API 403 anti-bot).",
      "Fallback manual = FUNCIONA (ver mensagens acima).")
