"""Canal de ofertas: acha produtos com desconto, junta o cupom do dia e posta no Telegram.

VERSÃO 2 (10/12/2026) — o que mudou em relação à v1:
1. FOTO (Shopee): fila_shopee() lê o 5º campo de fila_shopee.txt
   (titulo|preco|original|link|foto_file_id) como imagem do post.
   Linhas antigas de 4 campos continuam válidas (sem foto).
   postar() aceita file_id do Telegram (foto enviada na DM) e
   não só URL http, com fallback para texto se a foto falhar.
2. PREÇO/DESCONTO REAL: validar_produto() antes de postar —
   preço tem que ser > 0 e dentro do teto, preço original tem
   que ser maior que o preço atual, desconto é calculado.
   Linha inválida é pulada com log claro, nunca postada.
3. CADÊNCIA / NÃO REPETIR: histórico de 30 dias (antes: 20),
   no máximo 3 posts por dia (config max_posts_por_dia) e
   1 post por rodada (config posts_por_rodada). Todo pulo
   é registrado no log com hora e motivo.
4. TEXTO: se o Gemini falhar, texto.escrever() usa um gancho
   local (sem inventar característica do produto, sem preço).
5. ROBUSTEZ: erro de rede/Telegram não quebra a fila nem
   apaga fila/histórico. Nada aqui apaga ou trunca arquivos
   de fila ou histórico em caso de falha.

Nenhum token, senha ou ID real está neste arquivo.
"""
import json
import math
import os
import pathlib
import random
import sys
from datetime import datetime, timedelta, timezone

import requests

import busca
import entrada
import ml
import shopee
import texto

RAIZ = pathlib.Path(__file__).parent
HIST = RAIZ / "historico.json"
FUSO = timezone(timedelta(hours=-3))


def agora():
    """Data/hora atual no horário de Brasília/Fortaleza (-03)."""
    return datetime.now(FUSO)


def log(msg):
    """Log em português, com data e hora, para ler no GitHub Actions."""
    print(f"[{agora().strftime('%d/%m %H:%M:%S')}] {msg}", flush=True)


HOJE = agora().date()


def ler(nome, padrao=""):
    f = RAIZ / nome
    try:
        return f.read_text(encoding="utf-8") if f.exists() else padrao
    except OSError as e:
        log(f"Não consegui ler {nome}: {e}")
        return padrao


def historico(dias=30):
    """Histórico de posts: {chave: 'AAAA-MM-DD'}. Só mantém os últimos `dias` dias.

    Se o arquivo estiver corrompido, devolve None para o main()
    abortar sem postar (e sem apagar o histórico antigo).
    """
    try:
        h = json.loads(ler("historico.json", "{}") or "{}")
    except (ValueError, TypeError):
        log("ERRO: historico.json corrompido (não é JSON válido). "
            "Não vou postar para não repetir produto. "
            "Confira o arquivo no GitHub antes de rodar de novo.")
        return None
    if not isinstance(h, dict):
        log("ERRO: historico.json não é um objeto JSON. Não vou postar.")
        return None
    corte = str(HOJE - timedelta(days=dias))
    return {k: v for k, v in h.items()
            if isinstance(v, str) and v >= corte}


def contar_posts_hoje(h):
    """Quantos posts já foram feitos hoje (para o limite diário)."""
    return sum(1 for v in h.values() if v == str(HOJE))


def cupons():
    """Linhas de cupons.txt:  CODIGO;descrição;AAAA-MM-DD;link  (só as 2 primeiras são obrigatórias)."""
    saida = []
    for linha in ler("cupons.txt").splitlines():
        p = [x.strip() for x in linha.split(";")] + ["", "", ""]
        if linha.strip().startswith("#") or not (p[0] or p[3]):
            continue
        if p[2] and p[2] < str(HOJE):
            continue
        saida.append((p[0].replace("-", "") and p[0], p[1], p[3]))
    return saida[:2]


def validar_produto(c, cfg, origem=""):
    """Valida preço/desconto antes de postar.

    Regras:
    - título não vazio;
    - preço é número, > 0 e até preco_maximo do config;
    - se há preço original, ele tem que ser > preço atual
      (senão o desconto seria falso) e o desconto fica em c["desc"];
    - link de post não vazio.
    Devolve (True, "") se pode postar, ou (False, "motivo em português").
    Nunca inventa preço: sem preço válido, não posta.
    """
    if not isinstance(c, dict):
        return False, "produto sem dados"
    titulo = str(c.get("titulo") or "").strip()
    if not titulo:
        return False, "sem título"
    try:
        preco = float(c.get("preco")) if c.get("preco") is not None else None
    except (TypeError, ValueError):
        return False, f"preço inválido: {c.get('preco')!r}"
    if preco is None or not math.isfinite(preco) or preco <= 0:
        return False, f"preço inválido ou zerado: {c.get('preco')!r}"
    teto = cfg.get("preco_maximo", 300)
    try:
        teto = float(teto)
    except (TypeError, ValueError):
        teto = 300
    if preco > teto:
        return False, (f"preço R$ {preco:.2f} acima do teto "
                       f"R$ {teto:.2f} do config — pulando")
    original = c.get("original")
    if original not in (None, ""):
        try:
            original = float(original)
        except (TypeError, ValueError):
            return False, f"preço original inválido: {c.get('original')!r}"
        if not math.isfinite(original) or original <= 0:
            return False, f"preço original inválido: {original!r}"
        if original <= preco:
            return False, (f"preço original R$ {original:.2f} não é maior "
                           f"que o preço atual R$ {preco:.2f} "
                           f"(desconto falso) — pulando")
        c["original"] = original
        c["desc"] = round((1 - preco / original) * 100)
    c["preco"] = preco
    if not str(c.get("post") or c.get("link") or "").strip():
        return False, "sem link para postar"
    imagem = c.get("imagem") or ""
    if imagem and (any(ch.isspace() for ch in str(imagem)) or "|" in str(imagem)):
        log(f"Aviso: imagem inválida ignorada em {origem}: {str(imagem)[:40]!r}")
        c["imagem"] = ""
    return True, ""


def fila(h, cfg):
    """Fila manual ML (fila.txt): primeiro link válido e não postado."""
    for linha in ler("fila.txt").splitlines():
        link = linha.strip()
        if not link.startswith("http"):
            continue
        if link in h:
            log(f"Pulando (já postado nos últimos 30 dias): {link[:80]}")
            continue
        try:
            if shopee.eh_link_shopee(link):
                c = shopee.ler_pagina(link)
                if c and not c.get("parcial"):
                    c["chave"], c["post"] = link, link
                    ok, motivo = validar_produto(c, cfg, origem="fila ML")
                    if not ok:
                        log(f"Pulando Shopee na fila ML: {motivo} — {link[:80]}")
                        continue
                    return c
                log(f"Shopee sem leitura automática; aguardando dados manuais: {link[:80]}")
                continue
            c = ml.ler_pagina(link)
        except Exception as e:
            log(f"Erro ao ler item da fila (seguindo para o próximo): "
                f"{type(e).__name__} — {link[:80]}")
            continue
        if c:
            c["chave"], c["post"] = link, link
            ok, motivo = validar_produto(c, cfg, origem="fila ML")
            if not ok:
                log(f"Pulando item da fila ML: {motivo} — {link[:80]}")
                continue
            return c
        log(f"Não consegui ler o item da fila: {link[:80]}")
    return None


def fila_shopee(h, cfg):
    """Fila manual Shopee (fila_shopee.txt).

    Formato por linha:
        titulo|preco|original|link
        titulo|preco|original|link|foto_file_id   (com foto da DM)
    Linhas antigas de 4 campos continuam válidas (sem foto).
    """
    for linha in ler("fila_shopee.txt").splitlines():
        if not linha.strip() or linha.lstrip().startswith("#"):
            continue
        p = [x.strip() for x in linha.split("|")]
        if len(p) not in (4, 5):
            log(f"Linha inválida em fila_shopee.txt (esperava 4 ou 5 campos): {linha[:80]}")
            continue
        titulo, preco, original, link = p[:4]
        foto = p[4] if len(p) == 5 else ""
        if link in h:
            log(f"Pulando Shopee (já postado nos últimos 30 dias): {titulo[:60]}")
            continue
        try:
            preco_f = float(preco)
            orig_f = float(original) if original else None
        except ValueError:
            log(f"Linha inválida em fila_shopee.txt (preço): {linha[:80]}")
            continue
        c = {"id": link, "titulo": titulo, "preco": preco_f,
             "original": orig_f, "imagem": foto, "link": link,
             "descricao": "", "parcial": False}
        c["chave"], c["post"] = link, link
        ok, motivo = validar_produto(c, cfg, origem="fila Shopee")
        if not ok:
            log(f"Pulando Shopee: {motivo} — {titulo[:60]}")
            continue
        return c
    return None


def melhor(cfg, h, params):
    if not cfg.get("busca_automatica", False):
        log("Busca automática desligada (o Mercado Livre bloqueia a leitura pelo GitHub).")
        return None
    if not params:
        log("Sem parâmetros de afiliado: não posto ofertas automáticas.")
        return None
    palavras = random.sample(cfg["palavras"], k=min(2, len(cfg["palavras"])))
    try:
        achados = busca.candidatos(palavras, cfg["desconto_minimo"])
    except Exception as e:
        log(f"Busca automática falhou (rede/ML): {type(e).__name__}. Nada postado.")
        return None
    unicos = list({c["id"]: c for c in achados if c["id"] not in h}.values())
    random.shuffle(unicos)
    boas = []
    for c in unicos[:20]:
        fonte = c["fonte"]
        try:
            c = ml.enriquecer(c)
        except Exception as e:
            log(f"  [{fonte}] erro ao enriquecer (pulando): {type(e).__name__}")
            continue
        orig = c.get("original")
        log(f"  [{fonte}] {c.get('titulo', '')[:45]!r} preço={c.get('preco')} antes={orig}")
        ok, motivo = validar_produto(c, cfg, origem="busca automática")
        if not ok:
            log(f"  [{fonte}] descartado: {motivo}")
            continue
        desc = c.get("desc", 0)
        confia = fonte == "ofertas" and cfg.get("aceitar_ofertas_ml", True)
        if desc >= cfg["desconto_minimo"] or (confia and not orig):
            boas.append(c)
    log(f"{len(unicos)} produtos analisados, {len(boas)} servem")
    if not boas:
        return None
    c = max(boas, key=lambda x: x.get("desc", 0))
    c["chave"], c["post"] = c["id"], ml.link_afiliado(c["link"], params)
    return c


def _chamar_telegram(base, metodo, payload):
    """Uma chamada à API do Telegram. Erro de rede/resposta inválida
    devolve {} em vez de quebrar o bot."""
    try:
        r = requests.post(base + "/" + metodo, timeout=30, json=payload)
    except Exception as e:
        log(f"Telegram sem resposta ({metodo}): {type(e).__name__}")
        return {}
    try:
        d = r.json()
    except ValueError:
        log(f"Telegram devolveu resposta inválida ({metodo}, HTTP {r.status_code})")
        return {}
    if not isinstance(d, dict):
        return {}
    return d


def postar(c, legenda):
    """Posta no canal. Aceita imagem por URL http OU por file_id do
    Telegram (foto enviada na DM do bot). Se a foto falhar, tenta
    postar só o texto — a fila e o histórico não são apagados."""
    token, canal = os.getenv("TELEGRAM_BOT_TOKEN", ""), os.getenv("TELEGRAM_CANAL", "")
    if not token:
        log("ERRO: TELEGRAM_BOT_TOKEN não configurado (secret do GitHub).")
        return False
    if not canal.startswith("@") and not canal.lstrip("-").isdigit():
        canal = "@" + canal
    base = f"https://api.telegram.org/bot{token}"
    imagem = (c.get("imagem") or "").strip()
    fotos = []
    if imagem:
        if imagem.startswith("http"):
            # Foto do ML: tenta a versão grande (-O.jpg) antes da pequena (-I.jpg).
            if imagem.endswith("-I.jpg"):
                fotos.append(imagem[:-6] + "-O.jpg")
            fotos.append(imagem)
        elif " " not in imagem and "|" not in imagem:
            # file_id do Telegram (foto enviada na DM): o Telegram aceita
            # o file_id direto no campo "photo" do sendPhoto.
            fotos.append(imagem)
        else:
            log(f"Aviso: imagem ignorada (formato inválido): {imagem[:40]!r}")
    for foto in fotos:
        d = _chamar_telegram(base, "sendPhoto", {
            "chat_id": canal, "photo": foto, "caption": legenda, "parse_mode": "HTML"})
        if d.get("ok"):
            log("Postado com foto.")
            return True
        log(f"Foto recusada pelo Telegram ({foto[:40]}...): {d.get('description')}")
    d = _chamar_telegram(base, "sendMessage", {
        "chat_id": canal, "text": legenda, "parse_mode": "HTML"})
    if not d.get("ok"):
        log(f"Telegram recusou a mensagem: {d.get('description')}")
        return False
    log("Postado como texto (sem foto).")
    return True


def main():
    try:
        cfg = json.loads(ler("config.json"))
    except (ValueError, TypeError) as e:
        log(f"ERRO: config.json inválido ({e}). Não vou postar.")
        return 1
    if not isinstance(cfg, dict):
        log("ERRO: config.json não é um objeto JSON. Não vou postar.")
        return 1

    # Coletar a DM do dono. Se falhar, segue com a fila que já existe —
    # a coleta nunca pode impedir um post da fila.
    try:
        entrada.coletar()
    except Exception as e:
        log(f"Aviso: falha ao coletar DM do bot ({type(e).__name__}). "
            "Seguindo com a fila atual.")

    dias_hist = cfg.get("historico_dias", 30)
    try:
        dias_hist = int(dias_hist)
    except (TypeError, ValueError):
        dias_hist = 30
    h = historico(dias=dias_hist)
    if h is None:
        return 1  # historico.json corrompido: não posta, não apaga nada.

    max_dia = cfg.get("max_posts_por_dia", 3)
    try:
        max_dia = int(max_dia)
    except (TypeError, ValueError):
        max_dia = 3
    feitos_hoje = contar_posts_hoje(h)
    if feitos_hoje >= max_dia:
        log(f"Limite diário atingido: {feitos_hoje}/{max_dia} posts hoje. "
            "Nada postado nesta rodada; a fila fica para amanhã.")
        return 0

    c = None
    for nome, fn in (("fila ML", lambda: fila(h, cfg)),
                     ("fila Shopee", lambda: fila_shopee(h, cfg))):
        try:
            c = fn()
        except Exception as e:
            log(f"Erro ao ler {nome} ({type(e).__name__}); tentando a próxima fila.")
            c = None
        if c is not None:
            break
    if c is None:
        try:
            semente = ler("afiliado.txt").strip()
            c = melhor(cfg, h, ml.afiliado_params(semente) if semente else {})
        except Exception as e:
            log(f"Erro na busca automática ({type(e).__name__}). Nada postado.")
            c = None
    if c is None:
        log("Nada para postar agora.")
        return 0

    # Última checagem de segurança antes de postar.
    ok, motivo = validar_produto(c, cfg, origem="antes de postar")
    if not ok:
        log(f"Produto rejeitado na checagem final: {motivo} — {c.get('titulo', '')[:60]}")
        return 0

    desc_txt = f" (-{c['desc']}%)" if c.get("desc") else ""
    log(f"Postando: {c['titulo'][:60]} | R$ {c['preco']:.2f}{desc_txt} | id {c['chave']}")
    try:
        gancho, destaques = texto.escrever(c["titulo"], c.get("descricao", ""))
    except Exception as e:
        log(f"Aviso: falha ao gerar gancho ({type(e).__name__}); usando gancho local.")
        gancho, destaques = texto.gancho_local(
            c["titulo"], c.get("preco"), c.get("original"))
    if postar(c, texto.legenda(c, cupons(), gancho, destaques)):
        h[c["chave"]] = str(HOJE)
        try:
            HIST.write_text(json.dumps(h, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError as e:
            log(f"ATENÇÃO: postado no Telegram, mas não consegui salvar "
                f"historico.json ({e}). Pode repetir amanhã — confira o arquivo.")
        log("Postado.")
        return 0
    log("Não consegui postar no Telegram. Fila e histórico intactos.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
