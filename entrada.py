"""Caixa de entrada: links que você manda para o bot no Telegram entram na fila.

VERSÃO 2 (10/12/2026) — o que mudou em relação à v1:
1. FOTO (Shopee): se você mandar a FOTO do produto na DM do bot,
   com a legenda (link + título + De:/Por:) na mesma mensagem,
   o bot guarda o file_id da maior foto como 5º campo em
   fila_shopee.txt: titulo|preco|original|link|foto_file_id.
   O bot.py depois posta essa foto com o post. Linhas antigas
   de 4 campos (sem foto) continuam válidas. Se o mesmo link
   já estiver na fila sem foto, a foto é adicionada à linha.
2. PREÇO: se o "De:" for menor ou igual ao "Por:" (desconto
   falso), o bot avisa na DM e NÃO coloca na fila.
3. ROBUSTEZ: uma mensagem com problema não interrompe as
   outras; erro de rede não apaga fila nem histórico; o offset
   só é salvo no fim, então nada se perde se a rodada falhar.

Como mandar um produto Shopee com foto (1 mensagem só):
    [foto do produto]
    https://s.shopee.com.br/.....
    Escova Elétrica Limpeza Kit 12 em 1
    De: R$ 169,90
    Por: R$ 63,99

Sem foto, continua igual: link + título + De:/Por: em texto.
Nenhum token, senha ou ID real está neste arquivo.
"""
import os
import pathlib
import re

import requests

import shopee

RAIZ = pathlib.Path(__file__).parent
LINK = re.compile(r"https?://[^\s<>\"']+")


def _ler(nome):
    f = RAIZ / nome
    try:
        return f.read_text(encoding="utf-8").strip() if f.exists() else ""
    except OSError:
        return ""


def _responder(base, chat, texto):
    try:
        requests.post(base + "/sendMessage", json={"chat_id": chat, "text": texto}, timeout=30)
    except Exception as e:
        print("Resposta não enviada:", type(e).__name__)


def _foto_file_id(mensagem):
    """file_id da maior foto da mensagem (o Telegram manda as fotos
    em ordem crescente de tamanho; a última é a maior). Devolve ""
    se a mensagem não tem foto."""
    fotos = mensagem.get("photo") or []
    if not isinstance(fotos, list) or not fotos:
        return ""
    for foto in reversed(fotos):
        file_id = (foto or {}).get("file_id")
        if file_id and isinstance(file_id, str):
            return file_id.strip()
    return ""


def _de_por(texto):
    """Lê De:/Por: da mensagem. Devolve (de, por) como float ou None."""
    de = por = None
    m_de = re.search(r"[Dd]e:\s*R\$[^\n]+", texto or "")
    m_por = re.search(r"[Pp]or:\s*R\$[^\n]+", texto or "")
    if m_de:
        de = shopee.preco_do_texto(m_de.group(0))
    if m_por:
        por = shopee.preco_do_texto(m_por.group(0))
    return de, por


def _salvar_shopee(manual, foto_file_id):
    """Grava (ou atualiza) a linha em fila_shopee.txt.

    Com foto: titulo|preco|original|link|foto_file_id
    Sem foto: titulo|preco|original|link  (formato antigo, válido)
    Devolve "novo", "atualizado" (só a foto foi adicionada) ou "ja_existe".
    """
    arq = RAIZ / "fila_shopee.txt"
    try:
        conteudo = arq.read_text(encoding="utf-8") if arq.exists() else ""
    except OSError:
        conteudo = ""
    titulo_limpo = manual["titulo"].replace("|", "/")
    linha_nova = (f"{titulo_limpo}|{manual['preco']}|"
                  f"{manual['original'] or ''}|{manual['link']}"
                  + (f"|{foto_file_id}" if foto_file_id else ""))
    linhas = conteudo.splitlines()
    for i, linha in enumerate(linhas):
        partes = [x.strip() for x in linha.split("|")]
        if len(partes) >= 4 and partes[3] == manual["link"]:
            # Mesmo link já na fila.
            if foto_file_id and len(partes) == 4:
                linhas[i] = linha_nova
                try:
                    arq.write_text("\n".join(linhas) + "\n", encoding="utf-8")
                except OSError as e:
                    print("Não consegui atualizar fila_shopee.txt:", e)
                    return "erro"
                return "atualizado"
            return "ja_existe"
    try:
        with open(arq, "a", encoding="utf-8") as f:
            f.write(("\n" if conteudo and not conteudo.endswith("\n") else "")
                    + linha_nova + "\n")
    except OSError as e:
        print("Não consegui escrever fila_shopee.txt:", e)
        return "erro"
    return "novo"


def coletar():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        return
    base = f"https://api.telegram.org/bot{token}"
    try:
        offset = int(_ler("offset.txt") or 0)
    except ValueError:
        print("offset.txt inválido; começando do 0.")
        offset = 0
    try:
        d = requests.get(base + "/getUpdates", params={"offset": offset, "timeout": 0},
                         timeout=30).json()
    except Exception as e:
        print("Entrada indisponível:", type(e).__name__)
        return
    if not isinstance(d, dict) or not d.get("ok"):
        print("Entrada recusada:", d.get("description") if isinstance(d, dict) else None)
        return
    dono, fila = _ler("dono.txt"), (RAIZ / "fila.txt").read_text(encoding="utf-8") \
        if (RAIZ / "fila.txt").exists() else ""
    novos, proximo = [], offset
    print(f"Entrada: {len(d.get('result', []))} mensagem(ns) nova(s) no bot; "
          f"dono {'definido' if dono else 'ainda não definido'}")
    for u in d.get("result", []):
        try:
            proximo = max(proximo, u["update_id"] + 1)
            m = u.get("message") or {}
            if m.get("chat", {}).get("type") != "private":
                print("  ignorada: não veio de conversa privada com o bot")
                continue
            quem = str(m.get("from", {}).get("id", ""))
            texto = m.get("text") or m.get("caption") or ""
            foto_id = _foto_file_id(m)
            if not dono and texto.strip().startswith("/start"):
                dono = quem
                try:
                    (RAIZ / "dono.txt").write_text(dono, encoding="utf-8")
                except OSError as e:
                    print("Não consegui salvar dono.txt:", e)
                _responder(base, m["chat"]["id"],
                           "✅ Pronto! Agora me mande links de produto (use "
                           "Compartilhar no app do Mercado Livre) e eu coloco na fila de postagem.\n\n"
                           "Shopee com foto: mande a foto do produto com a legenda "
                           "link + título + De:/Por: tudo numa mensagem só.")
                continue
            if not dono or quem != dono:
                print("  ignorada: o dono ainda não mandou /start, ou não é o dono")
                continue
            if foto_id and not texto.strip():
                _responder(base, m["chat"]["id"],
                           "📷 Recebi a foto! Manda de novo a foto com a legenda "
                           "na mesma mensagem: link + título + De:/Por:")
                continue
            # Shopee manual: link + título + De:/Por: -> fila_shopee.txt (não cai no fluxo ML).
            manual = shopee.parse_manual(texto) if texto.strip() else None
            if manual and manual.get("titulo") and manual.get("preco"):
                de, por = _de_por(texto)
                if de is not None and por is not None and de <= por:
                    _responder(base, m["chat"]["id"],
                               f"⚠️ O preço 'De' (R$ {de:.2f}) tem que ser maior que "
                               f"o 'Por' (R$ {por:.2f}). Confere os preços e manda de novo.")
                    print("Shopee rejeitado na DM: De <= Por:", manual["titulo"])
                    continue
                resultado = _salvar_shopee(manual, foto_id)
                if manual.get("original"):
                    preco_txt = (f"De {shopee.reais(manual['original'])} "
                                 f"por {shopee.reais(manual['preco'])}")
                else:
                    preco_txt = f"Por {shopee.reais(manual['preco'])}"
                foto_txt = " 📷 com foto" if foto_id else ""
                if resultado == "novo":
                    _responder(base, m["chat"]["id"],
                               f"✅ Shopee na fila: {manual['titulo']} — {preco_txt}{foto_txt}")
                    print("Shopee manual na fila:", manual["titulo"], foto_txt)
                elif resultado == "atualizado":
                    _responder(base, m["chat"]["id"],
                               f"✅ Foto adicionada ao produto que já estava na fila: "
                               f"{manual['titulo']}{foto_txt}")
                    print("Foto adicionada à fila Shopee:", manual["titulo"])
                elif resultado == "ja_existe":
                    _responder(base, m["chat"]["id"],
                               f"Já está na fila Shopee: {manual['titulo']}")
                else:
                    _responder(base, m["chat"]["id"],
                               "⚠️ Não consegui salvar na fila. Tenta de novo.")
                continue
            if foto_id and any(shopee.eh_link_shopee(x) for x in LINK.findall(texto)):
                _responder(base, m["chat"]["id"],
                           "⚠️ Recebi a foto, mas não consegui ler o título e os preços "
                           "na legenda. Manda assim:\nlink\nTítulo do produto\n"
                           "De: R$ 100,00\nPor: R$ 50,00")
                continue
            links = [x.rstrip(".,)") for x in LINK.findall(texto)]
            achou = [x for x in dict.fromkeys(links) if x not in fila and x not in novos]
            novos += achou
            _responder(base, m["chat"]["id"], f"✅ {len(achou)} link(s) novo(s) na fila." if achou
                       else "Não achei nenhum link novo nessa mensagem.")
        except Exception as e:
            # Uma mensagem com problema não pode travar as outras.
            print(f"Erro ao processar uma mensagem da DM ({type(e).__name__}); "
                  "seguindo para a próxima.")
            continue
    if novos:
        try:
            with open(RAIZ / "fila.txt", "a", encoding="utf-8") as f:
                f.write(("\n" if fila and not fila.endswith("\n") else "") + "\n".join(novos) + "\n")
            print(len(novos), "link(s) novo(s) entraram na fila")
        except OSError as e:
            print("Não consegui escrever fila.txt:", e)
    try:
        (RAIZ / "offset.txt").write_text(str(proximo), encoding="utf-8")
    except OSError as e:
        print("Não consegui salvar offset.txt:", e)
