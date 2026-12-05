"""Teste: o bot posta uma mensagem no canal para confirmar que está tudo ligado."""
import os
import sys

import requests

token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
canal = os.getenv("TELEGRAM_CANAL", "").strip()
if not token or not canal:
    print("Faltam os secrets TELEGRAM_BOT_TOKEN e/ou TELEGRAM_CANAL no GitHub.")
    sys.exit(1)
if not canal.startswith("@") and not canal.lstrip("-").isdigit():
    canal = "@" + canal
try:
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": canal, "text": "✅ Bot conectado ao canal. Mensagem de teste."},
        timeout=30)
    dados = r.json()
except Exception as e:
    print("Falha de conexão:", type(e).__name__)
    sys.exit(1)
if dados.get("ok"):
    print("Mensagem enviada! Confira o canal.")
else:
    print("O Telegram recusou:", dados.get("description"))
    sys.exit(1)
